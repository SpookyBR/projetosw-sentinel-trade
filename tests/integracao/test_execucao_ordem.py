"""Execução, rejeição pela corretora e cancelamento, com liquidação da reserva (TC-RF09, TC-RF10, TC-RN09,
TC-RN10, TC-RN13, TC-RN17, TC-RNF14). Serviços reais sobre SQLite em memória; a resposta da bolsa é aplicada direto."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.usuario import Administrador
from sentinel.integracoes.bolsa_gateway import RespostaBolsa, StatusBolsa as B
from sentinel.repositorios.execucao_repositorio import ExecucaoRepositorio
from sentinel.repositorios.reserva_repositorio import ReservaRepositorio

from ._ambiente import QTD_PETR4, SALDO, Ambiente


@pytest.fixture
def a(conn):
    return Ambiente(conn)


def resposta(oid, status, executada=0, preco=3500):
    return RespostaBolsa(oid, status, executada, preco if executada else None, "B%08d" % oid)


def saldo(a):
    c = a.conta()
    return c.saldo_disponivel_centavos, c.saldo_reservado_centavos


# ---------- validação + fila na mesma transação ----------
def test_ordem_validada_ganha_reserva_e_item_na_fila(a):
    r = a.comprar()
    assert r.status is S.VALIDADA
    res = a.reserva(r.ordem_id)
    assert (res.tipo.value, res.valor_reservado, res.restante, res.correlacao_id) == ("SALDO", 350_000, 350_000, r.correlacao_id)
    assert a.fila() == {"PENDENTE": 1, "PROCESSANDO": 0, "CONCLUIDA": 0}


def test_ordem_rejeitada_na_validacao_nao_entra_na_fila(a):
    r = a.comprar(quantidade=1000, preco_centavos=3500)  # R$ 35.000: acima do limite por operação
    assert r.status is S.REJEITADA and a.reserva(r.ordem_id) is None
    assert a.fila()["PENDENTE"] == 0


def test_acumulado_do_dia_nao_conta_a_propria_ordem_duas_vezes(a, conn):
    from sentinel.dominio.limite_risco import LimiteRisco
    from sentinel.infra.banco import transacao
    from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
    with transacao(conn):
        LimiteRiscoRepositorio(conn).salvar(LimiteRisco(a.investidor.id, 500_000, 1_000_000))
    # 350.000 + 350.000 = 700.000 cabem no limite diário; se a própria ordem fosse somada duas vezes,
    # a segunda daria 1.050.000 e seria rejeitada por engano.
    assert a.comprar(chave_idempotencia="d1").status is S.VALIDADA
    assert a.comprar(chave_idempotencia="d2").status is S.VALIDADA
    r = a.comprar(chave_idempotencia="d3")  # 1.050.000 > 1.000.000
    assert (r.status, r.motivo.value) == (S.REJEITADA, "LIMITE_EXCEDIDO")


def test_limite_diario_soma_ordens_anteriores_do_dia(a, conn):
    from sentinel.dominio.limite_risco import LimiteRisco
    from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
    from sentinel.infra.banco import transacao
    with transacao(conn):
        LimiteRiscoRepositorio(conn).salvar(LimiteRisco(a.investidor.id, 500_000, 600_000))
    assert a.comprar(chave_idempotencia="x1", quantidade=100, preco_centavos=3500).status is S.VALIDADA  # 350.000
    r = a.comprar(chave_idempotencia="x2", quantidade=100, preco_centavos=3500)                           # 700.000 > 600.000
    assert (r.status, r.motivo.value) == (S.REJEITADA, "LIMITE_EXCEDIDO")


# ---------- execução ----------
def test_tc_rf09_compra_executada_consome_reserva_e_credita_posicao(a):
    oid = a.comprar().ordem_id
    o = a.execucao.aplicar_resposta(oid, resposta(oid, B.EXECUTADA, 100))
    assert (o.status, o.quantidade_executada) == (S.EXECUTADA, 100)
    assert saldo(a) == (SALDO - 350_000, 0)
    p = a.posicao()
    assert (p.quantidade_disponivel, p.preco_medio_centavos) == (QTD_PETR4 + 100, 3250)
    assert a.reserva(oid).restante == 0
    assert [e.quantidade for e in ExecucaoRepositorio(a.conn).listar_da_ordem(oid)] == [100]
    assert a.acoes_auditadas()[-2:] == ["ORDEM_ENVIADA", "ORDEM_EXECUTADA"]
    assert a.notificador.tipos() == ["ORDEM_EXECUTADA"]  # RN13


def test_venda_executada_tira_ativos_e_credita_saldo(a):
    oid = a.vender(quantidade=40, preco_centavos=3600).ordem_id
    assert a.posicao().quantidade_reservada == 40
    a.execucao.aplicar_resposta(oid, resposta(oid, B.EXECUTADA, 40, 3600))
    p = a.posicao()
    assert (p.quantidade_disponivel, p.quantidade_reservada, p.preco_medio_centavos) == (60, 0, 3000)
    assert saldo(a) == (SALDO + 40 * 3600, 0)


def test_compra_a_mercado_usa_o_preco_de_referencia_da_reserva(a):
    oid = a.comprar(tipo="MERCADO", preco_centavos=None, quantidade=10).ordem_id
    para_bolsa = a.execucao.ordem_para_bolsa(a.ordem(oid))
    assert para_bolsa.preco_centavos == 3500 and a.reserva(oid).valor_reservado == 35_000
    a.execucao.aplicar_resposta(oid, resposta(oid, B.EXECUTADA, 10, para_bolsa.preco_centavos))
    assert saldo(a) == (SALDO - 35_000, 0)


def test_execucao_parcial_e_depois_cancelamento_libera_so_o_restante(a):
    oid = a.comprar(quantidade=10).ordem_id
    o = a.execucao.aplicar_resposta(oid, resposta(oid, B.PARCIALMENTE_EXECUTADA, 4))
    assert (o.status, o.quantidade_executada) == (S.PARCIALMENTE_EXECUTADA, 4)
    assert saldo(a) == (SALDO - 35_000, 35_000 - 14_000)
    o = a.execucao.aplicar_resposta(oid, resposta(oid, B.CANCELADA, 4))
    assert o.status is S.CANCELADA
    assert saldo(a) == (SALDO - 14_000, 0)  # RN10: só o restante volta
    r = a.reserva(oid)
    assert (r.valor_consumido, r.valor_liberado, r.restante) == (14_000, 21_000, 0)
    assert a.notificador.tipos() == ["ORDEM_PARCIALMENTE_EXECUTADA", "ORDEM_CANCELADA"]


def test_tc_rn17_resposta_repetida_nao_executa_duas_vezes(a):
    oid = a.comprar().ordem_id
    resp = resposta(oid, B.EXECUTADA, 100)
    a.execucao.aplicar_resposta(oid, resp)
    antes = (saldo(a), a.posicao().quantidade_total, len(a.notificador.enviadas))
    a.execucao.aplicar_resposta(oid, resp)
    assert (saldo(a), a.posicao().quantidade_total, len(a.notificador.enviadas)) == antes
    assert len(ExecucaoRepositorio(a.conn).listar_da_ordem(oid)) == 1


def test_resposta_parcial_repetida_e_ignorada(a):
    oid = a.comprar(quantidade=10).ordem_id
    a.execucao.aplicar_resposta(oid, resposta(oid, B.PARCIALMENTE_EXECUTADA, 4))
    a.execucao.aplicar_resposta(oid, resposta(oid, B.PARCIALMENTE_EXECUTADA, 4))
    assert len(ExecucaoRepositorio(a.conn).listar_da_ordem(oid)) == 1


def test_rejeicao_pela_corretora_libera_a_reserva(a):
    oid = a.vender().ordem_id
    o = a.execucao.aplicar_resposta(oid, resposta(oid, B.REJEITADA))
    assert o.status is S.REJEITADA
    assert (a.posicao().quantidade_disponivel, a.posicao().quantidade_reservada) == (QTD_PETR4, 0)
    assert a.notificador.tipos() == ["ORDEM_REJEITADA"]


def test_resposta_so_de_aceite_deixa_a_ordem_enviada(a):
    oid = a.comprar().ordem_id
    o = a.execucao.aplicar_resposta(oid, resposta(oid, B.ACEITA))
    assert o.status is S.ENVIADA and saldo(a) == (SALDO - 350_000, 350_000)
    assert a.notificador.enviadas == []


def test_resposta_de_outra_ordem_ou_quantidade_impossivel_e_recusada(a):
    oid = a.comprar().ordem_id
    with pytest.raises(ValidacaoError):
        a.execucao.aplicar_resposta(oid, resposta(oid + 1, B.EXECUTADA, 100))
    with pytest.raises(ValidacaoError):
        a.execucao.aplicar_resposta(oid, resposta(oid, B.EXECUTADA, 101))
    assert a.ordem(oid).status is S.VALIDADA  # nada foi gravado pela metade (RNF14)


def test_banco_impede_consumir_mais_que_a_reserva(a):
    oid = a.comprar(quantidade=10).ordem_id
    with pytest.raises(ValidacaoError):
        ReservaRepositorio(a.conn).consumir(oid, 35_001)


# ---------- pedido de cancelamento ----------
def test_tc_rf10_cancelamento_de_ordem_enviada_vai_para_a_fila(a):
    oid = a.comprar().ordem_id
    a.execucao.aplicar_resposta(oid, resposta(oid, B.ACEITA))
    r = a.execucao.solicitar_cancelamento(a.investidor, oid)
    assert (r.status, r.enfileirado, r.ja_cancelada) == (S.ENVIADA, True, False)
    assert a.fila()["PENDENTE"] == 2  # o envio (ainda pendente neste teste) e o cancelamento
    assert a.execucao.solicitar_cancelamento(a.investidor, oid).enfileirado  # repetir é seguro
    assert a.fila()["PENDENTE"] == 2
    assert a.acoes_auditadas().count("CANCELAMENTO_SOLICITADO") == 2


@pytest.mark.parametrize("status_bolsa", [B.EXECUTADA, B.REJEITADA])
def test_tc_rn10_cancelar_ordem_finalizada_e_recusado(a, status_bolsa):
    oid = a.comprar().ordem_id
    a.execucao.aplicar_resposta(oid, resposta(oid, status_bolsa, 100 if status_bolsa is B.EXECUTADA else 0))
    with pytest.raises(TransicaoInvalidaError):
        a.execucao.solicitar_cancelamento(a.investidor, oid)
    assert a.acoes_auditadas()[-1] == "CANCELAMENTO_SOLICITADO"  # a tentativa fica auditada


def test_cancelar_ordem_validada_segue_o_anexo_a(a):
    oid = a.comprar().ordem_id
    with pytest.raises(TransicaoInvalidaError):
        a.execucao.solicitar_cancelamento(a.investidor, oid)


def test_cancelar_ordem_ja_cancelada_e_idempotente(a):
    oid = a.comprar().ordem_id
    a.execucao.aplicar_resposta(oid, resposta(oid, B.ACEITA))
    a.execucao.aplicar_resposta(oid, resposta(oid, B.CANCELADA))
    r = a.execucao.solicitar_cancelamento(a.investidor, oid)
    assert (r.status, r.ja_cancelada, r.enfileirado) == (S.CANCELADA, True, False)


def test_tc_rn15_investidor_nao_cancela_ordem_de_outro(a):
    oid = a.comprar().ordem_id
    beto = a.novo_investidor("beto@orion.example")
    with pytest.raises(AutorizacaoError):
        a.execucao.solicitar_cancelamento(beto, oid)
    with pytest.raises(AutorizacaoError):  # ordem inexistente: mesma resposta
        a.execucao.solicitar_cancelamento(beto, 999)
    assert a.acoes_auditadas()[-1] == "ACESSO_NEGADO"


def test_administrador_nao_cancela_ordens(a):
    admin = Administrador(99, "Adm", "adm@orion.example", "h")
    with pytest.raises(AutorizacaoError):
        a.execucao.solicitar_cancelamento(admin, 1)


# ---------- recusa por indisponibilidade (política do modo seguro) ----------
def test_rejeitar_por_indisponibilidade_devolve_a_reserva_e_avisa(a):
    oid = a.comprar().ordem_id
    o = a.execucao.rejeitar_por_indisponibilidade(oid)
    assert o.status is S.REJEITADA and saldo(a) == (SALDO, 0)
    assert a.notificador.tipos() == ["FALHA_CORRETORA"]
    with pytest.raises(ValidacaoError):
        a.execucao.rejeitar_por_indisponibilidade(oid)


def test_auditoria_de_ordem_usa_acao_e_resultado_padronizados_com_o_codigo_original(a):
    a.comprar(quantidade=1000)  # R$ 35.000: acima do limite por operação
    linha = a.conn.execute("SELECT acao, resultado, detalhe FROM auditoria WHERE acao = 'ORDEM_REJEITADA'").fetchone()
    assert (linha["acao"], linha["resultado"]) == ("ORDEM_REJEITADA", "FALHA")
    assert '"resultado_ordem": "LIMITE_EXCEDIDO"' in linha["detalhe"]


def test_tc_rnf19_mesma_correlacao_da_criacao_a_execucao(a):
    r = a.comprar()
    a.worker.processar_pendentes()
    acoes = [l["acao"] for l in a.conn.execute(
        "SELECT acao FROM auditoria WHERE correlacao_id = ? ORDER BY id", (r.correlacao_id,))]
    assert acoes == ["ORDEM_CRIADA", "ORDEM_VALIDADA", "ORDEM_ENVIADA", "ORDEM_EXECUTADA"]
