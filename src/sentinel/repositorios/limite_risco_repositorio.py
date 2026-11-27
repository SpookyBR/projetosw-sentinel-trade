"""Acesso aos limites de risco por investidor (tabela `limites_risco`)."""
from __future__ import annotations

import sqlite3

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.validacao import inteiro_positivo
from sentinel.repositorios._comum import violou


class LimiteRiscoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def obter(self, investidor_id: int) -> LimiteRisco | None:
        inteiro_positivo(investidor_id, "Investidor")
        linha = self._conn.execute(
            "SELECT investidor_id, max_por_operacao_centavos, max_diario_centavos FROM limites_risco "
            "WHERE investidor_id = ?", (investidor_id,)).fetchone()
        if linha is None:
            return None
        return LimiteRisco(linha["investidor_id"], linha["max_por_operacao_centavos"], linha["max_diario_centavos"])

    def salvar(self, limite: LimiteRisco) -> None:
        """Define ou altera o limite do investidor (RF12 e RF13). A auditoria da alteração é do serviço."""
        try:
            self._conn.execute(
                "INSERT INTO limites_risco (investidor_id, max_por_operacao_centavos, max_diario_centavos) "
                "VALUES (?, ?, ?) ON CONFLICT (investidor_id) DO UPDATE SET "
                "max_por_operacao_centavos = excluded.max_por_operacao_centavos, "
                "max_diario_centavos = excluded.max_diario_centavos",
                (limite.investidor_id, limite.max_por_operacao_centavos, limite.max_diario_centavos))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Investidor inexistente.") from None
            raise
