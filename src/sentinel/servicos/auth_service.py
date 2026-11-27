"""Autenticação com senha e segundo fator (RF01, RF02, RNF01) e gestão de usuários.

Fluxo: `autenticar_senha` (senha correta) -> sessão PENDENTE -> `validar_mfa` (código TOTP) -> sessão COMPLETA.
Só a sessão completa dá acesso (`obter_usuario`, `autorizar`).

Segurança aplicada:
- mensagem única para qualquer falha de login (não revela se o e-mail existe) e tempo parecido nos dois casos;
- bloqueio temporário após tentativas inválidas, de senha ou de MFA (RN12);
- anti-replay do código TOTP (o mesmo código não vale duas vezes);
- sessões em memória, com token aleatório (guardado só como hash) e validade;
- senhas, códigos, segredos e tokens nunca vão para log nem para a auditoria;
- todo evento (sucesso, falha, bloqueio, acesso negado) é auditado.

Cada instância usa a conexão da sua thread. As sessões vivem na instância, então ela deve ser única no processo.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria, validar_correlacao
from sentinel.dominio.excecoes import AutenticacaoError, AutorizacaoError
from sentinel.dominio.usuario import Perfil, Permissao, Usuario
from sentinel.dominio.validacao import converter_enum
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.seguranca.mfa import encontrar_passo_valido, gerar_segredo, uri_provisionamento
from sentinel.seguranca.senha import gerar_hash, validar_politica_senha, verificar_senha
from sentinel.servicos._comum import agora_utc, transacao_ou_existente
from sentinel.servicos.auditoria_service import AuditoriaService, novo_id_correlacao

DURACAO_SESSAO_PENDENTE = timedelta(minutes=5)
DURACAO_SESSAO = timedelta(minutes=30)
_MAX_EMAIL, _MAX_SENHA = 254, 128

_log = logging.getLogger("sentinel.auth")


@dataclass(frozen=True)
class SessaoPendente:
    """Senha aceita, falta o segundo fator. Não dá acesso a nada."""
    token: str
    expira_em: datetime


@dataclass(frozen=True)
class Sessao:
    """Sessão completa (senha e MFA validados)."""
    token: str
    usuario_id: int
    perfil: Perfil
    expira_em: datetime


@dataclass(frozen=True)
class ResultadoCadastro:
    usuario: Usuario
    segredo_mfa: str          # mostrar uma única vez, para cadastrar no app autenticador
    uri_provisionamento: str  # otpauth://..., para gerar o QR code


@dataclass
class _Estado:
    usuario_id: int
    expira_em: datetime
    completa: bool


def _chave(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, conn: sqlite3.Connection, auditoria: AuditoriaService | None = None,
                 relogio: Callable[[], datetime] = agora_utc) -> None:
        self._conn = conn
        self._usuarios = UsuarioRepositorio(conn)
        self._contas = ContaRepositorio(conn)
        self._relogio = relogio
        self._auditoria = auditoria or AuditoriaService(conn, relogio)
        self._sessoes: dict[str, _Estado] = {}
        self._trava = threading.Lock()
        self._hash_falso = gerar_hash("Senha-falsa-12345")  # para gastar o mesmo tempo quando o e-mail não existe

    # ------------------------------------------------------------------ cadastro
    def cadastrar_usuario(self, solicitante: Usuario, nome: str, email: str, senha: str,
                          perfil: Perfil | str) -> ResultadoCadastro:
        """Cadastro feito por um administrador (GERIR_INVESTIDORES). Investidores ganham conta com saldo zero."""
        correlacao = novo_id_correlacao()
        try:
            exigir_permissao(solicitante, Permissao.GERIR_INVESTIDORES)
        except AutorizacaoError:
            self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO, correlacao,
                                      usuario_id=solicitante.id if isinstance(solicitante, Usuario) else None,
                                      detalhe={"operacao": "cadastrar_usuario"})
            raise
        return self._criar(nome, email, senha, perfil, ator_id=solicitante.id, correlacao=correlacao)

    def criar_usuario_inicial(self, nome: str, email: str, senha: str, perfil: Perfil | str) -> ResultadoCadastro:
        """Criação sem solicitante, só para preparar o sistema (primeiro administrador, dados de demonstração).

        Não deve ser exposta na interface.
        """
        return self._criar(nome, email, senha, perfil, ator_id=None, correlacao=novo_id_correlacao())

    def _criar(self, nome: str, email: str, senha: str, perfil: Perfil | str, ator_id: int | None,
               correlacao: str) -> ResultadoCadastro:
        validar_politica_senha(senha)  # a mensagem do domínio é segura para exibir
        perfil_valido = converter_enum(Perfil, perfil, "Perfil")
        with transacao_ou_existente(self._conn):
            usuario = self._usuarios.inserir(nome, email, gerar_hash(senha), perfil_valido, self._relogio())
            segredo = gerar_segredo()
            self._usuarios.salvar_segredo_mfa(usuario.id, segredo)
            if perfil_valido is Perfil.INVESTIDOR:
                self._contas.criar(usuario.id)
            self._auditoria.registrar(AcaoAuditoria.USUARIO_CRIADO, ResultadoAuditoria.SUCESSO, correlacao,
                                      usuario_id=ator_id, detalhe={"usuario_criado": usuario.id, "perfil": perfil_valido.value})
        return ResultadoCadastro(usuario, segredo, uri_provisionamento(segredo, usuario.email))

    # ------------------------------------------------------------------ login, etapa 1: senha
    def autenticar_senha(self, email: object, senha: object, correlacao_id: str | None = None) -> SessaoPendente:
        corr = validar_correlacao(correlacao_id) if correlacao_id is not None else novo_id_correlacao()
        agora = self._relogio()
        entrada_ok = (isinstance(email, str) and isinstance(senha, str)
                      and 0 < len(email.strip()) <= _MAX_EMAIL and 0 < len(senha) <= _MAX_SENHA)
        usuario = self._usuarios.obter_por_email(email) if entrada_ok else None
        # A verificação (cara de propósito) roda sempre, mesmo sem usuário, para não revelar se o e-mail existe.
        # Senha enorme nunca chega ao scrypt: entrada inválida usa um valor fixo.
        senha_ok = verificar_senha(senha if entrada_ok else "x", usuario.hash_senha if usuario else self._hash_falso)
        motivo: str | None = None
        with transacao_ou_existente(self._conn):
            if not entrada_ok:
                motivo = "entrada_invalida"
            elif usuario is None:
                motivo = "usuario_desconhecido"
            elif usuario.esta_bloqueado(agora):
                motivo = "conta_bloqueada"
            elif not senha_ok:
                motivo = "senha_incorreta"
                usuario.registrar_falha_login(agora)
                self._usuarios.salvar_estado_login(usuario)
                if usuario.esta_bloqueado(agora):
                    self._auditoria.registrar(AcaoAuditoria.BLOQUEIO_CONTA, ResultadoAuditoria.SUCESSO, corr,
                                              usuario_id=usuario.id, detalhe={"fase": "senha"})
            resultado = ResultadoAuditoria.NEGADO if motivo == "conta_bloqueada" else ResultadoAuditoria.FALHA
            if motivo is None:
                self._auditoria.registrar(AcaoAuditoria.LOGIN, ResultadoAuditoria.SUCESSO, corr,
                                          usuario_id=usuario.id, detalhe={"fase": "senha"})  # type: ignore[union-attr]
            else:  # o e-mail digitado não é gravado: pode ser dado pessoal de quem nem é usuário
                self._auditoria.registrar(AcaoAuditoria.LOGIN, resultado, corr,
                                          usuario_id=usuario.id if usuario else None, detalhe={"motivo": motivo})
        if motivo is not None:
            _log.warning("login recusado correlacao=%s motivo=%s", corr, motivo)
            raise AutenticacaoError(motivo)
        return self._abrir(usuario.id, DURACAO_SESSAO_PENDENTE, completa=False)  # type: ignore[union-attr,return-value]

    # ------------------------------------------------------------------ login, etapa 2: MFA
    def validar_mfa(self, token_pendente: object, codigo: object, correlacao_id: str | None = None) -> Sessao:
        """Valida o código TOTP. Cada sessão pendente vale para UMA tentativa: errou, precisa refazer a senha."""
        corr = validar_correlacao(correlacao_id) if correlacao_id is not None else novo_id_correlacao()
        agora = self._relogio()
        estado = self._retirar_pendente(token_pendente, agora)
        if estado is None:
            self._auditoria.registrar(AcaoAuditoria.MFA, ResultadoAuditoria.FALHA, corr, detalhe={"motivo": "sessao_invalida"})
            _log.warning("mfa recusado correlacao=%s motivo=sessao_invalida", corr)
            raise AutenticacaoError("sessão pendente inválida ou expirada")
        motivo: str | None = None
        with transacao_ou_existente(self._conn):
            usuario = self._usuarios.obter_por_id(estado.usuario_id)
            if usuario is None:
                motivo = "usuario_inexistente"
            elif usuario.esta_bloqueado(agora):
                motivo = "conta_bloqueada"
            else:
                segredo = self._usuarios.obter_segredo_mfa(usuario.id)
                passo = encontrar_passo_valido(segredo, codigo, instante=agora.timestamp()) if segredo else None
                if passo is None or not self._usuarios.registrar_passo_mfa(usuario.id, passo):  # False = código já usado
                    motivo = "codigo_incorreto"
                    usuario.registrar_falha_login(agora)
                    self._usuarios.salvar_estado_login(usuario)
                    if usuario.esta_bloqueado(agora):
                        self._auditoria.registrar(AcaoAuditoria.BLOQUEIO_CONTA, ResultadoAuditoria.SUCESSO, corr,
                                                  usuario_id=usuario.id, detalhe={"fase": "mfa"})
            if motivo is None:
                usuario.registrar_sucesso_login(agora)  # type: ignore[union-attr]
                self._usuarios.salvar_estado_login(usuario)  # type: ignore[arg-type]
                self._auditoria.registrar(AcaoAuditoria.MFA, ResultadoAuditoria.SUCESSO, corr, usuario_id=usuario.id)  # type: ignore[union-attr]
            else:
                self._auditoria.registrar(
                    AcaoAuditoria.MFA, ResultadoAuditoria.NEGADO if motivo == "conta_bloqueada" else ResultadoAuditoria.FALHA,
                    corr, usuario_id=usuario.id if usuario else None, detalhe={"motivo": motivo})
        if motivo is not None:
            _log.warning("mfa recusado correlacao=%s motivo=%s", corr, motivo)
            raise AutenticacaoError(motivo)
        token = self._abrir(usuario.id, DURACAO_SESSAO, completa=True)  # type: ignore[union-attr]
        return Sessao(token.token, usuario.id, usuario.perfil, token.expira_em)  # type: ignore[union-attr]

    # ------------------------------------------------------------------ sessão e autorização
    def obter_usuario(self, token_sessao: object) -> Usuario:
        """Usuário dono de uma sessão COMPLETA e válida. Sessão pendente, expirada ou desconhecida: AutenticacaoError."""
        estado = self._consultar(token_sessao, self._relogio(), completa=True)
        usuario = self._usuarios.obter_por_id(estado.usuario_id) if estado else None
        if usuario is None:
            raise AutenticacaoError("sessão inválida ou expirada")
        return usuario

    def autorizar(self, token_sessao: object, permissao: Permissao, correlacao_id: str | None = None) -> Usuario:
        """Autentica a sessão e confere a permissão. A negação é auditada (RN15)."""
        usuario = self.obter_usuario(token_sessao)
        if not usuario.tem_permissao(permissao):
            self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO, correlacao_id,
                                      usuario_id=usuario.id, detalhe={"permissao": permissao.value})
            raise AutorizacaoError("perfil %s sem permissão %s" % (usuario.perfil.value, permissao.value))
        return usuario

    def encerrar_sessao(self, token_sessao: object) -> None:
        """Logout. Sessão desconhecida é ignorada (idempotente)."""
        if not isinstance(token_sessao, str):
            return
        with self._trava:
            estado = self._sessoes.pop(_chave(token_sessao), None)
        if estado is not None and estado.completa:
            self._auditoria.registrar(AcaoAuditoria.LOGOUT, ResultadoAuditoria.SUCESSO, usuario_id=estado.usuario_id)

    # ------------------------------------------------------------------ sessões em memória
    def _abrir(self, usuario_id: int, duracao: timedelta, completa: bool) -> SessaoPendente:
        token = secrets.token_urlsafe(32)
        agora = self._relogio()
        with self._trava:
            self._sessoes = {k: v for k, v in self._sessoes.items() if v.expira_em > agora}  # descarta as vencidas
            self._sessoes[_chave(token)] = _Estado(usuario_id, agora + duracao, completa)
        return SessaoPendente(token, agora + duracao)

    def _consultar(self, token: object, agora: datetime, completa: bool) -> _Estado | None:
        if not isinstance(token, str) or not token or len(token) > 200:
            return None
        with self._trava:
            estado = self._sessoes.get(_chave(token))
        if estado is None or estado.expira_em <= agora or estado.completa is not completa:
            return None
        return estado

    def _retirar_pendente(self, token: object, agora: datetime) -> _Estado | None:
        """Remove e devolve a sessão pendente (uso único), se for válida."""
        if not isinstance(token, str) or not token or len(token) > 200:
            return None
        with self._trava:
            estado = self._sessoes.pop(_chave(token), None)
        if estado is None or estado.completa or estado.expira_em <= agora:
            return None
        return estado
