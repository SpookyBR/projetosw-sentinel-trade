"""Apoio comum aos serviços: relógio injetável e transação reaproveitável."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sentinel.infra.banco import transacao


def agora_utc() -> datetime:
    """Relógio padrão dos serviços. Nos testes é trocado por um relógio controlado."""
    return datetime.now(timezone.utc)


@contextmanager
def transacao_ou_existente(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Abre uma transação, ou participa da que o chamador já abriu (o SQLite não aninha transações)."""
    if conn.in_transaction:
        yield conn
    else:
        with transacao(conn):
            yield conn
