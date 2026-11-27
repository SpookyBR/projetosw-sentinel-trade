"""Funções de validação reutilizáveis pelas entidades do domínio."""
from __future__ import annotations

import re
from enum import Enum
from typing import TypeVar

from sentinel.dominio.excecoes import ValidacaoError

_TICKER = re.compile(r"^[A-Z]{4}\d{1,2}$")  # ex.: PETR4, BOVA11, HGLG11
E = TypeVar("E", bound=Enum)


def inteiro_positivo(valor: object, nome: str) -> int:
    # bool é subclasse de int em Python, então True não pode passar como número.
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise ValidacaoError("%s deve ser um número inteiro positivo." % nome)
    return valor


def inteiro_nao_negativo(valor: object, nome: str) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise ValidacaoError("%s deve ser um número inteiro maior ou igual a zero." % nome)
    return valor


def texto_nao_vazio(valor: object, nome: str, tamanho_max: int) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ValidacaoError("%s é obrigatório." % nome)
    limpo = valor.strip()
    if len(limpo) > tamanho_max:
        raise ValidacaoError("%s deve ter no máximo %d caracteres." % (nome, tamanho_max))
    return limpo


def normalizar_ticker(valor: object) -> str:
    if not isinstance(valor, str) or not _TICKER.match(valor.strip().upper()):
        raise ValidacaoError("Ticker inválido.")
    return valor.strip().upper()


def converter_enum(classe: type[E], valor: object, nome: str) -> E:
    try:
        return classe(valor)
    except ValueError:
        raise ValidacaoError("%s inválido." % nome) from None
