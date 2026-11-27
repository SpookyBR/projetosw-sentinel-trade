"""Registro de auditoria com hash encadeado (RF10, RN11, RNF03, RNF16).

Cada registro guarda o hash do anterior. Alterar qualquer registro quebra a cadeia dali em diante,
e a verificação (`integridade_auditoria`) acusa onde. Este módulo é puro: não conhece banco.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from sentinel.dominio.excecoes import ValidacaoError

TAMANHO_MAX_DETALHE = 1000
_CORRELACAO = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Chaves cujo valor nunca deve ir para a auditoria (a busca é por trecho, sem diferenciar maiúsculas).
_CHAVES_SENSIVEIS = ("senha", "segredo", "codigo", "token", "hash", "chave_mfa")
_MASCARA = "***"


class AcaoAuditoria(str, Enum):
    LOGIN = "LOGIN"
    MFA = "MFA"
    LOGOUT = "LOGOUT"
    BLOQUEIO_CONTA = "BLOQUEIO_CONTA"
    ACESSO_NEGADO = "ACESSO_NEGADO"
    USUARIO_CRIADO = "USUARIO_CRIADO"
    ORDEM_CRIADA = "ORDEM_CRIADA"
    ORDEM_VALIDADA = "ORDEM_VALIDADA"
    ORDEM_REJEITADA = "ORDEM_REJEITADA"
    ORDEM_ENVIADA = "ORDEM_ENVIADA"
    ORDEM_EXECUTADA = "ORDEM_EXECUTADA"
    ORDEM_CANCELADA = "ORDEM_CANCELADA"
    CANCELAMENTO_SOLICITADO = "CANCELAMENTO_SOLICITADO"
    FALHA_INTEGRACAO = "FALHA_INTEGRACAO"
    FILA_RECUPERADA = "FILA_RECUPERADA"
    ATIVO_ALTERADO = "ATIVO_ALTERADO"
    LIMITE_ALTERADO = "LIMITE_ALTERADO"
    MODO_SEGURO = "MODO_SEGURO"
    NOTIFICACAO_GERADA = "NOTIFICACAO_GERADA"
    CONSULTA_AUDITORIA = "CONSULTA_AUDITORIA"


class ResultadoAuditoria(str, Enum):
    SUCESSO = "SUCESSO"
    FALHA = "FALHA"
    NEGADO = "NEGADO"


@dataclass(frozen=True)
class RegistroAuditoria:
    """Uma linha da trilha de auditoria. Imutável, como a tabela."""

    id: int
    ocorrido_em: str
    usuario_id: int | None
    acao: str
    resultado: str
    correlacao_id: str
    detalhe: str | None
    hash_anterior: str | None
    hash_registro: str


def validar_correlacao(valor: object) -> str:
    """ID de correlação: só letras, números, '_' e '-' (impede quebra de linha e outros truques em logs)."""
    if not isinstance(valor, str) or not _CORRELACAO.match(valor):
        raise ValidacaoError("Identificador de correlação inválido.")
    return valor


def _mascarar(valor: object) -> object:
    if isinstance(valor, Mapping):
        return {str(k): _MASCARA if any(s in str(k).lower() for s in _CHAVES_SENSIVEIS) else _mascarar(v)
                for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_mascarar(v) for v in valor]
    return valor


def sanitizar_detalhe(detalhe: object) -> str | None:
    """Texto seguro para gravar: mascara chaves sensíveis, escapa caracteres de controle e limita o tamanho.

    Dicionários viram JSON (que escapa quebras de linha e aspas). Texto puro tem os caracteres de controle
    trocados por espaço, o que impede forjar linhas de log.
    """
    if detalhe is None:
        return None
    if isinstance(detalhe, Mapping):
        texto = json.dumps(_mascarar(detalhe), sort_keys=True, ensure_ascii=True, default=str)
    elif isinstance(detalhe, str):
        texto = "".join(c if c.isprintable() else " " for c in detalhe)
    else:
        raise ValidacaoError("Detalhe de auditoria inválido.")
    if len(texto) > TAMANHO_MAX_DETALHE:
        texto = texto[:TAMANHO_MAX_DETALHE - 3] + "..."
    return texto


def calcular_hash(hash_anterior: str | None, ocorrido_em: str, usuario_id: int | None, acao: str,
                  resultado: str, correlacao_id: str, detalhe: str | None) -> str:
    """SHA-256 do registro. Os campos entram como lista JSON, então não há ambiguidade entre eles."""
    corpo = json.dumps([hash_anterior, ocorrido_em, usuario_id, acao, resultado, correlacao_id, detalhe],
                       ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(corpo.encode("ascii")).hexdigest()
