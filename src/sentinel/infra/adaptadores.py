"""Adaptadores que ligam as portas do `OrdemService` (servicos/portas.py) aos repositórios SQLite.

O `OrdemService` foi escrito contra portas e testado com implementações em memória. Os repositórios
reais têm nomes e formatos um pouco diferentes; estes adaptadores fazem a tradução sem alterar nenhum
dos dois lados:

- RepositorioOrdens: `buscar_por_chave`/`inserir`/`acumulado_do_dia` sobre o `OrdemRepositorio`. O
  acumulado do dia desconta a própria ordem que está sendo validada (ela já foi gravada como CRIADA
  antes da validação, e o validador soma o valor dela de novo);
- ProvedorCotacoes: última cotação gravada, convertida para a `Cotacao` do domínio;
- Auditoria: o serviço de ordens usa códigos livres ("OK", "SALDO_INSUFICIENTE"...); aqui viram a ação e
  o resultado padronizados do `AuditoriaService`, e o código original vai no detalhe, sem perda;
- FilaOrdens: grava a reserva da ordem e a coloca na fila, na mesma transação da validação.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.ordem import LadoOrdem, Ordem, TipoOrdem
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio, TipoItemFila
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from sentinel.repositorios.reserva_repositorio import ReservaRepositorio, TipoReserva
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA
from sentinel.servicos.portas import OrdemPersistida


def inicio_do_dia(agora: datetime) -> datetime:
    """Meia-noite (horário de Brasília) do dia de `agora`: o "dia" do limite diário é o do pregão."""
    local = agora.astimezone(FUSO_BRASILIA)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


class OrdensSQLite:
    """Porta RepositorioOrdens."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._repo = OrdemRepositorio(conn)

    def buscar_por_chave(self, investidor_id: int, chave_idempotencia: str) -> OrdemPersistida | None:
        r = self._repo.obter_por_chave(investidor_id, chave_idempotencia)
        if r is None:
            return None
        return OrdemPersistida(r.id, r.investidor_id, r.ticker, r.lado, r.tipo, r.quantidade, r.preco_centavos, r.status)

    def inserir(self, ordem: Ordem, agora: datetime) -> int:
        return self._repo.inserir(ordem, agora).id

    def atualizar_status(self, ordem_id: int, status: StatusOrdem, agora: datetime) -> None:
        self._repo.atualizar_status(ordem_id, status, agora)

    def registrar_preco_reserva(self, ordem_id: int, preco_centavos: int) -> None:
        """Preço usado para reservar o saldo de uma compra (RN09); na compra a mercado é a cotação de referência."""
        self._conn.execute("UPDATE ordens SET preco_reserva_centavos = ? WHERE id = ?", (preco_centavos, ordem_id))

    def acumulado_do_dia(self, investidor_id: int, agora: datetime) -> int:
        inicio = inicio_do_dia(agora)
        fim = inicio + timedelta(days=1)
        total = self._repo.valor_comprometido_no_dia(investidor_id, inicio, fim)
        # Ordens ainda CRIADA são as que estão sendo validadas agora (a criação é uma transação só).
        for o in self._repo.listar_do_investidor(investidor_id, status=StatusOrdem.CRIADA, limite=500):
            if o.tipo is TipoOrdem.LIMITE and inicio <= o.criada_em < fim:
                total -= o.quantidade * o.preco_centavos  # type: ignore[operator]
        return max(total, 0)


class CotacoesSQLite:
    """Porta ProvedorCotacoes: a última cotação gravada pelo serviço de cotações."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._repo = CotacaoRepositorio(conn)

    def ultima(self, ticker: str) -> Cotacao | None:
        historico = self._repo.historico(ticker, limite=2)
        if not historico:
            return None
        atual = historico[0]
        variacao = 0
        if len(historico) > 1:
            anterior = historico[1].preco_centavos
            diferenca = (atual.preco_centavos - anterior) * 10_000
            variacao = diferenca // anterior if diferenca >= 0 else -((-diferenca) // anterior)
        return Cotacao(atual.ticker, atual.preco_centavos, atual.cotado_em, variacao)


# Resultado livre do serviço de ordens -> resultado padronizado da auditoria.
_SUCESSO = {"OK", "REENVIO_IGNORADO"}


class AuditoriaOrdens:
    """Porta Auditoria sobre o AuditoriaService (hash encadeado)."""

    def __init__(self, auditoria: AuditoriaService) -> None:
        self._auditoria = auditoria

    def registrar(self, *, usuario_id: int | None, acao: str, resultado: str, correlacao_id: str,
                  detalhe: str = "") -> None:
        if resultado == "NEGADO":
            acao_padrao, resultado_padrao = AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO
        else:
            acao_padrao = AcaoAuditoria.ORDEM_CRIADA if acao == "ORDEM_CRIAR" else AcaoAuditoria(acao)
            resultado_padrao = ResultadoAuditoria.SUCESSO if resultado in _SUCESSO else ResultadoAuditoria.FALHA
        self._auditoria.registrar(acao_padrao, resultado_padrao, correlacao_id, usuario_id=usuario_id,
                                  detalhe={"evento": acao, "resultado_ordem": resultado, "info": detalhe or ""})


class FilaOrdensSQLite:
    """Porta FilaOrdens: reserva da ordem + item ENVIO na fila (mesma transação do chamador)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._ordens = OrdemRepositorio(conn)
        self._reservas = ReservaRepositorio(conn)
        self._fila = FilaRepositorio(conn)

    def enfileirar_envio(self, ordem_id: int, reserva: int, correlacao_id: str, agora: datetime) -> None:
        registro = self._ordens.obter(ordem_id)
        tipo = TipoReserva.SALDO if registro is not None and registro.lado is LadoOrdem.COMPRA else TipoReserva.QUANTIDADE
        self._reservas.registrar(ordem_id, tipo, reserva, correlacao_id)
        self._fila.enfileirar(ordem_id, TipoItemFila.ENVIO, agora)


class RelogioFuncao:
    """Porta Relogio (`.agora()`) a partir de um relógio chamável, como o `agora_utc` dos outros serviços."""

    def __init__(self, funcao) -> None:
        self._funcao = funcao

    def agora(self) -> datetime:
        return self._funcao()
