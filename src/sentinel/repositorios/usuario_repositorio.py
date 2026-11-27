"""Acesso a usuários e ao segredo de MFA (tabelas `usuarios` e `mfa_segredos`).

Só este módulo escreve SQL sobre usuários. Todas as consultas são parametrizadas.
O hash da senha é gravado e lido aqui, mas nunca registrado em log.
Observação: o segredo de MFA fica em texto no banco (o plano da fase prevê isso para o TOTP simulado);
em produção ele seria cifrado em repouso.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor, Investidor, Perfil, Usuario
from sentinel.dominio.validacao import converter_enum, inteiro_positivo
from sentinel.repositorios._comum import de_iso, limitar, para_iso, violou

_CLASSES: dict[Perfil, type[Usuario]] = {
    Perfil.INVESTIDOR: Investidor,
    Perfil.ADMINISTRADOR: Administrador,
    Perfil.ANALISTA_RISCO: AnalistaRisco,
    Perfil.AUDITOR: Auditor,
}
def _para_usuario(linha: sqlite3.Row) -> Usuario:
    classe = _CLASSES[converter_enum(Perfil, linha["perfil"], "Perfil")]
    return classe(
        linha["id"], linha["nome"], linha["email"], linha["hash_senha"],
        tentativas_falhas=linha["tentativas_falhas"], bloqueado_ate=de_iso(linha["bloqueado_ate"]),
    )


class UsuarioRepositorio:
    """Não abre nem fecha transações: quem controla o "tudo ou nada" é o serviço (ver `infra.banco.transacao`)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, nome: str, email: str, hash_senha: str, perfil: Perfil | str, criado_em: datetime) -> Usuario:
        perfil_enum = converter_enum(Perfil, perfil, "Perfil")
        # Constrói a entidade antes do SQL: o domínio valida e normaliza nome, e-mail (minúsculo) e hash.
        candidato = _CLASSES[perfil_enum](1, nome, email, hash_senha)
        try:
            cur = self._conn.execute(
                "INSERT INTO usuarios (nome, email, hash_senha, perfil, criado_em) VALUES (?, ?, ?, ?, ?)",
                (candidato.nome, candidato.email, candidato.hash_senha, perfil_enum.value, para_iso(criado_em)))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "UNIQUE"):
                raise ValidacaoError("E-mail já cadastrado.") from None
            raise
        return _CLASSES[perfil_enum](cur.lastrowid, candidato.nome, candidato.email, candidato.hash_senha)

    def obter_por_id(self, usuario_id: int) -> Usuario | None:
        inteiro_positivo(usuario_id, "Identificador")
        linha = self._conn.execute("SELECT id, nome, email, hash_senha, perfil, tentativas_falhas, bloqueado_ate FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        return _para_usuario(linha) if linha else None

    def obter_por_email(self, email: object) -> Usuario | None:
        """Busca por e-mail sem diferenciar maiúsculas. Entrada que não é texto simplesmente não encontra nada."""
        if not isinstance(email, str):
            return None
        linha = self._conn.execute(
            "SELECT id, nome, email, hash_senha, perfil, tentativas_falhas, bloqueado_ate FROM usuarios WHERE email = ?", (email.strip().lower(),)).fetchone()
        return _para_usuario(linha) if linha else None

    def listar(self, perfil: Perfil | str | None = None, limite: int = 200) -> list[Usuario]:
        """Usuários em ordem de id, opcionalmente de um perfil (telas administrativas). Máximo de 500."""
        filtro = converter_enum(Perfil, perfil, "Perfil").value if perfil is not None else None
        linhas = self._conn.execute(
            "SELECT id, nome, email, hash_senha, perfil, tentativas_falhas, bloqueado_ate FROM usuarios "
            "WHERE (? IS NULL OR perfil = ?) ORDER BY id LIMIT ?", (filtro, filtro, limitar(limite, 200, 500)))
        return [_para_usuario(l) for l in linhas]

    def salvar_estado_login(self, usuario: Usuario) -> None:
        """Grava tentativas inválidas e bloqueio (RN12) depois que o domínio atualizou o estado."""
        bloqueado = usuario.bloqueado_ate
        cur = self._conn.execute(
            "UPDATE usuarios SET tentativas_falhas = ?, bloqueado_ate = ? WHERE id = ?",
            (usuario.tentativas_falhas, para_iso(bloqueado) if bloqueado else None, usuario.id))
        if cur.rowcount == 0:
            raise ValidacaoError("Usuário inexistente.")

    # ---- segundo fator ----
    def salvar_segredo_mfa(self, usuario_id: int, segredo: str) -> None:
        """Cria ou troca o segredo do usuário. Trocar o segredo zera o controle de anti-replay."""
        inteiro_positivo(usuario_id, "Identificador")
        if not isinstance(segredo, str) or not segredo.strip():
            raise ValidacaoError("Segredo de MFA inválido.")
        self._conn.execute(
            "INSERT INTO mfa_segredos (usuario_id, segredo, ultimo_passo_usado) VALUES (?, ?, NULL) "
            "ON CONFLICT (usuario_id) DO UPDATE SET segredo = excluded.segredo, ultimo_passo_usado = NULL",
            (usuario_id, segredo.strip()))

    def obter_segredo_mfa(self, usuario_id: int) -> str | None:
        inteiro_positivo(usuario_id, "Identificador")
        linha = self._conn.execute("SELECT segredo FROM mfa_segredos WHERE usuario_id = ?", (usuario_id,)).fetchone()
        return linha["segredo"] if linha else None

    def registrar_passo_mfa(self, usuario_id: int, passo: int) -> bool:
        """Anti-replay: aceita o passo de tempo só se for maior que o último usado. Atômico (um UPDATE)."""
        inteiro_positivo(usuario_id, "Identificador")
        if isinstance(passo, bool) or not isinstance(passo, int) or passo < 0:
            raise ValidacaoError("Passo de MFA inválido.")
        cur = self._conn.execute(
            "UPDATE mfa_segredos SET ultimo_passo_usado = ? "
            "WHERE usuario_id = ? AND (ultimo_passo_usado IS NULL OR ultimo_passo_usado < ?)",
            (passo, usuario_id, passo))
        return cur.rowcount == 1
