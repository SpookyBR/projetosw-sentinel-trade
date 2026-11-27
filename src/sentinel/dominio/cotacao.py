"""Cotação de um ativo em um instante (RF04, RN06, RN07). Valor imutável; preço em centavos."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, normalizar_ticker


@dataclass(frozen=True)
class Cotacao:
    ticker: str
    preco_centavos: int
    horario: datetime  # sempre com fuso, para a idade da cotação ser comparável (RN07)
    variacao_bps: int = 0  # variação simulada em pontos-base (100 = 1%)

    def __post_init__(self) -> None:
        object.__setattr__(self, "ticker", normalizar_ticker(self.ticker))
        inteiro_positivo(self.preco_centavos, "Preço da cotação")
        if not isinstance(self.horario, datetime) or self.horario.utcoffset() is None:
            raise ValidacaoError("O horário da cotação deve informar o fuso.")
        if isinstance(self.variacao_bps, bool) or not isinstance(self.variacao_bps, int):
            raise ValidacaoError("Variação inválida.")
