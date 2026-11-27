"""Acesso à trilha de auditoria (tabela `auditoria`): somente inclusão e leitura.

Não existe UPDATE nem DELETE aqui, e o banco também os bloqueia por gatilho.
O cálculo do hash é do serviço; este repositório apenas grava e lê.
"""
from __future__ import annotations

import sqlite3
from typing import Iterator

from sentinel.dominio.auditoria import RegistroAuditoria
from sentinel.dominio.validacao import inteiro_positivo
from sentinel.repositorios._comum import limitar

def _para_registro(linha: sqlite3.Row) -> RegistroAuditoria:
    return RegistroAuditoria(linha["id"], linha["ocorrido_em"], linha["usuario_id"], linha["acao"], linha["resultado"],
                             linha["correlacao_id"], linha["detalhe"], linha["hash_anterior"], linha["hash_registro"])


class AuditoriaRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def ultimo_hash(self) -> str | None:
        """Hash do último registro (None se a trilha está vazia). Chame dentro da transação que vai inserir."""
        linha = self._conn.execute("SELECT hash_registro FROM auditoria ORDER BY id DESC LIMIT 1").fetchone()
        return linha["hash_registro"] if linha else None

    def inserir(self, registro_sem_id: RegistroAuditoria) -> RegistroAuditoria:
        r = registro_sem_id
        cur = self._conn.execute(
            "INSERT INTO auditoria (ocorrido_em, usuario_id, acao, resultado, correlacao_id, detalhe, hash_anterior, hash_registro) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (r.ocorrido_em, r.usuario_id, r.acao, r.resultado, r.correlacao_id, r.detalhe, r.hash_anterior, r.hash_registro))
        return RegistroAuditoria(cur.lastrowid, r.ocorrido_em, r.usuario_id, r.acao, r.resultado,
                                 r.correlacao_id, r.detalhe, r.hash_anterior, r.hash_registro)

    def listar(self, *, correlacao_id: str | None = None, acao: str | None = None,
               usuario_id: int | None = None, limite: int = 100) -> list[RegistroAuditoria]:
        """Consulta filtrada, mais recentes primeiro, no máximo 500 linhas. Filtros sempre parametrizados."""
        if usuario_id is not None:
            inteiro_positivo(usuario_id, "Usuário")
        linhas = self._conn.execute(
            "SELECT id, ocorrido_em, usuario_id, acao, resultado, correlacao_id, detalhe, hash_anterior, hash_registro "
            "FROM auditoria WHERE (? IS NULL OR correlacao_id = ?) AND (? IS NULL OR acao = ?) "
            "AND (? IS NULL OR usuario_id = ?) ORDER BY id DESC LIMIT ?",
            (correlacao_id, correlacao_id, acao, acao, usuario_id, usuario_id, limitar(limite, 100, 500)))
        return [_para_registro(l) for l in linhas]

    def percorrer(self) -> Iterator[RegistroAuditoria]:
        """Todos os registros em ordem de id, um por vez (para verificar a cadeia sem carregar tudo na memória)."""
        for linha in self._conn.execute("SELECT id, ocorrido_em, usuario_id, acao, resultado, correlacao_id, detalhe, hash_anterior, hash_registro FROM auditoria ORDER BY id"):
            yield _para_registro(linha)
