"""Ativo negociável: ação, ETF ou fundo imobiliário (RN05)."""
from __future__ import annotations

from enum import Enum

from sentinel.dominio.validacao import converter_enum, normalizar_ticker


class TipoAtivo(str, Enum):
    ACAO = "ACAO"
    ETF = "ETF"
    FII = "FII"


class Ativo:
    def __init__(self, ticker: str, tipo: TipoAtivo | str, habilitado: bool = True) -> None:
        self.__ticker = normalizar_ticker(ticker)
        self.__tipo = converter_enum(TipoAtivo, tipo, "Tipo de ativo")
        self.__habilitado = bool(habilitado)

    @property
    def ticker(self) -> str:
        return self.__ticker

    @property
    def tipo(self) -> TipoAtivo:
        return self.__tipo

    @property
    def habilitado(self) -> bool:
        return self.__habilitado

    def habilitar(self) -> None:
        self.__habilitado = True

    def desabilitar(self) -> None:
        self.__habilitado = False
