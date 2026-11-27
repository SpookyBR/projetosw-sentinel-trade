"""Entidade Ordem (abstrata) e suas especializações de compra e venda.

Dinheiro sempre em centavos (inteiro), nunca float.
Atributos privados: só mudam por métodos do próprio objeto.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from enum import Enum

from sentinel.dominio.excecoes import TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem

_TICKER = re.compile(r"^[A-Z]{4}\d{1,2}$")  # ex.: PETR4, BOVA11, HGLG11
_TAMANHO_MAX_CHAVE = 64
QUANTIDADE_MAXIMA_POR_ORDEM = 10_000  # RN05 (valor de referência, configurável pela equipe)


class LadoOrdem(str, Enum):
    COMPRA = "COMPRA"
    VENDA = "VENDA"


class TipoOrdem(str, Enum):
    LIMITE = "LIMITE"
    MERCADO = "MERCADO"


def _inteiro_positivo(valor: object, nome: str) -> int:
    # bool é subclasse de int em Python, então True não pode passar por quantidade.
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise ValidacaoError("%s deve ser um número inteiro positivo." % nome)
    return valor


def _enum(classe: type[Enum], valor: object, nome: str):
    try:
        return classe(valor)
    except ValueError:
        raise ValidacaoError("%s inválido." % nome) from None


class Ordem(ABC):
    """Ordem de compra ou venda de um ativo. Nasce no estado CRIADA."""

    def __init__(
        self,
        investidor_id: int,
        ticker: str,
        quantidade: int,
        tipo: TipoOrdem | str,
        chave_idempotencia: str,
        preco_centavos: int | None = None,
    ) -> None:
        self.__investidor_id = _inteiro_positivo(investidor_id, "Investidor")
        self.__quantidade = _inteiro_positivo(quantidade, "Quantidade")
        if self.__quantidade > QUANTIDADE_MAXIMA_POR_ORDEM:
            raise ValidacaoError("Quantidade acima do máximo de %d por ordem." % QUANTIDADE_MAXIMA_POR_ORDEM)

        if not isinstance(ticker, str) or not _TICKER.match(ticker.strip().upper()):
            raise ValidacaoError("Ticker inválido.")
        self.__ticker = ticker.strip().upper()

        self.__tipo = _enum(TipoOrdem, tipo, "Tipo de ordem")
        if self.__tipo is TipoOrdem.LIMITE:
            self.__preco_centavos = _inteiro_positivo(preco_centavos, "Preço")
        elif preco_centavos is not None:
            raise ValidacaoError("Ordem a mercado não deve informar preço.")
        else:
            self.__preco_centavos = None

        if not isinstance(chave_idempotencia, str) or not chave_idempotencia.strip():
            raise ValidacaoError("Chave de idempotência é obrigatória.")
        if len(chave_idempotencia.strip()) > _TAMANHO_MAX_CHAVE:
            raise ValidacaoError("Chave de idempotência muito longa.")
        self.__chave = chave_idempotencia.strip()

        self.__status = StatusOrdem.CRIADA
        self.__historico: list[tuple[StatusOrdem, StatusOrdem]] = []

    # ---- leitura (sem setters públicos) ----
    @property
    def investidor_id(self) -> int:
        return self.__investidor_id

    @property
    def ticker(self) -> str:
        return self.__ticker

    @property
    def quantidade(self) -> int:
        return self.__quantidade

    @property
    def tipo(self) -> TipoOrdem:
        return self.__tipo

    @property
    def preco_centavos(self) -> int | None:
        return self.__preco_centavos

    @property
    def chave_idempotencia(self) -> str:
        return self.__chave

    @property
    def status(self) -> StatusOrdem:
        return self.__status

    @property
    def historico(self) -> tuple[tuple[StatusOrdem, StatusOrdem], ...]:
        return tuple(self.__historico)

    @property
    @abstractmethod
    def lado(self) -> LadoOrdem:
        """Compra ou venda."""

    @abstractmethod
    def calcular_reserva(self, preco_referencia_centavos: int | None = None) -> int:
        """O que precisa ser reservado para a ordem: centavos (compra) ou quantidade (venda)."""

    # ---- comportamento ----
    def transicionar(self, novo_status: StatusOrdem | str) -> None:
        destino = _enum(StatusOrdem, novo_status, "Status")
        if not self.__status.pode_ir_para(destino):
            raise TransicaoInvalidaError(self.__status.value, destino.value)
        self.__historico.append((self.__status, destino))
        self.__status = destino


class OrdemCompra(Ordem):
    @property
    def lado(self) -> LadoOrdem:
        return LadoOrdem.COMPRA

    def calcular_reserva(self, preco_referencia_centavos: int | None = None) -> int:
        preco = self.preco_centavos if self.tipo is TipoOrdem.LIMITE else preco_referencia_centavos
        if preco is None:
            raise ValidacaoError("Preço de referência obrigatório para ordem a mercado.")
        return self.quantidade * _inteiro_positivo(preco, "Preço")


class OrdemVenda(Ordem):
    @property
    def lado(self) -> LadoOrdem:
        return LadoOrdem.VENDA

    def calcular_reserva(self, preco_referencia_centavos: int | None = None) -> int:
        return self.quantidade
