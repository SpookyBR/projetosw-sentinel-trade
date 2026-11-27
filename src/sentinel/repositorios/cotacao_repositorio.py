"""Acesso às cotações recebidas do provedor (tabela `cotacoes`). Preços em centavos."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, normalizar_ticker
from sentinel.repositorios._comum import de_iso, limitar, para_iso, violou


@dataclass(frozen=True)
class RegistroCotacao:
    ticker: str
    preco_centavos: int
    cotado_em: datetime


def _para_registro(linha: sqlite3.Row) -> RegistroCotacao:
    return RegistroCotacao(linha["ticker"], linha["preco_centavos"], de_iso(linha["cotado_em"]))  # type: ignore[arg-type]


class CotacaoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, ticker: object, preco_centavos: int, cotado_em: datetime) -> RegistroCotacao:
        """Grava uma cotação. O dado do provedor é tratado como não confiável: valida de novo antes de gravar."""
        simbolo = normalizar_ticker(ticker)
        preco = inteiro_positivo(preco_centavos, "Preço")
        texto_data = para_iso(cotado_em)
        try:
            self._conn.execute(
                "INSERT INTO cotacoes (ticker, preco_centavos, cotado_em) VALUES (?, ?, ?)",
                (simbolo, preco, texto_data))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Ativo inexistente.") from None
            raise
        return RegistroCotacao(simbolo, preco, de_iso(texto_data))  # type: ignore[arg-type]

    def ultima(self, ticker: object) -> RegistroCotacao | None:
        linha = self._conn.execute(
            "SELECT ticker, preco_centavos, cotado_em FROM cotacoes WHERE ticker = ? "
            "ORDER BY cotado_em DESC, id DESC LIMIT 1", (normalizar_ticker(ticker),)).fetchone()
        return _para_registro(linha) if linha else None

    def historico(self, ticker: object, limite: int = 50) -> list[RegistroCotacao]:
        """Cotações mais recentes primeiro. Máximo de 500 linhas por consulta."""
        return [_para_registro(l) for l in self._conn.execute(
            "SELECT ticker, preco_centavos, cotado_em FROM cotacoes WHERE ticker = ? "
            "ORDER BY cotado_em DESC, id DESC LIMIT ?", (normalizar_ticker(ticker), limitar(limite, 50, 500)))]
