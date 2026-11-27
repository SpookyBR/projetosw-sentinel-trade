"""Entidade Ordem: validação de entrada, encapsulamento e transições (TC-RF06, TC-RF11, TC-RN05, TC-RN08)."""
import pytest

from sentinel.dominio.excecoes import SentinelError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.ordem import LadoOrdem, Ordem, OrdemCompra, OrdemVenda, TipoOrdem
from sentinel.dominio.status_ordem import StatusOrdem as S


def compra(**kw):
    base = dict(investidor_id=1, ticker="PETR4", quantidade=100, tipo="LIMITE",
                chave_idempotencia="k-001", preco_centavos=3550)
    base.update(kw)
    return OrdemCompra(**base)


def venda(**kw):
    base = dict(investidor_id=1, ticker="VALE3", quantidade=50, tipo="MERCADO",
                chave_idempotencia="k-002")
    base.update(kw)
    return OrdemVenda(**base)


# ---------- criação ----------
def test_tc_rf06_ordem_nasce_criada_e_expoe_dados():
    o = compra()
    assert o.status is S.CRIADA
    assert o.lado is LadoOrdem.COMPRA
    assert (o.ticker, o.quantidade, o.preco_centavos) == ("PETR4", 100, 3550)
    assert o.historico == ()


def test_tc_rf06_ticker_e_normalizado():
    assert compra(ticker="  petr4 ").ticker == "PETR4"


def test_ordem_e_abstrata():
    with pytest.raises(TypeError):
        Ordem(1, "PETR4", 1, "MERCADO", "k")  # type: ignore[abstract]


# ---------- validação de entrada ----------
@pytest.mark.parametrize("quantidade", [0, -1, 1.5, "10", None, True])
def test_tc_rn05_quantidade_invalida_e_recusada(quantidade):
    with pytest.raises(ValidacaoError):
        compra(quantidade=quantidade)


@pytest.mark.parametrize("ticker", ["", "PETR", "petr4x", "PE TR4", "'; DROP TABLE ordens;--", None, 123])
def test_tc_rnf04_ticker_invalido_e_recusado(ticker):
    with pytest.raises(ValidacaoError):
        compra(ticker=ticker)


@pytest.mark.parametrize("investidor_id", [0, -5, "1", None, False])
def test_investidor_invalido_e_recusado(investidor_id):
    with pytest.raises(ValidacaoError):
        compra(investidor_id=investidor_id)


def test_tipo_desconhecido_e_recusado():
    with pytest.raises(ValidacaoError):
        compra(tipo="STOP")


@pytest.mark.parametrize("preco", [None, 0, -10, 35.5])
def test_ordem_limite_exige_preco_inteiro_positivo(preco):
    with pytest.raises(ValidacaoError):
        compra(preco_centavos=preco)


def test_ordem_mercado_nao_aceita_preco():
    with pytest.raises(ValidacaoError):
        venda(preco_centavos=3000)


@pytest.mark.parametrize("chave", ["", "   ", None, "x" * 65])
def test_tc_rn08_chave_de_idempotencia_invalida_e_recusada(chave):
    with pytest.raises(ValidacaoError):
        compra(chave_idempotencia=chave)


def test_erro_de_validacao_expoe_mensagem_segura_e_e_sentinel_error():
    with pytest.raises(SentinelError) as info:
        compra(quantidade=0)
    assert info.value.codigo == "VALIDACAO"
    assert "Quantidade" in info.value.mensagem_usuario


# ---------- encapsulamento ----------
@pytest.mark.parametrize("atributo", ["status", "quantidade", "ticker", "preco_centavos", "investidor_id"])
def test_atributos_nao_podem_ser_alterados_de_fora(atributo):
    o = compra()
    with pytest.raises(AttributeError):
        setattr(o, atributo, 1)


def test_historico_devolvido_nao_altera_o_interno():
    o = compra()
    o.transicionar(S.VALIDADA)
    assert isinstance(o.historico, tuple)
    assert o.historico == ((S.CRIADA, S.VALIDADA),)


# ---------- reserva (RN09) ----------
def test_tc_rn09_reserva_da_compra_limite_e_quantidade_vezes_preco():
    assert compra(quantidade=100, preco_centavos=3550).calcular_reserva() == 355000


def test_tc_rn09_compra_a_mercado_usa_preco_de_referencia():
    o = compra(tipo="MERCADO", preco_centavos=None, quantidade=10)
    assert o.calcular_reserva(preco_referencia_centavos=2000) == 20000


def test_compra_a_mercado_sem_referencia_e_recusada():
    with pytest.raises(ValidacaoError):
        compra(tipo="MERCADO", preco_centavos=None).calcular_reserva()


def test_tc_rn09_reserva_da_venda_e_a_quantidade():
    o = venda(quantidade=50)
    assert o.lado is LadoOrdem.VENDA
    assert o.calcular_reserva() == 50


# ---------- transições ----------
def test_tc_rf11_fluxo_completo_ate_executada():
    o = compra()
    for destino in (S.VALIDADA, S.ENVIADA, S.PARCIALMENTE_EXECUTADA, S.EXECUTADA):
        o.transicionar(destino)
    assert o.status is S.EXECUTADA
    assert len(o.historico) == 4


def test_tc_rf11_transicao_aceita_texto():
    o = compra()
    o.transicionar("VALIDADA")
    assert o.status is S.VALIDADA


@pytest.mark.parametrize("caminho,tentativa", [
    ([], S.EXECUTADA),                                   # CRIADA -> EXECUTADA
    ([S.REJEITADA], S.ENVIADA),                          # REJEITADA -> ENVIADA
    ([S.VALIDADA, S.ENVIADA, S.EXECUTADA], S.CANCELADA),  # EXECUTADA -> CANCELADA
    ([S.VALIDADA, S.ENVIADA, S.CANCELADA], S.EXECUTADA),  # CANCELADA -> EXECUTADA
])
def test_tc_rf11_transicao_invalida_lanca_erro_e_nao_muda_estado(caminho, tentativa):
    o = compra()
    for passo in caminho:
        o.transicionar(passo)
    antes, hist_antes = o.status, o.historico
    with pytest.raises(TransicaoInvalidaError):
        o.transicionar(tentativa)
    assert o.status is antes
    assert o.historico == hist_antes


def test_transicao_para_status_inexistente_e_recusada():
    with pytest.raises(ValidacaoError):
        compra().transicionar("QUALQUER")


def test_tc_rnf05_erro_de_transicao_tem_mensagem_segura_e_detalhe_tecnico():
    o = compra()
    with pytest.raises(TransicaoInvalidaError) as info:
        o.transicionar(S.EXECUTADA)
    assert "CRIADA" not in info.value.mensagem_usuario  # nada interno na mensagem ao usuário
    assert "CRIADA" in info.value.detalhe                # o detalhe técnico vai para o log


def test_tc_rn10_cancelar_ordem_enviada_funciona():
    o = venda()
    o.transicionar(S.VALIDADA)
    o.transicionar(S.ENVIADA)
    o.transicionar(S.CANCELADA)
    assert o.status is S.CANCELADA and o.status.eh_final
