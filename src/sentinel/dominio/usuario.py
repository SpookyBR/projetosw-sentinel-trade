"""Usuários do sistema, perfis e permissões (RF03, RN12, RN15).

O domínio não verifica senha nem MFA: isso é do serviço de autenticação. Aqui ficam
os dados, as permissões de cada perfil e a regra de bloqueio por tentativas inválidas.
Os horários são passados por parâmetro (sem relógio escondido), sempre no mesmo padrão (UTC).
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from enum import Enum

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, texto_nao_vazio

MAX_TENTATIVAS = 5
DURACAO_BLOQUEIO = timedelta(minutes=15)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Perfil(str, Enum):
    INVESTIDOR = "INVESTIDOR"
    ADMINISTRADOR = "ADMINISTRADOR"
    ANALISTA_RISCO = "ANALISTA_RISCO"
    AUDITOR = "AUDITOR"


class Permissao(str, Enum):
    CONSULTAR_COTACOES = "CONSULTAR_COTACOES"
    CONSULTAR_CARTEIRA = "CONSULTAR_CARTEIRA"
    ENVIAR_ORDEM = "ENVIAR_ORDEM"
    CANCELAR_ORDEM = "CANCELAR_ORDEM"
    ACOMPANHAR_ORDEM = "ACOMPANHAR_ORDEM"
    CONSULTAR_HISTORICO = "CONSULTAR_HISTORICO"
    RECEBER_NOTIFICACOES = "RECEBER_NOTIFICACOES"
    GERIR_INVESTIDORES = "GERIR_INVESTIDORES"
    GERIR_ATIVOS = "GERIR_ATIVOS"
    GERIR_LIMITES_RISCO = "GERIR_LIMITES_RISCO"
    GERIR_PARAMETROS = "GERIR_PARAMETROS"  # parâmetros operacionais, como o modo de indisponibilidade segura (RF14)
    ACOMPANHAR_ORDENS_RISCO = "ACOMPANHAR_ORDENS_RISCO"
    CONSULTAR_AUDITORIA = "CONSULTAR_AUDITORIA"


def _validar_email(valor: object) -> str:
    texto = texto_nao_vazio(valor, "E-mail", 254).lower()
    if not _EMAIL.match(texto):
        raise ValidacaoError("E-mail inválido.")
    return texto


class Usuario(ABC):
    def __init__(
        self,
        id_usuario: int,
        nome: str,
        email: str,
        hash_senha: str,
        *,
        tentativas_falhas: int = 0,
        bloqueado_ate: datetime | None = None,
    ) -> None:
        self.__id = inteiro_positivo(id_usuario, "Identificador")
        self.__nome = texto_nao_vazio(nome, "Nome", 100)
        self.__email = _validar_email(email)
        self.__hash_senha = texto_nao_vazio(hash_senha, "Hash de senha", 512)
        if isinstance(tentativas_falhas, bool) or not isinstance(tentativas_falhas, int) or tentativas_falhas < 0:
            raise ValidacaoError("Tentativas inválidas.")
        self.__tentativas_falhas = tentativas_falhas
        self.__bloqueado_ate = bloqueado_ate

    # ---- leitura ----
    @property
    def id(self) -> int:
        return self.__id

    @property
    def nome(self) -> str:
        return self.__nome

    @property
    def email(self) -> str:
        return self.__email

    @property
    def hash_senha(self) -> str:
        """Somente para persistência e verificação pelo serviço; nunca exibir nem registrar."""
        return self.__hash_senha

    @property
    def tentativas_falhas(self) -> int:
        return self.__tentativas_falhas

    @property
    def bloqueado_ate(self) -> datetime | None:
        return self.__bloqueado_ate

    @property
    @abstractmethod
    def perfil(self) -> Perfil:
        """Perfil do usuário."""

    @property
    @abstractmethod
    def permissoes(self) -> frozenset[Permissao]:
        """Operações que o perfil pode executar."""

    def __repr__(self) -> str:  # o hash da senha nunca aparece aqui
        return "%s(id=%d, email=%s)" % (type(self).__name__, self.__id, self.__email)

    # ---- autorização (RN15) ----
    def tem_permissao(self, permissao: Permissao) -> bool:
        return permissao in self.permissoes

    def exigir_permissao(self, permissao: Permissao) -> None:
        if not self.tem_permissao(permissao):
            raise AutorizacaoError("perfil %s sem permissão %s" % (self.perfil.value, permissao.value))

    # ---- bloqueio por tentativas inválidas (RN12) ----
    def esta_bloqueado(self, agora: datetime) -> bool:
        return self.__bloqueado_ate is not None and agora < self.__bloqueado_ate

    def registrar_falha_login(self, agora: datetime) -> None:
        if self.esta_bloqueado(agora):
            return
        if self.__bloqueado_ate is not None:  # o bloqueio anterior já expirou
            self.__bloqueado_ate = None
            self.__tentativas_falhas = 0
        self.__tentativas_falhas += 1
        if self.__tentativas_falhas >= MAX_TENTATIVAS:
            self.__bloqueado_ate = agora + DURACAO_BLOQUEIO
            self.__tentativas_falhas = 0

    def registrar_sucesso_login(self, agora: datetime) -> None:
        if self.esta_bloqueado(agora):
            raise AutorizacaoError("login com conta bloqueada")
        self.__tentativas_falhas = 0
        self.__bloqueado_ate = None


class Investidor(Usuario):
    _PERMISSOES = frozenset({
        Permissao.CONSULTAR_COTACOES, Permissao.CONSULTAR_CARTEIRA, Permissao.ENVIAR_ORDEM,
        Permissao.CANCELAR_ORDEM, Permissao.ACOMPANHAR_ORDEM, Permissao.CONSULTAR_HISTORICO,
        Permissao.RECEBER_NOTIFICACOES,
    })

    @property
    def perfil(self) -> Perfil:
        return Perfil.INVESTIDOR

    @property
    def permissoes(self) -> frozenset[Permissao]:
        return self._PERMISSOES


class Administrador(Usuario):
    # O administrador gere cadastros, ativos, limites e parâmetros operacionais, mas não envia ordens em nome
    # do investidor (RN15, RN19).
    _PERMISSOES = frozenset({
        Permissao.GERIR_INVESTIDORES, Permissao.GERIR_ATIVOS, Permissao.GERIR_LIMITES_RISCO,
        Permissao.GERIR_PARAMETROS,
    })

    @property
    def perfil(self) -> Perfil:
        return Perfil.ADMINISTRADOR

    @property
    def permissoes(self) -> frozenset[Permissao]:
        return self._PERMISSOES


class AnalistaRisco(Usuario):
    # Ajusta limites de risco e acompanha ordens bloqueadas ou rejeitadas (RF18, RN19).
    # Não gere ativos nem usuários e não envia ordens (RN15).
    _PERMISSOES = frozenset({Permissao.GERIR_LIMITES_RISCO, Permissao.ACOMPANHAR_ORDENS_RISCO})

    @property
    def perfil(self) -> Perfil:
        return Perfil.ANALISTA_RISCO

    @property
    def permissoes(self) -> frozenset[Permissao]:
        return self._PERMISSOES


class Auditor(Usuario):
    # Somente leitura da trilha de auditoria (RN15).
    _PERMISSOES = frozenset({Permissao.CONSULTAR_AUDITORIA})

    @property
    def perfil(self) -> Perfil:
        return Perfil.AUDITOR

    @property
    def permissoes(self) -> frozenset[Permissao]:
        return self._PERMISSOES
