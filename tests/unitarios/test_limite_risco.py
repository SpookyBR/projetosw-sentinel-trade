"""Limite de risco (TC-RN03)."""
import pytest

from sentinel.dominio.excecoes import LimiteRiscoError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco

L = dict(investidor_id=1, max_por_operacao_centavos=100_000, max_diario_centavos=250_000)


def test_operacao_dentro_dos_limites_passa():
    LimiteRisco(**L).verificar(50_000, acumulado_dia_centavos=100_000)


def test_tc_rn03_exatamente_no_limite_por_operacao_passa():
    LimiteRisco(**L).verificar(100_000)


def test_tc_rn03_acima_do_limite_por_operacao_e_recusada():
    with pytest.raises(LimiteRiscoError):
        LimiteRisco(**L).verificar(100_001)


def test_tc_rn03_exatamente_no_limite_diario_passa():
    LimiteRisco(**L).verificar(50_000, acumulado_dia_centavos=200_000)


def test_tc_rn03_acima_do_limite_diario_e_recusada():
    with pytest.raises(LimiteRiscoError):
        LimiteRisco(**L).verificar(50_001, acumulado_dia_centavos=200_000)


def test_limite_diario_vale_mesmo_com_valor_pequeno():
    with pytest.raises(LimiteRiscoError):
        LimiteRisco(**L).verificar(1, acumulado_dia_centavos=250_000)


@pytest.mark.parametrize("kw", [dict(max_por_operacao_centavos=0), dict(max_diario_centavos=-1),
                                dict(max_por_operacao_centavos=300_000), dict(investidor_id=0)])
def test_limites_invalidos_sao_recusados(kw):
    with pytest.raises(ValidacaoError):
        LimiteRisco(**{**L, **kw})


@pytest.mark.parametrize("valor,acumulado", [(0, 0), (-5, 0), (10, -1), (1.5, 0), ("10", 0), (True, 0)])
def test_verificar_recusa_valores_invalidos(valor, acumulado):
    with pytest.raises(ValidacaoError):
        LimiteRisco(**L).verificar(valor, acumulado)


def test_erro_de_limite_nao_vaza_valores_na_mensagem_ao_usuario():
    with pytest.raises(LimiteRiscoError) as info:
        LimiteRisco(**L).verificar(100_001)
    assert "100001" not in info.value.mensagem_usuario
    assert "100001" in info.value.detalhe
