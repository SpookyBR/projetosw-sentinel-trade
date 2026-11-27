"""Transições de estado da ordem (TC-RF11, TC-RN10).

A lista VALIDAS é escrita à mão a partir do Anexo A dos requisitos, e não derivada do
código. Assim o teste confere o código contra a especificação, e não contra si mesmo.
"""
import itertools

import pytest

from sentinel.dominio.status_ordem import StatusOrdem as S

VALIDAS = [
    (S.CRIADA, S.VALIDADA),
    (S.CRIADA, S.REJEITADA),
    (S.VALIDADA, S.ENVIADA),
    (S.VALIDADA, S.REJEITADA),
    (S.VALIDADA, S.CANCELADA),
    (S.ENVIADA, S.PARCIALMENTE_EXECUTADA),
    (S.ENVIADA, S.EXECUTADA),
    (S.ENVIADA, S.REJEITADA),
    (S.ENVIADA, S.CANCELADA),
    (S.PARCIALMENTE_EXECUTADA, S.EXECUTADA),
    (S.PARCIALMENTE_EXECUTADA, S.CANCELADA),
]
INVALIDAS = [par for par in itertools.product(S, S) if par not in VALIDAS]
FINAIS = [S.EXECUTADA, S.REJEITADA, S.CANCELADA]


@pytest.mark.parametrize("origem,destino", VALIDAS)
def test_tc_rf11_transicao_valida_e_permitida(origem, destino):
    assert origem.pode_ir_para(destino)


@pytest.mark.parametrize("origem,destino", INVALIDAS)
def test_tc_rf11_transicao_invalida_e_recusada(origem, destino):
    assert not origem.pode_ir_para(destino)


@pytest.mark.parametrize("status", FINAIS)
def test_tc_rf11_estados_finais_nao_tem_saida(status):
    assert status.eh_final
    assert status.transicoes_permitidas == frozenset()


@pytest.mark.parametrize("status", [S.CRIADA, S.VALIDADA, S.ENVIADA, S.PARCIALMENTE_EXECUTADA])
def test_tc_rf11_estados_intermediarios_nao_sao_finais(status):
    assert not status.eh_final


def test_tc_rn10_executada_nao_pode_ser_cancelada():
    assert not S.EXECUTADA.pode_ir_para(S.CANCELADA)


def test_tc_rn10_cancelamento_so_a_partir_de_validada_enviada_ou_parcial():
    origens = [s for s in S if s.pode_ir_para(S.CANCELADA)]
    assert set(origens) == {S.VALIDADA, S.ENVIADA, S.PARCIALMENTE_EXECUTADA}
