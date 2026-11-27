"""Acesso aos ativos negociáveis (tabela `ativos`)."""
from __future__ import annotations

import sqlite3

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import normalizar_ticker
from sentinel.repositorios._comum import violou


def _para_ativo(linha: sqlite3.Row) -> Ativo:
    return Ativo(linha["ticker"], linha["tipo"], bool(linha["habilitado"]))


class AtivoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, ativo: Ativo) -> None:
        try:
            self._conn.execute(
                "INSERT INTO ativos (ticker, tipo, habilitado) VALUES (?, ?, ?)",
                (ativo.ticker, ativo.tipo.value, int(ativo.habilitado)))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "UNIQUE") or violou(erro, "PRIMARY KEY"):
                raise ValidacaoError("Ativo já cadastrado.") from None
            raise

    def obter(self, ticker: object) -> Ativo | None:
        """O ticker é validado (allowlist) antes de ir ao banco; valor fora do padrão levanta ValidacaoError."""
        linha = self._conn.execute(
            "SELECT ticker, tipo, habilitado FROM ativos WHERE ticker = ?", (normalizar_ticker(ticker),)).fetchone()
        return _para_ativo(linha) if linha else None

    def listar(self, apenas_habilitados: bool = False) -> list[Ativo]:
        linhas = self._conn.execute(
            "SELECT ticker, tipo, habilitado FROM ativos WHERE (? = 0 OR habilitado = 1) ORDER BY ticker",
            (1 if apenas_habilitados else 0,))
        return [_para_ativo(l) for l in linhas]

    def salvar(self, ativo: Ativo) -> None:
        """Grava a habilitação e o tipo (gestão de ativos pelo administrador, RF12)."""
        cur = self._conn.execute(
            "UPDATE ativos SET tipo = ?, habilitado = ? WHERE ticker = ?",
            (ativo.tipo.value, int(ativo.habilitado), ativo.ticker))
        if cur.rowcount == 0:
            raise ValidacaoError("Ativo inexistente.")
