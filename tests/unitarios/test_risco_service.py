"""Limites de risco e ajuste de limites (TC-RN03, TC-RF14, TC-RF18, TC-RN19)."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, LimiteRiscoError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import OrdemCompra, OrdemVenda
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor, Investidor
from sentinel.servicos.risco_service import RiscoService


def compra_limite(qtd=100, preco=3500):
    return OrdemCompra(1, "PETR4", qtd, "LIMITE", "k1", preco_centavos=preco)


def compra_mercado(qtd=100):
    return OrdemCompra(1, "PETR4", qtd, "MERCADO", "k2")


def venda_mercado(qtd=50):
    return OrdemVenda(1, "PETR4", qtd, "MERCADO", "k3")


def limite(por_op=1_000_000, diario=3_000_000):
    return LimiteRisco(1, por_op, diario)


# ---------- valor da operação ----------
def test_valor_da_ordem_a_limite_usa_o_preco_da_ordem():
    assert RiscoService().valor_da_operacao(compra_limite(100, 3500), 9999) == 350_000


def test_valor_da_ordem_a_mercado_usa_a_cotacao():
    assert RiscoService().valor_da_operacao(compra_mercado(100), 3600) == 360_000


def test_valor_da_venda_tambem_e_quantidade_vezes_preco():
    assert RiscoService().valor_da_operacao(venda_mercado(50), 3600) == 180_000


# ---------- limites (RN03) ----------
def test_tc_rn03_dentro_dos_limites_devolve_o_valor():
    assert RiscoService().verificar_limites(compra_limite(), limite(), 0, 3500) == 350_000


def test_tc_rn03_limite_por_operacao_excedido():
    with pytest.raises(LimiteRiscoError):
        RiscoService().verificar_limites(compra_limite(qtd=1000), limite(por_op=1_000_000), 0, 3500)


def test_tc_rn03_exatamente_no_limite_por_operacao_passa():
    assert RiscoService().verificar_limites(compra_limite(100, 10_000), limite(por_op=1_000_000), 0, 10_000) == 1_000_000


def test_tc_rn03_limite_diario_excedido_com_acumulado():
    with pytest.raises(LimiteRiscoError):
        RiscoService().verificar_limites(compra_limite(), limite(diario=1_000_000), 700_000, 3500)


def test_tc_rn03_exatamente_no_limite_diario_passa():
    assert RiscoService().verificar_limites(compra_limite(), limite(diario=1_000_000), 650_000, 3500) == 350_000


def test_acumulado_negativo_e_recusado():
    with pytest.raises(ValidacaoError):
        RiscoService().verificar_limites(compra_limite(), limite(), -1, 3500)


# ---------- ajuste de limites (RF14, RF18, RN19) ----------
@pytest.mark.parametrize("usuario", [
    Administrador(2, "Beto", "b@orion.com", "h"),
    AnalistaRisco(4, "Rita", "r@orion.com", "h"),
])
def test_tc_rf18_administrador_e_analista_definem_limites(usuario):
    novo = RiscoService().definir_limite(usuario, 1, 500_000, 2_000_000)
    assert (novo.investidor_id, novo.max_por_operacao_centavos, novo.max_diario_centavos) == (1, 500_000, 2_000_000)


@pytest.mark.parametrize("usuario", [
    Investidor(1, "Ana", "a@orion.com", "h"),
    Auditor(3, "Cris", "c@orion.com", "h"),
])
def test_tc_rn19_outros_perfis_nao_definem_limites(usuario):
    with pytest.raises(AutorizacaoError):
        RiscoService().definir_limite(usuario, 1, 500_000, 2_000_000)


def test_limite_diario_menor_que_o_por_operacao_e_recusado():
    with pytest.raises(ValidacaoError):
        RiscoService().definir_limite(AnalistaRisco(4, "Rita", "r@orion.com", "h"), 1, 500_000, 100_000)
