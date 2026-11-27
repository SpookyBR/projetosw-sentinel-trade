"""Provedor de cotações (RF04, UC18): interface e implementação simulada (RT01).

Os serviços dependem só de `CotacaoProvider`. A implementação simulada gera preços por passeio
aleatório em torno de um preço de referência, com latência e falhas configuráveis.
O dado que vem do provedor é tratado como não confiável: a `Cotacao` do domínio valida ticker,
preço e horário, e o repositório valida de novo antes de gravar.
"""
from __future__ import annotations

import random
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Callable, Mapping

from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, normalizar_ticker
from sentinel.integracoes._simulacao import ComportamentoSimulado

OSCILACAO_MAXIMA_BPS = 50  # cada consulta varia no máximo 0,5% em relação ao último preço simulado


class CotacaoProvider(ABC):
    """Contrato do provedor externo de cotações."""

    @abstractmethod
    def obter_cotacao(self, ticker: str) -> Cotacao:
        """Cotação atual do ativo. Levanta IntegracaoIndisponivelError se o provedor falhar
        e ValidacaoError se o ativo não for coberto pelo provedor."""

    @abstractmethod
    def tickers_cobertos(self) -> frozenset[str]:
        """Ativos para os quais o provedor fornece cotação."""


class ProvedorCotacoesSimulado(CotacaoProvider):
    """Provedor simulado. `precos_referencia` (em centavos) é o preço de abertura de cada ativo.

    A variação informada na cotação (`variacao_bps`) é medida contra esse preço de referência.
    """

    def __init__(
        self,
        precos_referencia: Mapping[str, int],
        *,
        comportamento: ComportamentoSimulado | None = None,
        relogio: Callable[[], datetime] | None = None,
        semente: int | None = None,
        oscilacao_maxima_bps: int = OSCILACAO_MAXIMA_BPS,
    ) -> None:
        if isinstance(oscilacao_maxima_bps, bool) or not isinstance(oscilacao_maxima_bps, int) \
                or not 0 <= oscilacao_maxima_bps <= 1000:
            raise ValidacaoError("Oscilação máxima inválida.")
        self.__referencia = {normalizar_ticker(t): inteiro_positivo(p, "Preço de referência")
                             for t, p in precos_referencia.items()}
        self.__atual = dict(self.__referencia)
        self.__comportamento = comportamento or ComportamentoSimulado()
        self.__relogio = relogio or (lambda: datetime.now(timezone.utc))
        self.__aleatorio = random.Random(semente)  # simulação de mercado, não criptografia
        self.__oscilacao = oscilacao_maxima_bps
        self.__trava = threading.Lock()

    @property
    def comportamento(self) -> ComportamentoSimulado:
        return self.__comportamento

    def tickers_cobertos(self) -> frozenset[str]:
        with self.__trava:
            return frozenset(self.__referencia)

    def definir_referencia(self, ticker: str, preco_centavos: int) -> None:
        """Passa a cobrir o ativo (ou troca o preço de referência dele). Usado ao cadastrar um ativo novo."""
        simbolo = normalizar_ticker(ticker)
        preco = inteiro_positivo(preco_centavos, "Preço de referência")
        with self.__trava:
            self.__referencia[simbolo] = preco
            self.__atual[simbolo] = preco

    def obter_cotacao(self, ticker: str) -> Cotacao:
        simbolo = normalizar_ticker(ticker)
        with self.__trava:
            coberto = simbolo in self.__referencia
        if not coberto:
            raise ValidacaoError("Ativo sem cotação no provedor.")
        self.__comportamento.aplicar("provedor de cotações")
        with self.__trava:
            passo_bps = self.__aleatorio.randint(-self.__oscilacao, self.__oscilacao)
            novo = max(1, (self.__atual[simbolo] * (10_000 + passo_bps) + 5_000) // 10_000)
            self.__atual[simbolo] = novo
            referencia = self.__referencia[simbolo]
        variacao = _variacao_bps(novo, referencia)
        return Cotacao(simbolo, novo, self.__relogio(), variacao)


def _variacao_bps(preco: int, referencia: int) -> int:
    """Variação em pontos-base, truncada em direção a zero (só inteiros, sem float)."""
    diferenca = (preco - referencia) * 10_000
    return diferenca // referencia if diferenca >= 0 else -((-diferenca) // referencia)
