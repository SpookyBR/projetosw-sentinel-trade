"""Consulta de cotações (RF04, UC04, UC18).

Busca a cotação no provedor externo (simulado) com timeout e retentativa (RT06) e grava no banco, de onde o
serviço de ordens lê a última cotação (RN06, RN07). Se o provedor estiver fora, devolve a última cotação gravada
marcada como não atualizada (degradação controlada, RNF17); sem nenhuma cotação gravada, informa a indisponibilidade.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import IntegracaoIndisponivelError, RetentativasEsgotadasError, ValidacaoError
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import normalizar_ticker
from sentinel.infra.adaptadores import CotacoesSQLite
from sentinel.infra.retentativa import PoliticaRetentativa, chamar_integracao
from sentinel.infra.timeout import TIMEOUT_PADRAO_SEGUNDOS
from sentinel.integracoes.cotacao_provider import CotacaoProvider
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.servicos._comum import agora_utc, transacao_ou_existente

_log = logging.getLogger("sentinel.cotacoes")


@dataclass(frozen=True)
class ResultadoCotacao:
    cotacao: Cotacao
    atualizada: bool  # False: o provedor não respondeu e esta é a última cotação gravada


class CotacaoService:
    def __init__(self, conn: sqlite3.Connection, provedor: CotacaoProvider, *,
                 politica: PoliticaRetentativa = PoliticaRetentativa(),
                 timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
                 relogio: Callable[[], datetime] = agora_utc, dormir: Callable[[float], None] = time.sleep) -> None:
        self._conn = conn
        self._provedor = provedor
        self._politica = politica
        self._timeout = timeout_segundos
        self._relogio = relogio
        self._dormir = dormir
        self._ativos = AtivoRepositorio(conn)
        self._repo = CotacaoRepositorio(conn)
        self._gravadas = CotacoesSQLite(conn)

    def consultar(self, usuario: Usuario, ticker: str) -> ResultadoCotacao:
        exigir_permissao(usuario, Permissao.CONSULTAR_COTACOES)
        simbolo = normalizar_ticker(ticker)
        ativo = self._ativos.obter(simbolo)
        if ativo is None or not ativo.habilitado:
            raise ValidacaoError("Ativo indisponível para negociação.")
        return self._obter(simbolo)

    def listar(self, usuario: Usuario) -> list[ResultadoCotacao]:
        """Cotações de todos os ativos habilitados (uma consulta ao provedor por ativo)."""
        exigir_permissao(usuario, Permissao.CONSULTAR_COTACOES)
        resultados = []
        for ativo in self._ativos.listar(apenas_habilitados=True):
            try:
                resultados.append(self._obter(ativo.ticker))
            except (IntegracaoIndisponivelError, ValidacaoError):
                continue  # ativo sem cotação nenhuma: fica fora da lista
        return resultados

    def _obter(self, ticker: str) -> ResultadoCotacao:
        try:
            cotacao = chamar_integracao(lambda: self._provedor.obter_cotacao(ticker), politica=self._politica,
                                        timeout_segundos=self._timeout, nome="cotacoes", dormir=self._dormir)
        except RetentativasEsgotadasError:
            gravada = self._gravadas.ultima(ticker)
            if gravada is None:
                raise IntegracaoIndisponivelError("provedor de cotações fora e sem cotação gravada") from None
            _log.warning("provedor de cotações indisponível; usando a última cotação gravada ticker=%s", ticker)
            return ResultadoCotacao(gravada, atualizada=False)
        with transacao_ou_existente(self._conn):  # o dado do provedor é validado de novo ao gravar
            self._repo.inserir(cotacao.ticker, cotacao.preco_centavos, cotacao.horario)
        return ResultadoCotacao(cotacao, atualizada=True)
