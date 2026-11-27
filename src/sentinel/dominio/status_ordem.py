"""Ciclo de vida da ordem (Anexo A do documento de requisitos).

Mapa único de transições permitidas. Qualquer outra transição é inválida.
"""
from __future__ import annotations

from enum import Enum
from types import MappingProxyType


class StatusOrdem(str, Enum):
    CRIADA = "CRIADA"
    VALIDADA = "VALIDADA"
    ENVIADA = "ENVIADA"
    PARCIALMENTE_EXECUTADA = "PARCIALMENTE_EXECUTADA"
    EXECUTADA = "EXECUTADA"
    REJEITADA = "REJEITADA"
    CANCELADA = "CANCELADA"

    @property
    def transicoes_permitidas(self) -> frozenset["StatusOrdem"]:
        return _TRANSICOES[self]

    @property
    def eh_final(self) -> bool:
        return not _TRANSICOES[self]

    def pode_ir_para(self, destino: "StatusOrdem") -> bool:
        return destino in _TRANSICOES[self]


# Decisão do grupo: uma ordem VALIDADA (ainda não transmitida) pode ser cancelada. Se a corretora está fora do ar a
# ordem fica VALIDADA com a reserva travada; sem essa saída o investidor não conseguiria liberar o próprio saldo.
# Anexo A e RN10 seguem esta tabela.
_TRANSICOES = MappingProxyType({
    StatusOrdem.CRIADA: frozenset({StatusOrdem.VALIDADA, StatusOrdem.REJEITADA}),
    StatusOrdem.VALIDADA: frozenset({StatusOrdem.ENVIADA, StatusOrdem.REJEITADA, StatusOrdem.CANCELADA}),
    StatusOrdem.ENVIADA: frozenset({
        StatusOrdem.PARCIALMENTE_EXECUTADA, StatusOrdem.EXECUTADA,
        StatusOrdem.REJEITADA, StatusOrdem.CANCELADA,
    }),
    StatusOrdem.PARCIALMENTE_EXECUTADA: frozenset({StatusOrdem.EXECUTADA, StatusOrdem.CANCELADA}),
    StatusOrdem.EXECUTADA: frozenset(),
    StatusOrdem.REJEITADA: frozenset(),
    StatusOrdem.CANCELADA: frozenset(),
})
