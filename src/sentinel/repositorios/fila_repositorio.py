"""Acesso à fila de ordens (tabela `fila_ordens`): processamento assíncrono simulado.

Estados: PENDENTE -> PROCESSANDO -> CONCLUIDA. Cancelamentos têm prioridade sobre envios (RN14).
A restrição UNIQUE (ordem, tipo) impede enfileirar duas vezes o mesmo trabalho.
Cada worker usa a sua própria conexão; reservar o próximo item é protegido por compare-and-swap.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import converter_enum, inteiro_positivo
from sentinel.repositorios._comum import de_iso, para_iso, violou


class TipoItemFila(str, Enum):
    ENVIO = "ENVIO"
    CANCELAMENTO = "CANCELAMENTO"


@dataclass(frozen=True)
class ItemFila:
    id: int
    ordem_id: int
    tipo: TipoItemFila
    estado: str
    tentativas: int
    proxima_tentativa_em: datetime
    criada_em: datetime


def _para_item(linha: sqlite3.Row) -> ItemFila:
    return ItemFila(linha["id"], linha["ordem_id"], converter_enum(TipoItemFila, linha["tipo"], "Tipo"),
                    linha["estado"], linha["tentativas"],
                    de_iso(linha["proxima_tentativa_em"]), de_iso(linha["criada_em"]))  # type: ignore[arg-type]


class FilaRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def enfileirar(self, ordem_id: int, tipo: TipoItemFila | str, agora: datetime,
                   proxima_tentativa_em: datetime | None = None) -> ItemFila:
        """Coloca a ordem na fila. Se o mesmo trabalho já existe, devolve o existente (idempotente)."""
        inteiro_positivo(ordem_id, "Ordem")
        tipo_item = converter_enum(TipoItemFila, tipo, "Tipo de item")
        momento = para_iso(agora)
        try:
            self._conn.execute(
                "INSERT OR IGNORE INTO fila_ordens (ordem_id, tipo, estado, tentativas, proxima_tentativa_em, criada_em) "
                "VALUES (?, ?, 'PENDENTE', 0, ?, ?)",
                (ordem_id, tipo_item.value, para_iso(proxima_tentativa_em) if proxima_tentativa_em else momento, momento))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Ordem inexistente.") from None
            raise
        linha = self._conn.execute(
            "SELECT id, ordem_id, tipo, estado, tentativas, proxima_tentativa_em, criada_em FROM fila_ordens WHERE ordem_id = ? AND tipo = ?", (ordem_id, tipo_item.value)).fetchone()
        return _para_item(linha)

    def obter(self, item_id: int) -> ItemFila | None:
        linha = self._conn.execute(
            "SELECT id, ordem_id, tipo, estado, tentativas, proxima_tentativa_em, criada_em FROM fila_ordens WHERE id = ?", (inteiro_positivo(item_id, "Item"),)).fetchone()
        return _para_item(linha) if linha else None

    def obter_por_ordem(self, ordem_id: int, tipo: TipoItemFila | str) -> ItemFila | None:
        """O item de um tipo para a ordem, se existir (há no máximo um, pela restrição UNIQUE)."""
        tipo_item = converter_enum(TipoItemFila, tipo, "Tipo de item")
        linha = self._conn.execute(
            "SELECT id, ordem_id, tipo, estado, tentativas, proxima_tentativa_em, criada_em FROM fila_ordens "
            "WHERE ordem_id = ? AND tipo = ?", (inteiro_positivo(ordem_id, "Ordem"), tipo_item.value)).fetchone()
        return _para_item(linha) if linha else None

    def reservar_proximo(self, agora: datetime) -> ItemFila | None:
        """Pega o próximo item PENDENTE já vencido (cancelamentos primeiro) e o marca PROCESSANDO.

        Soma 1 em `tentativas`. Devolve None se não há nada a processar.
        """
        momento = para_iso(agora)
        for _ in range(3):  # repete se outro worker reservar o mesmo item no meio
            linha = self._conn.execute(
                "SELECT id, ordem_id, tipo, estado, tentativas, proxima_tentativa_em, criada_em FROM fila_ordens WHERE estado = 'PENDENTE' AND proxima_tentativa_em <= ? "
                "ORDER BY CASE tipo WHEN 'CANCELAMENTO' THEN 0 ELSE 1 END, id LIMIT 1", (momento,)).fetchone()
            if linha is None:
                return None
            cur = self._conn.execute(
                "UPDATE fila_ordens SET estado = 'PROCESSANDO', tentativas = tentativas + 1 "
                "WHERE id = ? AND estado = 'PENDENTE'", (linha["id"],))
            if cur.rowcount == 1:
                return self.obter(linha["id"])
        return None

    def concluir(self, item_id: int) -> None:
        cur = self._conn.execute(
            "UPDATE fila_ordens SET estado = 'CONCLUIDA' WHERE id = ? AND estado = 'PROCESSANDO'",
            (inteiro_positivo(item_id, "Item"),))
        if cur.rowcount == 0:
            raise ValidacaoError("Item da fila não está em processamento.")

    def reagendar(self, item_id: int, proxima_tentativa_em: datetime) -> None:
        """Devolve o item à fila para uma nova tentativa (retentativa com espera crescente: quem calcula é o worker)."""
        cur = self._conn.execute(
            "UPDATE fila_ordens SET estado = 'PENDENTE', proxima_tentativa_em = ? WHERE id = ? AND estado = 'PROCESSANDO'",
            (para_iso(proxima_tentativa_em), inteiro_positivo(item_id, "Item")))
        if cur.rowcount == 0:
            raise ValidacaoError("Item da fila não está em processamento.")

    def antecipar_pendentes(self, agora: datetime) -> int:
        """Itens PENDENTE agendados para o futuro passam a vencer agora (a integração voltou). Devolve quantos."""
        momento = para_iso(agora)
        return self._conn.execute(
            "UPDATE fila_ordens SET proxima_tentativa_em = ? WHERE estado = 'PENDENTE' AND proxima_tentativa_em > ?",
            (momento, momento)).rowcount

    def recuperar_processando(self) -> int:
        """Ao reiniciar o sistema: itens que ficaram PROCESSANDO voltam a PENDENTE. Devolve quantos voltaram.

        Reprocessar é seguro porque o envio à corretora usa a chave de idempotência (RNF11, RNF13).
        """
        return self._conn.execute("UPDATE fila_ordens SET estado = 'PENDENTE' WHERE estado = 'PROCESSANDO'").rowcount

    def contar_por_estado(self) -> dict[str, int]:
        resultado = {"PENDENTE": 0, "PROCESSANDO": 0, "CONCLUIDA": 0}
        for linha in self._conn.execute("SELECT estado, COUNT(*) AS n FROM fila_ordens GROUP BY estado"):
            resultado[linha["estado"]] = linha["n"]
        return resultado
