"""Fluxos completos de duplicidade (RN08, RN17), estados finais (RN16) e cancelamento (RN10, RN15).

Cada teste termina conferindo que a carteira (saldo e posição) ficou como deveria: repetir um pedido ou uma
resposta nunca pode reservar, liberar ou consumir duas vezes.
(TC-RF08, TC-RF10, TC-RN08, TC-RN10, TC-RN13, TC-RN15, TC-RN16, TC-RN17)"""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, TransicaoInvalidaError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.servicos.ordem_service import ConflitoIdempotenciaError

from tests.integracao.test_fluxo_saldo_posicao_limites import conferir_invariantes
from tests.unitarios.test_execucao_service import Mundo, _cancelada, _executada
from tests.unitarios.test_ordem_service import ANA, BETO


@pytest.fixture
def m():
    return Mundo()


def _rejeitada_pela_corretora(m):
    oid = m.compra_enviada()
    m.exec.processar_rejeicao(oid)
    return oid


# ====================================================================== RN08: ordem duplicada
def test_tc_rn08_reenvio_com_a_mesma_chave_devolve_a_ordem_original_sem_nova_reserva(m):
    a = m.comprar(chave_idempotencia="k")
    b = m.comprar(chave_idempotencia="k")
    assert (b.ordem_id, b.duplicada, b.status) == (a.ordem_id, True, S.VALIDADA)
    assert len(m.b.ordens) == 1 and m.conta() == (650_000, 350_000)
    assert m.resultados("ORDEM_CRIAR") == ["REENVIO_IGNORADO"]
    conferir_invariantes(m)


def test_tc_rn08_dez_reenvios_continuam_sendo_uma_so_ordem(m):
    ids = {m.comprar(chave_idempotencia="k").ordem_id for _ in range(10)}
    assert len(ids) == 1 and len(m.b.ordens) == 1 and m.conta() == (650_000, 350_000)


@pytest.mark.parametrize("alteracao", [dict(quantidade=99), dict(preco_centavos=3400), dict(ticker="VALE3")])
def test_tc_rn08_mesma_chave_com_conteudo_diferente_e_conflito_e_nada_muda(m, alteracao):
    from sentinel.dominio.ativo import Ativo
    from sentinel.dominio.cotacao import Cotacao
    from tests.unitarios.fakes import AGORA
    m.b.ativos["VALE3"] = Ativo("VALE3", "ACAO")
    m.b.cotacoes["VALE3"] = Cotacao("VALE3", 3500, AGORA)
    m.comprar(chave_idempotencia="k")
    antes = (m.conta(), dict(m.b.ordens))
    with pytest.raises(ConflitoIdempotenciaError):
        m.comprar(chave_idempotencia="k", **alteracao)
    assert (m.conta(), dict(m.b.ordens)) == antes
    assert m.resultados("ORDEM_CRIAR") == ["CONFLITO_IDEMPOTENCIA"]


def test_tc_rn08_chave_repetida_de_ordem_rejeitada_devolve_a_rejeicao_sem_tentar_de_novo(m):
    m.b.contas[1] = type(m.b.contas[1])(1, saldo_disponivel_centavos=100)
    a = m.comprar(chave_idempotencia="k")
    m.b.contas[1] = type(m.b.contas[1])(1, saldo_disponivel_centavos=1_000_000)
    b = m.comprar(chave_idempotencia="k")
    assert (a.status, b.status, b.duplicada) == (S.REJEITADA, S.REJEITADA, True) and b.ordem_id == a.ordem_id
    assert m.conta() == (1_000_000, 0)


@pytest.mark.parametrize("preparar", [_executada, _cancelada])
def test_tc_rn08_chave_repetida_de_ordem_encerrada_nao_cria_outra(m, preparar):
    oid = preparar(m)
    chave = next(k for (uid, k), i in m.b.chaves.items() if i == oid)
    antes = (m.conta(), m.posicao())
    r = m.comprar(chave_idempotencia=chave)
    assert r.duplicada and r.ordem_id == oid and len(m.b.ordens) == 1
    assert (m.conta(), m.posicao()) == antes


def test_tc_rn08_investidores_diferentes_podem_usar_a_mesma_chave(m):
    a = m.comprar(usuario=ANA, chave_idempotencia="k")
    b = m.comprar(usuario=BETO, chave_idempotencia="k")
    assert a.ordem_id != b.ordem_id and not b.duplicada


# ====================================================================== RN17: respostas repetidas
def test_tc_rn17_ciclo_com_todas_as_mensagens_repetidas_tem_o_mesmo_efeito_de_uma_so(m):
    oid = m.compra_validada()
    m.exec.transmitir(oid); m.exec.transmitir(oid)
    m.executar(oid, 40, 3500, id_externo="e1"); m.executar(oid, 40, 3500, id_externo="e1")
    m.executar(oid, 60, 3500, id_externo="e2"); m.executar(oid, 60, 3500, id_externo="e2")
    assert m.status(oid) is S.EXECUTADA
    assert m.conta() == (650_000, 0) and m.posicao()[0] == 200
    assert m.corretora.enviadas == [oid] and len(m.b.execucoes) == 2
    conferir_invariantes(m)


def test_tc_rn17_cancelamento_repetido_libera_a_reserva_uma_so_vez(m):
    oid = m.compra_enviada()
    for _ in range(3):
        m.exec.cancelar(ANA, oid)
    assert m.conta() == (1_000_000, 0) and m.corretora.canceladas == [oid]
    assert len([n for n in m.b.notificacoes if n[1] == "ORDEM_CANCELADA"]) == 1
    conferir_invariantes(m)


