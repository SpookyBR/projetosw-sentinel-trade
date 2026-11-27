"""Cotação: valor imutável com horário e variação (TC-RF04, TC-RN07)."""
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import ValidacaoError

AGORA = datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc)


def test_tc_rf04_cotacao_tem_preco_horario_e_variacao():
    c = Cotacao("petr4", 3550, AGORA, variacao_bps=-125)
    assert (c.ticker, c.preco_centavos, c.horario, c.variacao_bps) == ("PETR4", 3550, AGORA, -125)


def test_variacao_padrao_e_zero():
    assert Cotacao("PETR4", 3550, AGORA).variacao_bps == 0


@pytest.mark.parametrize("campo,valor", [
    ("ticker", "XX"), ("ticker", None), ("preco_centavos", 0), ("preco_centavos", -1),
    ("preco_centavos", 1.5), ("preco_centavos", True), ("variacao_bps", 1.5), ("variacao_bps", True),
])
def test_campos_invalidos_sao_recusados(campo, valor):
    base = dict(ticker="PETR4", preco_centavos=3550, horario=AGORA, variacao_bps=0)
    base[campo] = valor
    with pytest.raises(ValidacaoError):
        Cotacao(**base)


@pytest.mark.parametrize("horario", [datetime(2026, 11, 18, 14, 0), "2026-11-18", None])
def test_horario_sem_fuso_ou_invalido_e_recusado(horario):
    with pytest.raises(ValidacaoError):
        Cotacao("PETR4", 3550, horario)


def test_cotacao_e_imutavel():
    c = Cotacao("PETR4", 3550, AGORA)
    with pytest.raises(FrozenInstanceError):
        c.preco_centavos = 1  # type: ignore[misc]
