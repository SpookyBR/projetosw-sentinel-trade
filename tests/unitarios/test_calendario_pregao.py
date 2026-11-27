"""Horário de negociação (TC-RN04): dias úteis, 10h às 17h, horário de Brasília."""
from datetime import date, datetime, time, timezone

import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA, CalendarioPregao


def brt(dia, hora, minuto=0, segundo=0):
    return datetime(2026, 11, dia, hora, minuto, segundo, tzinfo=FUSO_BRASILIA)


# 18/11/2026 é quarta-feira; 21 é sábado; 22 é domingo.
def test_tc_rn04_aberto_no_meio_do_pregao():
    assert CalendarioPregao().esta_aberto(brt(18, 12))


def test_tc_rn04_abre_as_10_inclusive():
    cal = CalendarioPregao()
    assert not cal.esta_aberto(brt(18, 9, 59, 59))
    assert cal.esta_aberto(brt(18, 10, 0, 0))


def test_tc_rn04_fecha_as_17_exclusive():
    cal = CalendarioPregao()
    assert cal.esta_aberto(brt(18, 16, 59, 59))
    assert not cal.esta_aberto(brt(18, 17, 0, 0))


@pytest.mark.parametrize("dia", [21, 22])
def test_tc_rn04_fim_de_semana_fechado(dia):
    assert not CalendarioPregao().esta_aberto(brt(dia, 12))


def test_feriado_informado_fecha_o_mercado():
    cal = CalendarioPregao(feriados=[date(2026, 11, 20)])
    assert not cal.esta_aberto(brt(20, 12))
    assert cal.esta_aberto(brt(19, 12))


def test_horario_em_outro_fuso_e_convertido_para_brasilia():
    assert CalendarioPregao().esta_aberto(datetime(2026, 11, 18, 13, 0, tzinfo=timezone.utc))      # 10:00 BRT
    assert not CalendarioPregao().esta_aberto(datetime(2026, 11, 18, 12, 59, tzinfo=timezone.utc))  # 09:59 BRT


def test_virada_de_dia_em_utc_conta_pelo_dia_de_brasilia():
    # 22:00 UTC de sexta = 19:00 BRT de sexta (fechado); 02:00 UTC de sábado = 23:00 BRT de sexta (fechado)
    assert not CalendarioPregao().esta_aberto(datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc))


@pytest.mark.parametrize("agora", [datetime(2026, 11, 18, 12, 0), "2026-11-18", None, 5])
def test_horario_sem_fuso_ou_invalido_e_recusado(agora):
    with pytest.raises(ValidacaoError):
        CalendarioPregao().esta_aberto(agora)


def test_horario_de_pregao_personalizado():
    cal = CalendarioPregao(abertura=time(9, 0), fechamento=time(18, 0))
    assert cal.esta_aberto(brt(18, 9, 30))
    assert not cal.esta_aberto(brt(18, 18, 0))


@pytest.mark.parametrize("kw", [
    dict(abertura=time(17, 0), fechamento=time(10, 0)),
    dict(abertura=time(10, 0), fechamento=time(10, 0)),
    dict(feriados=["2026-11-20"]),
    dict(feriados=[datetime(2026, 11, 20, 0, 0)]),
])
def test_configuracao_invalida_e_recusada(kw):
    with pytest.raises(ValidacaoError):
        CalendarioPregao(**kw)
