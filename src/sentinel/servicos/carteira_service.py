"""Consultas do investidor: saldo e carteira (RF05), histórico de ordens (RF12) e status de uma ordem (RF11).

O investidor só vê os próprios dados (RN15, RNF22): o id consultado é sempre o do próprio usuário autenticado;
não há parâmetro para informar outro investidor. Consultar uma ordem de outro tem a mesma resposta que
consultar uma ordem inexistente, para não revelar que ela existe.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import converter_enum, inteiro_positivo, normalizar_ticker
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.execucao_repositorio import Execucao, ExecucaoRepositorio
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio, RegistroOrdem
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao, exigir_proprio_investidor
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA


@dataclass(frozen=True)
class PosicaoValorizada:
    ticker: str
    quantidade_disponivel: int
    quantidade_reservada: int
    preco_medio_centavos: int
    ultimo_preco_centavos: int | None
    valor_estimado_centavos: int | None  # quantidade total × último preço (None se não houver cotação)


@dataclass(frozen=True)
class ResumoCarteira:
    saldo_disponivel_centavos: int
    saldo_reservado_centavos: int
    posicoes: tuple[PosicaoValorizada, ...]

    @property
    def valor_estimado_posicoes_centavos(self) -> int:
        return sum(p.valor_estimado_centavos or 0 for p in self.posicoes)


@dataclass(frozen=True)
class DetalheOrdem:
    ordem: RegistroOrdem
    execucoes: tuple[Execucao, ...]


class CarteiraService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._contas = ContaRepositorio(conn)
        self._posicoes = PosicaoRepositorio(conn)
        self._cotacoes = CotacaoRepositorio(conn)
        self._ordens = OrdemRepositorio(conn)
        self._execucoes = ExecucaoRepositorio(conn)

    def resumo(self, usuario: Usuario) -> ResumoCarteira:
        exigir_permissao(usuario, Permissao.CONSULTAR_CARTEIRA)
        exigir_proprio_investidor(usuario, usuario.id)
        conta = self._contas.obter(usuario.id)
        if conta is None:
            raise ValidacaoError("Conta não encontrada.")
        posicoes = []
        for p in self._posicoes.listar_do_investidor(usuario.id):
            if p.quantidade_total == 0:
                continue
            cotacao = self._cotacoes.ultima(p.ticker)
            preco = cotacao.preco_centavos if cotacao else None
            posicoes.append(PosicaoValorizada(p.ticker, p.quantidade_disponivel, p.quantidade_reservada,
                                              p.preco_medio_centavos, preco,
                                              p.quantidade_total * preco if preco is not None else None))
        return ResumoCarteira(conta.saldo_disponivel_centavos, conta.saldo_reservado_centavos, tuple(posicoes))

    def historico(self, usuario: Usuario, *, status: StatusOrdem | str | None = None, ticker: str | None = None,
                  desde: date | None = None, ate: date | None = None, limite: int = 50) -> list[RegistroOrdem]:
        """Ordens do próprio investidor, mais recentes primeiro, com filtros por status, ativo e período (RF12).

        O período usa as datas do calendário de Brasília, com `ate` inclusive.
        """
        exigir_permissao(usuario, Permissao.CONSULTAR_HISTORICO)
        exigir_proprio_investidor(usuario, usuario.id)
        filtro_status = converter_enum(StatusOrdem, status, "Status") if status is not None else None
        filtro_ticker = normalizar_ticker(ticker) if ticker else None
        for d in (desde, ate):
            if d is not None and (isinstance(d, datetime) or not isinstance(d, date)):
                raise ValidacaoError("Data inválida.")
        if desde and ate and desde > ate:
            raise ValidacaoError("A data inicial deve ser anterior ou igual à final.")
        inicio = datetime.combine(desde, time(0), FUSO_BRASILIA) if desde else None
        fim = datetime.combine(ate, time(0), FUSO_BRASILIA) + timedelta(days=1) if ate else None
        resultado = []
        for o in self._ordens.listar_do_investidor(usuario.id, status=filtro_status, limite=500):
            if filtro_ticker and o.ticker != filtro_ticker:
                continue
            if (inicio and o.criada_em < inicio) or (fim and o.criada_em >= fim):
                continue
            resultado.append(o)
            if len(resultado) >= max(1, min(int(limite), 500)):
                break
        return resultado

    def detalhar_ordem(self, usuario: Usuario, ordem_id: int) -> DetalheOrdem:
        exigir_permissao(usuario, Permissao.ACOMPANHAR_ORDEM)
        registro = self._ordens.obter(inteiro_positivo(ordem_id, "Ordem"))
        if registro is None or registro.investidor_id != usuario.id:
            raise AutorizacaoError("ordem inexistente ou de outro investidor")
        return DetalheOrdem(registro, tuple(self._execucoes.listar_da_ordem(registro.id)))
