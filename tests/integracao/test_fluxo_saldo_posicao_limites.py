"""Fluxos completos (criar, transmitir, executar, cancelar) conferindo saldo, posição e limites de risco.

Usa os serviços reais com portas em memória; em cada passo confere o invariante central da RN09:
o que está reservado na conta e na posição é exatamente o que as ordens ativas ainda precisam.
(TC-RN03, TC-RN04, TC-RN05, TC-RN06, TC-RN09, TC-RN11)"""
import pytest

from sentinel.dominio.ativo import Ativo  # noqa: F401  (garante o import do pacote)
from sentinel.dominio.rejeicao import MotivoRejeicao
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.conta import Conta
from sentinel.dominio.limite_risco import LimiteRisco

from tests.unitarios.test_execucao_service import Mundo
from tests.unitarios.test_ordem_service import ANA, BETO

ATIVAS = (S.VALIDADA, S.ENVIADA, S.PARCIALMENTE_EXECUTADA)


def conferir_invariantes(m, uid=1):
    ordens = [o for o in m.b.ordens.values() if o.investidor_id == uid and o.status in ATIVAS]
    reserva_dinheiro = sum(o.quantidade_restante * o.preco_reserva_centavos for o in ordens if o.lado == "COMPRA")
    reserva_acoes = sum(o.quantidade_restante for o in ordens if o.lado == "VENDA")
    conta = m.b.contas[uid]
    pos = m.b.posicoes[(uid, "PETR4")]
    assert conta.saldo_reservado_centavos == reserva_dinheiro
    assert pos.quantidade_reservada == reserva_acoes
    assert conta.saldo_disponivel_centavos >= 0 and pos.quantidade_disponivel >= 0


def saldo(m, valor, uid=1):
    m.b.contas[uid] = Conta(uid, saldo_disponivel_centavos=valor)


@pytest.fixture
def m():
    return Mundo()


def test_tc_rn09_ciclo_completo_de_compra_mantem_o_invariante_em_cada_passo(m):
    oid = m.compra_validada(quantidade=100, preco_centavos=3500)
    conferir_invariantes(m)
    m.exec.transmitir(oid); conferir_invariantes(m)
    m.executar(oid, 30, 3400); conferir_invariantes(m)
    m.executar(oid, 30, 3500); conferir_invariantes(m)
    m.exec.cancelar(ANA, oid); conferir_invariantes(m)
    # pagou 30 a 3400 e 30 a 3500; o resto foi liberado
    assert m.conta() == (1_000_000 - 102_000 - 105_000, 0)
    assert m.posicao()[0] == 160


def test_tc_rn09_ciclo_completo_de_venda_mantem_o_invariante(m):
    oid = m.venda_enviada(quantidade=60)
    conferir_invariantes(m)
    m.executar(oid, 25, 3600); conferir_invariantes(m)
    m.exec.cancelar(ANA, oid); conferir_invariantes(m)
    assert m.posicao()[:2] == (75, 0) and m.conta()[0] == 1_000_000 + 90_000


def test_tc_rn04_duas_compras_nao_reservam_mais_saldo_do_que_existe(m):
    saldo(m, 500_000)
    a = m.comprar(chave_idempotencia="a", quantidade=100, preco_centavos=3500)  # 350.000
    b = m.comprar(chave_idempotencia="b", quantidade=100, preco_centavos=3500)  # faltam 200.000
    assert a.status is S.VALIDADA
    assert (b.status, b.motivo) == (S.REJEITADA, MotivoRejeicao.SALDO_INSUFICIENTE)
    assert m.conta() == (150_000, 350_000)
    conferir_invariantes(m)


def test_tc_rn04_rejeicao_libera_o_saldo_para_a_ordem_seguinte(m):
    saldo(m, 400_000)
    a = m.compra_enviada(quantidade=100, preco_centavos=3500)
    assert m.comprar(chave_idempotencia="x", quantidade=100, preco_centavos=3500).status is S.REJEITADA
    m.exec.processar_rejeicao(a)
    assert m.comprar(chave_idempotencia="y", quantidade=100, preco_centavos=3500).status is S.VALIDADA
    conferir_invariantes(m)


def test_tc_rn05_duas_vendas_nao_reservam_mais_acoes_do_que_existem(m):
    a = m.vender(chave_idempotencia="a", quantidade=70, tipo="MERCADO")
    b = m.vender(chave_idempotencia="b", quantidade=40, tipo="MERCADO")
    assert a.status is S.VALIDADA
    assert (b.status, b.motivo) == (S.REJEITADA, MotivoRejeicao.POSICAO_INSUFICIENTE)
    assert m.posicao()[:2] == (30, 70)
    conferir_invariantes(m)


