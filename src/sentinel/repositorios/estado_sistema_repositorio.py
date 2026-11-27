"""Acesso ao modo de operação do sistema (tabela `estado_sistema`, linha única; RN14, RF17)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.repositorios._comum import de_iso, para_iso

_MODOS = ("NORMAL", "SEGURO")


@dataclass(frozen=True)
class EstadoSistema:
    modo: str
    atualizado_em: datetime | None


class EstadoSistemaRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def obter(self) -> EstadoSistema:
        linha = self._conn.execute("SELECT modo, atualizado_em FROM estado_sistema WHERE id = 1").fetchone()
        if linha is None:  # esquema sem a linha inicial: o padrão seguro é operar normalmente e registrar ao mudar
            return EstadoSistema("NORMAL", None)
        try:
            momento = de_iso(linha["atualizado_em"])
        except ValidacaoError:  # o valor inicial vem do datetime('now') do SQLite, sem fuso
            momento = None
        return EstadoSistema(linha["modo"], momento)

    def definir(self, modo: str, agora: datetime) -> bool:
        """Grava o modo. Devolve True se mudou (False se já estava nele)."""
        if modo not in _MODOS:
            raise ValidacaoError("Modo de operação inválido.")
        cur = self._conn.execute(
            "INSERT INTO estado_sistema (id, modo, atualizado_em) VALUES (1, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET modo = excluded.modo, atualizado_em = excluded.atualizado_em "
            "WHERE estado_sistema.modo <> excluded.modo", (modo, para_iso(agora)))
        return cur.rowcount == 1
