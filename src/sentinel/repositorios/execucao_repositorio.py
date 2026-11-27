"""Acesso às execuções das ordens (tabela `execucoes`): cada parcela executada pela bolsa (RF09)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo
from sentinel.repositorios._comum import de_iso, para_iso, violou


@dataclass(frozen=True)
class Execucao:
    id: int
    ordem_id: int
    quantidade: int
    preco_centavos: int
    executada_em: datetime


class ExecucaoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, ordem_id: int, quantidade: int, preco_centavos: int, executada_em: datetime) -> Execucao:
        inteiro_positivo(ordem_id, "Ordem")
        inteiro_positivo(quantidade, "Quantidade")
        inteiro_positivo(preco_centavos, "Preço")
        momento = para_iso(executada_em)
        try:
            cur = self._conn.execute(
                "INSERT INTO execucoes (ordem_id, quantidade, preco_centavos, executada_em) VALUES (?, ?, ?, ?)",
                (ordem_id, quantidade, preco_centavos, momento))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Ordem inexistente.") from None
            raise
        return Execucao(cur.lastrowid, ordem_id, quantidade, preco_centavos, de_iso(momento))  # type: ignore[arg-type]

    def listar_da_ordem(self, ordem_id: int) -> list[Execucao]:
        return [Execucao(l["id"], l["ordem_id"], l["quantidade"], l["preco_centavos"], de_iso(l["executada_em"]))  # type: ignore[arg-type]
                for l in self._conn.execute(
                    "SELECT id, ordem_id, quantidade, preco_centavos, executada_em FROM execucoes WHERE ordem_id = ? ORDER BY id",
                    (inteiro_positivo(ordem_id, "Ordem"),))]
