"""Conexão com o banco SQLite, criação do esquema e transações.

Esta é a única camada, junto com `repositorios`, que conhece SQL. Cada thread deve abrir a
sua própria conexão (o SQLite não compartilha conexões entre threads por padrão).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

_RAIZ = Path(__file__).resolve().parents[3]  # src/sentinel/infra/banco.py -> raiz do repositório
CAMINHO_SCHEMA = _RAIZ / "database" / "schema.sql"
CAMINHO_SEED = _RAIZ / "database" / "seed.sql"


def conectar(caminho: str | Path = ":memory:") -> sqlite3.Connection:
    """Abre uma conexão com chaves estrangeiras ativas. Sem isso o SQLite ignora as FKs."""
    conn = sqlite3.connect(str(caminho), isolation_level=None, timeout=5.0)  # isolation_level=None: transações explícitas
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(caminho) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def criar_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(CAMINHO_SCHEMA.read_text(encoding="utf-8"))


def carregar_seed(conn: sqlite3.Connection) -> None:
    conn.executescript(CAMINHO_SEED.read_text(encoding="utf-8"))


@contextmanager
def transacao(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Tudo ou nada: confirma ao final do bloco e desfaz tudo se ocorrer qualquer exceção (RNF14).

    Não aninhar. Use BEGIN IMMEDIATE para travar a escrita desde o início e evitar corridas.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
