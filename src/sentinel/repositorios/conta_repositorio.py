"""Acesso às contas dos investidores (tabela `contas`). Valores em centavos."""
from __future__ import annotations

import sqlite3

from sentinel.dominio.conta import Conta
from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_nao_negativo, inteiro_positivo
from sentinel.repositorios._comum import violou


def _para_conta(linha: sqlite3.Row) -> Conta:
    return Conta(linha["investidor_id"], linha["saldo_disponivel_centavos"], linha["saldo_reservado_centavos"])


class ContaRepositorio:
    """O domínio (`Conta`) muda o saldo; este repositório só grava o resultado."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def criar(self, investidor_id: int, saldo_inicial_centavos: int = 0) -> Conta:
        inteiro_positivo(investidor_id, "Investidor")
        inteiro_nao_negativo(saldo_inicial_centavos, "Saldo inicial")
        try:
            self._conn.execute(
                "INSERT INTO contas (investidor_id, saldo_disponivel_centavos, saldo_reservado_centavos) VALUES (?, ?, 0)",
                (investidor_id, saldo_inicial_centavos))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "UNIQUE") or violou(erro, "PRIMARY KEY"):
                raise ValidacaoError("O investidor já possui conta.") from None
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Investidor inexistente.") from None
            raise
        return Conta(investidor_id, saldo_inicial_centavos)

    def obter(self, investidor_id: int) -> Conta | None:
        inteiro_positivo(investidor_id, "Investidor")
        linha = self._conn.execute(
            "SELECT investidor_id, saldo_disponivel_centavos, saldo_reservado_centavos FROM contas WHERE investidor_id = ?",
            (investidor_id,)).fetchone()
        return _para_conta(linha) if linha else None

    def salvar(self, conta: Conta) -> None:
        cur = self._conn.execute(
            "UPDATE contas SET saldo_disponivel_centavos = ?, saldo_reservado_centavos = ? WHERE investidor_id = ?",
            (conta.saldo_disponivel_centavos, conta.saldo_reservado_centavos, conta.investidor_id))
        if cur.rowcount == 0:
            raise ValidacaoError("Conta inexistente.")
