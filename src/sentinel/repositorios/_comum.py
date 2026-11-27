"""Utilitários compartilhados pelos repositórios: datas em UTC e tradução de erros do banco.

Todas as datas são gravadas como texto ISO-8601 em UTC e com segundos (ex.: 2026-11-10T12:00:00+00:00).
Esse formato único permite comparar datas como texto direto no SQL (ORDER BY, <, >=).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from sentinel.dominio.excecoes import ValidacaoError


def para_iso(momento: object) -> str:
    """Converte um datetime com fuso para texto ISO em UTC. Datas sem fuso são recusadas."""
    if not isinstance(momento, datetime) or momento.tzinfo is None:
        raise ValidacaoError("Data e hora inválidas.")
    return momento.astimezone(timezone.utc).isoformat(timespec="seconds")


def de_iso(texto: str | None) -> datetime | None:
    """Converte o texto gravado no banco de volta para datetime em UTC."""
    if texto is None:
        return None
    try:
        momento = datetime.fromisoformat(texto)
    except (TypeError, ValueError):
        raise ValidacaoError("Data e hora inválidas.") from None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def violou(erro: sqlite3.IntegrityError, trecho: str) -> bool:
    """True se o erro de integridade do SQLite menciona `trecho` (ex.: 'UNIQUE', 'FOREIGN KEY')."""
    return trecho in str(erro)


def limitar(valor: object, padrao: int, maximo: int) -> int:
    """Limite de linhas de uma consulta: sempre inteiro entre 1 e `maximo`."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        return padrao
    return min(valor, maximo)