def test_tc_rn05_apos_executar_a_venda_as_acoes_saem_da_posicao(m):
    oid = m.venda_enviada(quantidade=100)
    m.executar(oid, 100, 3500)
    assert m.posicao()[:2] == (0, 0)
    assert m.vender(chave_idempotencia="z", quantidade=1).motivo is MotivoRejeicao.POSICAO_INSUFICIENTE


def test_tc_rn05_compra_executada_aumenta_a_posicao_e_permite_vender_mais(m):
    oid = m.compra_enviada(quantidade=100, preco_centavos=3500)
    m.executar(oid, 100, 3500)
    assert m.vender(chave_idempotencia="v", quantidade=200).status is S.VALIDADA
    conferir_invariantes(m)


def test_tc_rn06_limite_por_operacao_rejeita_e_nao_reserva_nada(m):
    m.b.limites[1] = LimiteRisco(1, 100_000, 3_000_000)
    r = m.comprar(quantidade=100, preco_centavos=3500)  # 350.000 > 100.000
    assert (r.status, r.motivo) == (S.REJEITADA, MotivoRejeicao.LIMITE_EXCEDIDO)
    assert m.conta() == (1_000_000, 0)
    assert m.resultados("ORDEM_REJEITADA") and m.b.notificacoes[-1][1] == "ORDEM_REJEITADA"


def test_tc_rn06_limite_diario_soma_as_ordens_ativas_do_dia(m):
    m.b.limites[1] = LimiteRisco(1, 400_000, 700_000)
    assert m.comprar(chave_idempotencia="a", quantidade=100, preco_centavos=3500).status is S.VALIDADA   # 350.000
    assert m.comprar(chave_idempotencia="b", quantidade=100, preco_centavos=3500).status is S.VALIDADA   # 700.000
    r = m.comprar(chave_idempotencia="c", quantidade=1, preco_centavos=3500)
    assert (r.status, r.motivo) == (S.REJEITADA, MotivoRejeicao.LIMITE_EXCEDIDO)


def test_tc_rn06_ordem_cancelada_devolve_o_espaco_do_limite_diario(m):
    m.b.limites[1] = LimiteRisco(1, 400_000, 400_000)
    a = m.compra_enviada(quantidade=100, preco_centavos=3500)
    assert m.comprar(chave_idempotencia="n", quantidade=100, preco_centavos=3500).status is S.REJEITADA
    m.exec.cancelar(ANA, a)
    assert m.comprar(chave_idempotencia="o", quantidade=100, preco_centavos=3500).status is S.VALIDADA


def test_tc_rn06_ordem_rejeitada_nao_consome_o_limite_diario(m):
    m.b.limites[1] = LimiteRisco(1, 400_000, 400_000)
    saldo(m, 100)
    assert m.comprar(chave_idempotencia="r", quantidade=100, preco_centavos=3500).status is S.REJEITADA
    saldo(m, 1_000_000)
    assert m.comprar(chave_idempotencia="s", quantidade=100, preco_centavos=3500).status is S.VALIDADA


def test_tc_rn06_investidor_sem_limite_cadastrado_nao_opera(m):
    del m.b.limites[1]
    r = m.comprar()
    assert r.status is S.REJEITADA and m.conta() == (1_000_000, 0)


def test_tc_rn11_investidores_sao_independentes_em_saldo_posicao_e_limite(m):
    saldo(m, 100)
    assert m.comprar(usuario=ANA, chave_idempotencia="a").status is S.REJEITADA
    assert m.comprar(usuario=BETO, chave_idempotencia="a").status is S.VALIDADA   # mesma chave, outro investidor
    conferir_invariantes(m, 1); conferir_invariantes(m, 2)
    assert m.conta(2) == (650_000, 350_000) and m.conta(1) == (100, 0)


def test_tc_rn09_simulacao_longa_nunca_quebra_o_invariante(m):
    ids = []
    for i in range(6):
        ids.append(m.compra_enviada(chave_idempotencia="c%d" % i, quantidade=10 + i, preco_centavos=3500))
        ids.append(m.venda_enviada(chave_idempotencia="v%d" % i, quantidade=5 + i)) if i < 4 else None
        conferir_invariantes(m)
    ids = [i for i in ids if i]
    for n, oid in enumerate(ids):
        o = m.b.ordens[oid]
        if n % 3 == 0:
            m.executar(oid, o.quantidade, 3500 if o.lado == "COMPRA" else 3500)
        elif n % 3 == 1:
            m.executar(oid, max(1, o.quantidade // 2), 3400 if o.lado == "COMPRA" else 3600)
            m.exec.cancelar(ANA, oid)
        else:
            m.exec.processar_rejeicao(oid)
        conferir_invariantes(m)
    assert not [o for o in m.b.ordens.values() if o.status in ATIVAS]
    assert m.conta()[1] == 0 and m.posicao()[1] == 0