def test_tc_rn17_rejeicao_repetida_libera_a_reserva_uma_so_vez(m):
    oid = _rejeitada_pela_corretora(m)
    m.exec.processar_rejeicao(oid); m.exec.processar_rejeicao(oid)
    assert m.conta() == (1_000_000, 0)
    conferir_invariantes(m)


# ====================================================================== RN16: estados finais
def _executar(m, oid): return m.executar(oid, 1, 3500).aplicada
def _rejeitar(m, oid): return m.exec.processar_rejeicao(oid).aplicada
def _transmitir(m, oid): return m.exec.transmitir(oid).enviada
def _cancelar(m, oid): return m.exec.cancelar(ANA, oid).cancelada


@pytest.mark.parametrize("preparar", [_executada, _cancelada, _rejeitada_pela_corretora])
@pytest.mark.parametrize("operacao", [_executar, _rejeitar, _transmitir, _cancelar])
def test_tc_rn16_estado_final_nao_aceita_nenhuma_operacao_e_a_carteira_nao_muda(m, preparar, operacao):
    oid = preparar(m)
    estado = m.status(oid)
    antes = (m.conta(), m.posicao(), len(m.b.execucoes), len(m.corretora.enviadas), len(m.corretora.canceladas))
    try:
        efeito = operacao(m, oid)
    except TransicaoInvalidaError:
        efeito = False
    # a única operação "repetida" que devolve sucesso é cancelar ordem já cancelada, e ela não tem efeito novo
    assert not efeito
    assert m.status(oid) is estado
    assert (m.conta(), m.posicao(), len(m.b.execucoes), len(m.corretora.enviadas), len(m.corretora.canceladas)) == antes
    conferir_invariantes(m)


def test_tc_rn16_execucao_que_chega_depois_do_cancelamento_e_ignorada_e_nao_mexe_na_carteira(m):
    oid = m.compra_enviada()
    m.exec.cancelar(ANA, oid)
    r = m.executar(oid, 100, 3500)
    assert (r.aplicada, r.motivo_ignorada) == (False, "ESTADO_CANCELADA")
    assert m.conta() == (1_000_000, 0) and m.posicao()[0] == 100
    assert m.resultados("EXECUCAO_RECEBIDA") == ["ESTADO_CANCELADA"]


# ====================================================================== cancelamento (RN10, RN15)
def test_tc_rn10_cancela_em_cada_estado_permitido_e_libera_so_o_que_restava(m):
    e = m.compra_enviada(preco_centavos=3200)                         # ENVIADA
    p = m.compra_enviada(preco_centavos=3200); m.executar(p, 40, 3200)  # PARCIALMENTE_EXECUTADA
    for oid in (e, p):
        assert m.exec.cancelar(ANA, oid).status is S.CANCELADA
    assert m.conta() == (1_000_000 - 128_000, 0) and m.posicao()[0] == 140
    conferir_invariantes(m)


def test_tc_rn15_tentativa_de_cancelar_ordem_alheia_nao_muda_nada_e_e_auditada(m):
    oid = m.compra_enviada(usuario=ANA)
    antes = (m.conta(1), m.conta(2), m.status(oid))
    with pytest.raises(AutorizacaoError):
        m.exec.cancelar(BETO, oid)
    assert (m.conta(1), m.conta(2), m.status(oid)) == antes
    ultima = m.b.auditoria[-1]
    assert (ultima["acao"], ultima["resultado"], ultima["usuario_id"]) == ("ORDEM_CANCELAR", "NEGADO", 2)


def test_tc_rn15_investidores_cancelam_cada_um_a_sua_ordem(m):
    a = m.compra_enviada(usuario=ANA)
    b = m.compra_enviada(usuario=BETO)
    m.exec.cancelar(ANA, a)
    assert m.status(a) is S.CANCELADA and m.status(b) is S.ENVIADA
    conferir_invariantes(m, 1); conferir_invariantes(m, 2)
    assert m.conta(2) == (650_000, 350_000)


# ====================================================================== auditoria e notificação (RN13)
def test_tc_rn13_cada_mudanca_de_estado_deixa_um_evento_de_auditoria_com_a_mesma_ordem(m):
    oid = m.compra_validada()
    m.exec.transmitir(oid)
    m.executar(oid, 40, 3500)
    m.exec.cancelar(ANA, oid)
    eventos = [a["acao"] for a in m.b.auditoria]
    assert eventos == ["ORDEM_CRIADA", "ORDEM_VALIDADA", "ORDEM_ENVIADA", "ORDEM_EXECUTADA", "ORDEM_CANCELADA"]
    assert all(a["usuario_id"] == 1 for a in m.b.auditoria)


def test_tc_rn13_notifica_execucao_e_cancelamento_mas_nao_o_simples_envio(m):
    oid = m.compra_validada()
    m.exec.transmitir(oid)
    m.executar(oid, 40, 3500)
    m.exec.cancelar(ANA, oid)
    assert [n[1] for n in m.b.notificacoes] == ["ORDEM_EXECUTADA", "ORDEM_CANCELADA"]


def test_tc_rn13_eventos_de_uma_mesma_operacao_compartilham_o_id_de_correlacao(m):
    oid = m.compra_validada()
    criacao = [a["correlacao_id"] for a in m.b.auditoria]
    assert len(set(criacao)) == 1
    m.exec.cancelar(ANA, oid)
    assert m.b.auditoria[-1]["correlacao_id"] not in criacao
