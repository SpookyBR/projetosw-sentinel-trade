"""Acesso às reservas das ordens validadas (tabela `reservas`, RN09).

A conta e a posição guardam o total reservado do investidor; esta tabela guarda a parte de cada ordem,
para liquidar (consumir) e devolver (liberar) exatamente o que aquela ordem reservou.
O CHECK do banco impede consumir ou liberar mais do que foi reservado.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import Enum

from sentinel.dominio.auditoria import validar_correlacao
from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import converter_enum, inteiro_positivo
from sentinel.repositorios._comum import violou


class TipoReserva(str, Enum):
    SALDO = "SALDO"            # compra: centavos
    QUANTIDADE = "QUANTIDADE"  # venda: unidades do ativo


@dataclass(frozen=True)
class Reserva:
    ordem_id: int
    tipo: TipoReserva
    valor_reservado: int
    valor_consumido: int
    valor_liberado: int
    correlacao_id: str

    @property
    def restante(self) -> int:
        return self.valor_reservado - self.valor_consumido - self.valor_liberado


def _para_reserva(linha: sqlite3.Row) -> Reserva:
    return Reserva(linha["ordem_id"], converter_enum(TipoReserva, linha["tipo"], "Tipo de reserva"),
                   linha["valor_reservado"], linha["valor_consumido"], linha["valor_liberado"], linha["correlacao_id"])


class ReservaRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def registrar(self, ordem_id: int, tipo: TipoReserva | str, valor: int, correlacao_id: str) -> Reserva:
        inteiro_positivo(ordem_id, "Ordem")
        tipo_valido = converter_enum(TipoReserva, tipo, "Tipo de reserva")
        inteiro_positivo(valor, "Valor reservado")
        validar_correlacao(correlacao_id)
        try:
            self._conn.execute(
                "INSERT INTO reservas (ordem_id, tipo, valor_reservado, correlacao_id) VALUES (?, ?, ?, ?)",
                (ordem_id, tipo_valido.value, valor, correlacao_id))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "UNIQUE") or violou(erro, "PRIMARY KEY"):
                raise ValidacaoError("A ordem já possui reserva.") from None
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Ordem inexistente.") from None
            raise
        return self.obter(ordem_id)  # type: ignore[return-value]

    def obter(self, ordem_id: int) -> Reserva | None:
        linha = self._conn.execute(
            "SELECT ordem_id, tipo, valor_reservado, valor_consumido, valor_liberado, correlacao_id "
            "FROM reservas WHERE ordem_id = ?", (inteiro_positivo(ordem_id, "Ordem"),)).fetchone()
        return _para_reserva(linha) if linha else None

    def consumir(self, ordem_id: int, valor: int) -> Reserva:
        """Execução: parte da reserva sai da conta (compra) ou da carteira (venda)."""
        return self._somar(ordem_id, "valor_consumido", valor)

    def liberar(self, ordem_id: int, valor: int) -> Reserva:
        """Rejeição ou cancelamento: parte da reserva volta a ficar disponível."""
        return self._somar(ordem_id, "valor_liberado", valor)

    def _somar(self, ordem_id: int, coluna: str, valor: int) -> Reserva:
        inteiro_positivo(valor, "Valor")
        sql = {  # coluna vem de uma lista fixa, nunca do usuário
            "valor_consumido": "UPDATE reservas SET valor_consumido = valor_consumido + ? WHERE ordem_id = ?",
            "valor_liberado": "UPDATE reservas SET valor_liberado = valor_liberado + ? WHERE ordem_id = ?",
        }[coluna]
        try:
            cur = self._conn.execute(sql, (valor, inteiro_positivo(ordem_id, "Ordem")))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "CHECK"):
                raise ValidacaoError("O valor excede o restante da reserva da ordem.") from None
            raise
        if cur.rowcount == 0:
            raise ValidacaoError("Reserva inexistente.")
        return self.obter(ordem_id)  # type: ignore[return-value]
