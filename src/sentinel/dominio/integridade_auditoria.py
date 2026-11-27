"""Verificação da cadeia de hashes da auditoria (RNF16). Função pura sobre uma sequência de registros."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sentinel.dominio.auditoria import RegistroAuditoria, calcular_hash


@dataclass(frozen=True)
class ResultadoVerificacao:
    integra: bool
    total_verificados: int
    primeiro_registro_invalido: int | None = None
    motivo: str | None = None


def verificar_cadeia(registros: Iterable[RegistroAuditoria]) -> ResultadoVerificacao:
    """Percorre os registros em ordem de id e confere o encadeamento e o hash de cada um.

    Detecta registro alterado, removido do meio da cadeia ou reordenado. Não detecta a remoção dos
    últimos registros (nada depois deles aponta para eles); para isso seria preciso guardar o último
    hash fora do banco.
    """
    anterior: str | None = None
    total = 0
    for registro in registros:
        if registro.hash_anterior != anterior:
            return ResultadoVerificacao(False, total, registro.id, "encadeamento quebrado")
        esperado = calcular_hash(registro.hash_anterior, registro.ocorrido_em, registro.usuario_id, registro.acao,
                                 registro.resultado, registro.correlacao_id, registro.detalhe)
        if registro.hash_registro != esperado:
            return ResultadoVerificacao(False, total, registro.id, "conteúdo alterado")
        anterior = registro.hash_registro
        total += 1
    return ResultadoVerificacao(True, total)
