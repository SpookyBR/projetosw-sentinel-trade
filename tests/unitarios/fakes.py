"""Implementações em memória das portas de `sentinel.servicos.portas`, só para os testes dos serviços."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, timedelta

from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import Ordem
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA
from sentinel.servicos.portas import CorretoraIndisponivelError, CorretoraOrdemFinalizadaError, OrdemPersistida

AGORA = datetime(2026, 11, 18, 11, 0, 0, tzinfo=FUSO_BRASILIA)  # quarta-feira, pregão aberto


class Banco:
    """Estado compartilhado dos repositórios. A unidade de trabalho o restaura se houver exceção."""

    def __init__(self) -> None:
        self.ordens: dict[int, OrdemPersistida] = {}
        self.valores: dict[int, int] = {}
        self.chaves: dict[tuple[int, str], int] = {}
        self.execucoes: list[dict] = []
        self.contas = {}
        self.posicoes = {}
        self.limites = {}
        self.ativos = {}
        self.cotacoes = {}
        self.auditoria: list[dict] = []
        self.notificacoes: list[tuple] = []
        self.proximo_id = 1


class UnidadeDeTrabalhoFake:
    def __init__(self, banco: Banco) -> None:
        self.banco = banco
        self.confirmadas = 0
        self.desfeitas = 0
        self.ativa = False  # True enquanto há transação aberta

    def __call__(self):
        return self

    def __enter__(self):
        self._foto = copy.deepcopy(self.banco.__dict__)
        self.ativa = True
        return self

    def __exit__(self, tipo, valor, tb):
        self.ativa = False
        if tipo is not None:
            self.banco.__dict__.clear()
            self.banco.__dict__.update(self._foto)
            self.desfeitas += 1
        else:
            self.confirmadas += 1
        return False


class OrdensFake:
    def __init__(self, banco: Banco) -> None:
        self.b = banco

    def buscar_por_chave(self, investidor_id, chave):
        oid = self.b.chaves.get((investidor_id, chave))
        return self.b.ordens.get(oid) if oid is not None else None

    def inserir(self, ordem: Ordem, agora):
        oid = self.b.proximo_id
        self.b.proximo_id += 1
        persistida = OrdemPersistida(oid, ordem.investidor_id, ordem.ticker, ordem.lado, ordem.tipo,
                                     ordem.quantidade, ordem.preco_centavos, ordem.status)
        self.b.ordens[oid] = persistida
        self.b.chaves[(ordem.investidor_id, ordem.chave_idempotencia)] = oid
        return oid

    def atualizar_status(self, ordem_id, status: StatusOrdem, agora):
        self.b.ordens[ordem_id] = replace(self.b.ordens[ordem_id], status=status)

    def obter(self, ordem_id):
        return self.b.ordens.get(ordem_id)

    def registrar_preco_reserva(self, ordem_id, preco_centavos):
        self.b.ordens[ordem_id] = replace(self.b.ordens[ordem_id], preco_reserva_centavos=preco_centavos)

    def registrar_execucao(self, ordem_id, id_externo, quantidade, preco_centavos, agora):
        self.b.execucoes.append(dict(ordem_id=ordem_id, id_externo=id_externo, quantidade=quantidade,
                                     preco_centavos=preco_centavos))
        o = self.b.ordens[ordem_id]
        self.b.ordens[ordem_id] = replace(o, quantidade_executada=o.quantidade_executada + quantidade)

    def execucao_registrada(self, ordem_id, id_externo):
        return any(e["ordem_id"] == ordem_id and e["id_externo"] == id_externo for e in self.b.execucoes)

    def _valor(self, o):
        """Valor da ordem como o repositório real somaria: quantidade vezes preço (limite, reserva ou cotação)."""
        preco = o.preco_centavos or o.preco_reserva_centavos or self.b.cotacoes[o.ticker].preco_centavos
        return o.quantidade * preco

    def acumulado_do_dia(self, investidor_id, agora):
        return sum(
            self.b.valores.get(o.id, self._valor(o)) for o in self.b.ordens.values()
            if o.investidor_id == investidor_id and o.status not in (StatusOrdem.REJEITADA, StatusOrdem.CANCELADA))


class ContasFake:
    def __init__(self, banco): self.b = banco
    def obter(self, investidor_id): return copy.deepcopy(self.b.contas.get(investidor_id))
    def salvar(self, conta): self.b.contas[conta.investidor_id] = copy.deepcopy(conta)


class PosicoesFake:
    def __init__(self, banco): self.b = banco
    def obter(self, investidor_id, ticker): return copy.deepcopy(self.b.posicoes.get((investidor_id, ticker)))
    def salvar(self, posicao): self.b.posicoes[(posicao.investidor_id, posicao.ticker)] = copy.deepcopy(posicao)


class LimitesFake:
    def __init__(self, banco): self.b = banco
    def obter(self, investidor_id): return self.b.limites.get(investidor_id)


class AtivosFake:
    def __init__(self, banco): self.b = banco
    def obter(self, ticker): return self.b.ativos.get(ticker)


class CotacoesFake:
    def __init__(self, banco): self.b = banco
    def ultima(self, ticker): return self.b.cotacoes.get(ticker)


class AuditoriaFake:
    def __init__(self, banco, falhar_na_chamada: int | None = None):
        self.b = banco
        self.falhar_na_chamada = falhar_na_chamada
        self.chamadas = 0

    def registrar(self, *, usuario_id, acao, resultado, correlacao_id, detalhe=""):
        self.chamadas += 1
        if self.falhar_na_chamada == self.chamadas:
            raise RuntimeError("falha simulada na auditoria")
        self.b.auditoria.append(dict(usuario_id=usuario_id, acao=acao, resultado=resultado,
                                     correlacao_id=correlacao_id, detalhe=detalhe))


class NotificadorFake:
    def __init__(self, banco): self.b = banco
    def enviar(self, usuario_id, tipo, mensagem): self.b.notificacoes.append((usuario_id, tipo, mensagem))


class RelogioFake:
    def __init__(self, agora=AGORA): self._agora = agora
    def agora(self): return self._agora
    def avancar(self, **kw): self._agora += timedelta(**kw)


class CorretoraFake:
    """Corretora simulada controlável pelo teste. Não responde sozinha: o teste chama o ExecucaoService."""

    def __init__(self):
        self.enviadas: list[int] = []
        self.canceladas: list[int] = []
        self.indisponivel = False
        self.ordem_finalizada = False
        self.ao_enviar = None      # função chamada durante enviar(), para simular corrida
        self.ao_cancelar = None    # idem, durante cancelar()

    def enviar(self, ordem):
        if self.indisponivel:
            raise CorretoraIndisponivelError("timeout simulado")
        self.enviadas.append(ordem.id)
        if self.ao_enviar:
            self.ao_enviar()

    def cancelar(self, ordem_id):
        if self.indisponivel:
            raise CorretoraIndisponivelError("timeout simulado")
        if self.ordem_finalizada:
            raise CorretoraOrdemFinalizadaError("já executada")
        self.canceladas.append(ordem_id)
        if self.ao_cancelar:
            self.ao_cancelar()
