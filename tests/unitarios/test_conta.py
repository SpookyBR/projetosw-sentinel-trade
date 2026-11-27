"""Conta: saldo disponível, reservado e consistência (TC-RN01, TC-RN09)."""
import pytest

from sentinel.dominio.excecoes import SaldoInsuficienteError, ValidacaoError
from sentinel.dominio.conta import Conta


def conta(disp=100_000, res=0):
    return Conta(investidor_id=1, saldo_disponivel_centavos=disp, saldo_reservado_centavos=res)


def test_conta_nova_comeca_zerada():
    c = Conta(1)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos, c.saldo_total_centavos) == (0, 0, 0)


@pytest.mark.parametrize("kw", [dict(investidor_id=0), dict(investidor_id=1, saldo_disponivel_centavos=-1),
                                dict(investidor_id=1, saldo_reservado_centavos=-5), dict(investidor_id=1, saldo_disponivel_centavos=1.5),
                                dict(investidor_id=1, saldo_disponivel_centavos=True)])
def test_conta_invalida_e_recusada(kw):
    with pytest.raises(ValidacaoError):
        Conta(**kw)


def test_creditar_aumenta_o_disponivel():
    c = conta(0)
    c.creditar(5000)
    assert c.saldo_disponivel_centavos == 5000


@pytest.mark.parametrize("valor", [0, -1, 2.5, "10", None, True])
def test_valores_invalidos_sao_recusados(valor):
    for operacao in (conta().creditar, conta().reservar):
        with pytest.raises(ValidacaoError):
            operacao(valor)


def test_tc_rn01_reservar_move_do_disponivel_para_o_reservado():
    c = conta(100_000)
    c.reservar(30_000)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (70_000, 30_000)
    assert c.saldo_total_centavos == 100_000


def test_tc_rn01_reservar_alem_do_disponivel_e_recusado_sem_alterar_saldo():
    c = conta(100_000)
    with pytest.raises(SaldoInsuficienteError):
        c.reservar(100_001)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (100_000, 0)


def test_tc_rn01_reservar_exatamente_o_saldo_e_permitido():
    c = conta(100_000)
    c.reservar(100_000)
    assert c.saldo_disponivel_centavos == 0


def test_tc_rn09_liberar_devolve_ao_disponivel():
    c = conta(100_000)
    c.reservar(40_000)
    c.liberar(40_000)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (100_000, 0)


def test_tc_rn09_consumir_reserva_tira_o_dinheiro_da_conta():
    c = conta(100_000)
    c.reservar(40_000)
    c.consumir_reserva(40_000)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos, c.saldo_total_centavos) == (60_000, 0, 60_000)


def test_execucao_parcial_consome_so_uma_parte_e_libera_o_resto():
    c = conta(100_000)
    c.reservar(40_000)
    c.consumir_reserva(10_000)
    c.liberar(30_000)
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (90_000, 0)


@pytest.mark.parametrize("operacao", ["liberar", "consumir_reserva"])
def test_nao_da_para_liberar_nem_consumir_mais_que_o_reservado(operacao):
    c = conta(100_000)
    c.reservar(10_000)
    with pytest.raises(ValidacaoError):
        getattr(c, operacao)(10_001)
    assert c.saldo_reservado_centavos == 10_000


def test_tc_rnf14_saldo_total_nunca_diverge_em_sequencia_de_operacoes():
    c = conta(100_000)
    c.reservar(50_000)
    c.liberar(20_000)
    c.reservar(10_000)
    c.consumir_reserva(25_000)
    assert c.saldo_total_centavos == 100_000 - 25_000
    assert c.saldo_disponivel_centavos >= 0 and c.saldo_reservado_centavos >= 0


@pytest.mark.parametrize("atributo", ["saldo_disponivel_centavos", "saldo_reservado_centavos", "investidor_id"])
def test_saldo_nao_pode_ser_alterado_de_fora(atributo):
    with pytest.raises(AttributeError):
        setattr(conta(), atributo, 1)
