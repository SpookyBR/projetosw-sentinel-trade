"""Posição em carteira (TC-RN02, TC-RN09) e Ativo (TC-RN05)."""
import pytest

from sentinel.dominio.ativo import Ativo, TipoAtivo
from sentinel.dominio.excecoes import PosicaoInsuficienteError, ValidacaoError
from sentinel.dominio.posicao import Posicao


def posicao(disp=100, res=0, pm=3000):
    return Posicao(1, "PETR4", disp, res, pm)


# ---------- Posicao ----------
def test_posicao_nova_comeca_vazia():
    p = Posicao(1, "petr4")
    assert (p.ticker, p.quantidade_total, p.preco_medio_centavos) == ("PETR4", 0, 0)


@pytest.mark.parametrize("kw", [dict(investidor_id=0, ticker="PETR4"), dict(investidor_id=1, ticker="X"),
                                dict(investidor_id=1, ticker="PETR4", quantidade_disponivel=-1),
                                dict(investidor_id=1, ticker="PETR4", preco_medio_centavos=-1)])
def test_posicao_invalida_e_recusada(kw):
    with pytest.raises(ValidacaoError):
        Posicao(**kw)


def test_preco_medio_ponderado_da_segunda_compra():
    p = Posicao(1, "PETR4")
    p.adicionar(100, 3000)
    p.adicionar(100, 3200)
    assert p.quantidade_disponivel == 200 and p.preco_medio_centavos == 3100


@pytest.mark.parametrize("preco_segunda,esperado", [(101, 100), (103, 101)])  # 100,25 arredonda para 100; 100,75 para 101
def test_preco_medio_arredonda_ao_centavo_mais_proximo(preco_segunda, esperado):
    p = Posicao(1, "PETR4")
    p.adicionar(3, 100)
    p.adicionar(1, preco_segunda)
    assert p.preco_medio_centavos == esperado


def test_preco_medio_considera_tambem_as_unidades_reservadas():
    p = posicao(disp=50, res=50, pm=3000)
    p.adicionar(100, 3200)
    assert p.preco_medio_centavos == 3100


def test_tc_rn02_reservar_move_para_reservada():
    p = posicao(100)
    p.reservar(40)
    assert (p.quantidade_disponivel, p.quantidade_reservada, p.quantidade_total) == (60, 40, 100)


def test_tc_rn02_venda_acima_da_posicao_e_recusada_sem_alterar_nada():
    p = posicao(100)
    with pytest.raises(PosicaoInsuficienteError):
        p.reservar(101)
    assert (p.quantidade_disponivel, p.quantidade_reservada) == (100, 0)


def test_tc_rn02_nao_ha_venda_a_descoberto():
    with pytest.raises(PosicaoInsuficienteError):
        Posicao(1, "PETR4").reservar(1)


def test_tc_rn02_unidades_ja_reservadas_nao_podem_ser_vendidas_de_novo():
    p = posicao(100)
    p.reservar(80)
    with pytest.raises(PosicaoInsuficienteError):
        p.reservar(30)


def test_tc_rn09_liberar_devolve_as_unidades():
    p = posicao(100)
    p.reservar(40)
    p.liberar(40)
    assert (p.quantidade_disponivel, p.quantidade_reservada) == (100, 0)


def test_tc_rn09_consumir_reserva_tira_as_unidades_e_mantem_o_preco_medio():
    p = posicao(100, pm=3000)
    p.reservar(40)
    p.consumir_reserva(40)
    assert (p.quantidade_total, p.preco_medio_centavos) == (60, 3000)


def test_vender_tudo_zera_o_preco_medio():
    p = posicao(100, pm=3000)
    p.reservar(100)
    p.consumir_reserva(100)
    assert (p.quantidade_total, p.preco_medio_centavos) == (0, 0)


@pytest.mark.parametrize("operacao", ["liberar", "consumir_reserva"])
def test_nao_da_para_liberar_nem_consumir_mais_que_o_reservado(operacao):
    p = posicao(100)
    p.reservar(10)
    with pytest.raises(ValidacaoError):
        getattr(p, operacao)(11)


@pytest.mark.parametrize("valor", [0, -1, 1.5, "3", None, True])
def test_quantidades_invalidas_sao_recusadas(valor):
    with pytest.raises(ValidacaoError):
        posicao().reservar(valor)
    with pytest.raises(ValidacaoError):
        posicao().adicionar(valor, 3000)


@pytest.mark.parametrize("atributo", ["quantidade_disponivel", "quantidade_reservada", "preco_medio_centavos", "ticker"])
def test_posicao_nao_pode_ser_alterada_de_fora(atributo):
    with pytest.raises(AttributeError):
        setattr(posicao(), atributo, 1)


# ---------- Ativo ----------
def test_ativo_normaliza_ticker_e_aceita_texto_no_tipo():
    a = Ativo(" bova11 ", "ETF")
    assert (a.ticker, a.tipo, a.habilitado) == ("BOVA11", TipoAtivo.ETF, True)


@pytest.mark.parametrize("ticker,tipo", [("XX", "ACAO"), ("PETR4", "DERIVATIVO"), ("", "FII"), (None, "ACAO")])
def test_ativo_invalido_e_recusado(ticker, tipo):
    with pytest.raises(ValidacaoError):
        Ativo(ticker, tipo)


def test_tc_rn05_ativo_pode_ser_desabilitado_e_reabilitado():
    a = Ativo("PETR4", TipoAtivo.ACAO)
    a.desabilitar()
    assert not a.habilitado
    a.habilitar()
    assert a.habilitado
