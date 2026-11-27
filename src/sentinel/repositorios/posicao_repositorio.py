"""Acesso às posições (carteira) dos investidores (tabela `posicoes`)."""
from __future__ import annotations

import sqlite3

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.validacao import inteiro_positivo, normalizar_ticker
from sentinel.repositorios._comum import violou

def _para_posicao(linha: sqlite3.Row) -> Posicao:
    return Posicao(linha["investidor_id"], linha["ticker"], linha["quantidade_disponivel"],
                   linha["quantidade_reservada"], linha["preco_medio_centavos"])


class PosicaoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def obter(self, investidor_id: int, ticker: object) -> Posicao | None:
        inteiro_positivo(investidor_id, "Investidor")
        linha = self._conn.execute(
            "SELECT investidor_id, ticker, quantidade_disponivel, quantidade_reservada, preco_medio_centavos FROM posicoes WHERE investidor_id = ? AND ticker = ?",
            (investidor_id, normalizar_ticker(ticker))).fetchone()
        return _para_posicao(linha) if linha else None

    def listar_do_investidor(self, investidor_id: int) -> list[Posicao]:
        """Carteira do investidor (RF03). Só devolve as posições do `investidor_id` informado (RNF08)."""
        inteiro_positivo(investidor_id, "Investidor")
        return [_para_posicao(l) for l in self._conn.execute(
            "SELECT investidor_id, ticker, quantidade_disponivel, quantidade_reservada, preco_medio_centavos FROM posicoes WHERE investidor_id = ? ORDER BY ticker", (investidor_id,))]

    def salvar(self, posicao: Posicao) -> None:
        """Insere a posição ou atualiza a existente."""
        try:
            self._conn.execute(
                "INSERT INTO posicoes (investidor_id, ticker, quantidade_disponivel, quantidade_reservada, preco_medio_centavos) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (investidor_id, ticker) DO UPDATE SET "
                "quantidade_disponivel = excluded.quantidade_disponivel, "
                "quantidade_reservada = excluded.quantidade_reservada, "
                "preco_medio_centavos = excluded.preco_medio_centavos",
                (posicao.investidor_id, posicao.ticker, posicao.quantidade_disponivel,
                 posicao.quantidade_reservada, posicao.preco_medio_centavos))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Investidor ou ativo inexistente.") from None
            raise
