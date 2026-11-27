"""Acesso às notificações dos investidores (tabela `notificacoes`)."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, texto_nao_vazio
from sentinel.repositorios._comum import de_iso, limitar, para_iso, violou

_TIPO = re.compile(r"^[A-Z_]{3,40}$")  # allowlist de formato: ORDEM_EXECUTADA, ORDEM_REJEITADA, FALHA_CORRETORA...


@dataclass(frozen=True)
class Notificacao:
    id: int
    usuario_id: int
    tipo: str
    mensagem: str
    criada_em: datetime
    enviada_em: datetime | None


def _para_notificacao(linha: sqlite3.Row) -> Notificacao:
    return Notificacao(linha["id"], linha["usuario_id"], linha["tipo"], linha["mensagem"],
                       de_iso(linha["criada_em"]), de_iso(linha["enviada_em"]))  # type: ignore[arg-type]


class NotificacaoRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, usuario_id: int, tipo: str, mensagem: str, criada_em: datetime) -> Notificacao:
        inteiro_positivo(usuario_id, "Usuário")
        if not isinstance(tipo, str) or not _TIPO.match(tipo):
            raise ValidacaoError("Tipo de notificação inválido.")
        texto = texto_nao_vazio(mensagem, "Mensagem", 500)
        try:
            cur = self._conn.execute(
                "INSERT INTO notificacoes (usuario_id, tipo, mensagem, criada_em) VALUES (?, ?, ?, ?)",
                (usuario_id, tipo, texto, para_iso(criada_em)))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Usuário inexistente.") from None
            raise
        return self.obter(cur.lastrowid)  # type: ignore[return-value]

    def obter(self, notificacao_id: int) -> Notificacao | None:
        linha = self._conn.execute(
            "SELECT id, usuario_id, tipo, mensagem, criada_em, enviada_em FROM notificacoes WHERE id = ?",
            (inteiro_positivo(notificacao_id, "Notificação"),)).fetchone()
        return _para_notificacao(linha) if linha else None

    def listar_do_usuario(self, usuario_id: int, apenas_nao_enviadas: bool = False, limite: int = 50) -> list[Notificacao]:
        """Só devolve notificações do `usuario_id` informado (RNF08). Mais recentes primeiro."""
        inteiro_positivo(usuario_id, "Usuário")
        linhas = self._conn.execute(
            "SELECT id, usuario_id, tipo, mensagem, criada_em, enviada_em FROM notificacoes "
            "WHERE usuario_id = ? AND (? = 0 OR enviada_em IS NULL) ORDER BY id DESC LIMIT ?",
            (usuario_id, 1 if apenas_nao_enviadas else 0, limitar(limite, 50, 500)))
        return [_para_notificacao(l) for l in linhas]

    def listar_nao_enviadas(self, limite: int = 50) -> list[Notificacao]:
        """Pendentes de entrega, de todos os usuários, mais antigas primeiro (uso interno do despacho)."""
        linhas = self._conn.execute(
            "SELECT id, usuario_id, tipo, mensagem, criada_em, enviada_em FROM notificacoes "
            "WHERE enviada_em IS NULL ORDER BY id LIMIT ?", (limitar(limite, 50, 500),))
        return [_para_notificacao(l) for l in linhas]

    def marcar_enviada(self, notificacao_id: int, enviada_em: datetime) -> bool:
        """True se marcou agora; False se já estava enviada (não envia duas vezes a mesma notificação)."""
        cur = self._conn.execute(
            "UPDATE notificacoes SET enviada_em = ? WHERE id = ? AND enviada_em IS NULL",
            (para_iso(enviada_em), inteiro_positivo(notificacao_id, "Notificação")))
        return cur.rowcount == 1
