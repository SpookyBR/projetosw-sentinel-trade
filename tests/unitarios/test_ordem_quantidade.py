"""Teto de quantidade por ordem (TC-RN05, RNF04, RNF23)."""
import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.ordem import QUANTIDADE_MAXIMA_POR_ORDEM, OrdemCompra, OrdemVenda


def compra(quantidade):
    return OrdemCompra(investidor_id=1, ticker="PETR4", quantidade=quantidade, tipo="LIMITE",
                       chave_idempotencia="k-001", preco_centavos=3550)


def venda(quantidade):
    return OrdemVenda(investidor_id=1, ticker="VALE3", quantidade=quantidade, tipo="MERCADO",
                      chave_idempotencia="k-002")


def test_teto_de_referencia_e_dez_mil():
    assert QUANTIDADE_MAXIMA_POR_ORDEM == 10_000


@pytest.mark.parametrize("criar", [compra, venda])
def test_tc_rn05_quantidade_no_teto_e_aceita(criar):
    assert criar(QUANTIDADE_MAXIMA_POR_ORDEM).quantidade == QUANTIDADE_MAXIMA_POR_ORDEM


@pytest.mark.parametrize("criar", [compra, venda])
@pytest.mark.parametrize("quantidade", [QUANTIDADE_MAXIMA_POR_ORDEM + 1, 10**9, 2**63])
def test_tc_rn05_quantidade_acima_do_teto_e_recusada(criar, quantidade):
    with pytest.raises(ValidacaoError) as info:
        criar(quantidade)
    assert "10000" in info.value.mensagem_usuario
