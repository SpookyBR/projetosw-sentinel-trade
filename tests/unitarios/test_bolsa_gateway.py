"""Bolsa simulada: respostas, idempotência, cancelamento, latência e falhas (TC-RF09, TC-RN17, RT01)."""
import pytest

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, ValidacaoError
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.bolsa_gateway import (
    BolsaGateway, BolsaGatewaySimulada, OrdemBolsa, PoliticaExecucao, StatusBolsa,
)


def ordem(oid=1, quantidade=100, preco=3500, lado="COMPRA"):
    return OrdemBolsa(oid, "PETR4", lado, "LIMITE", quantidade, preco)


def test_implementa_a_interface():
    assert isinstance(BolsaGatewaySimulada(), BolsaGateway)
    with pytest.raises(TypeError):
        BolsaGateway()


def test_tc_rf09_execucao_total_ao_preco_informado():
    r = BolsaGatewaySimulada().enviar_ordem(ordem())
    assert (r.status, r.quantidade_executada, r.preco_execucao_centavos) == (StatusBolsa.EXECUTADA, 100, 3500)
    assert r.protocolo == "B00000001"


def test_execucao_parcial_usa_a_fracao_configurada():
    b = BolsaGatewaySimulada(politica="PARCIAL", fracao_parcial_percentual=30)
    r = b.enviar_ordem(ordem(quantidade=10))
    assert (r.status, r.quantidade_executada) == (StatusBolsa.PARCIALMENTE_EXECUTADA, 3)


def test_parcial_de_uma_unidade_executa_tudo():
    r = BolsaGatewaySimulada(politica="PARCIAL").enviar_ordem(ordem(quantidade=1))
    assert r.status is StatusBolsa.EXECUTADA


def test_sem_execucao_e_rejeicao():
    assert BolsaGatewaySimulada(politica="SEM_EXECUCAO").enviar_ordem(ordem()).status is StatusBolsa.ACEITA
    r = BolsaGatewaySimulada(politica=PoliticaExecucao.REJEITAR).enviar_ordem(ordem())
    assert (r.status, r.quantidade_executada, r.motivo) == (StatusBolsa.REJEITADA, 0, "recusada pela bolsa simulada")


def test_tc_rn17_reenvio_da_mesma_ordem_devolve_a_mesma_resposta_sem_executar_de_novo():
    b = BolsaGatewaySimulada(politica="PARCIAL")
    primeira = b.enviar_ordem(ordem())
    b.configurar(politica="TOTAL")  # mesmo mudando a política, o reenvio não reexecuta
    assert b.enviar_ordem(ordem()) == primeira
    assert b.ordens_recebidas == 1


def test_cancelamento_de_ordem_aberta_mantem_o_que_ja_foi_executado():
    b = BolsaGatewaySimulada(politica="PARCIAL")
    b.enviar_ordem(ordem(quantidade=10))
    r = b.cancelar_ordem(1)
    assert (r.status, r.quantidade_executada) == (StatusBolsa.CANCELADA, 5)
    assert b.cancelar_ordem(1) == r  # cancelar duas vezes é seguro


def test_cancelar_ordem_executada_devolve_a_situacao_final():
    b = BolsaGatewaySimulada()
    b.enviar_ordem(ordem())
    assert b.cancelar_ordem(1).status is StatusBolsa.EXECUTADA


def test_cancelar_ordem_desconhecida_e_recusado():
    with pytest.raises(ValidacaoError):
        BolsaGatewaySimulada().cancelar_ordem(99)


def test_falha_programada_nao_registra_a_ordem():
    comp = ComportamentoSimulado()
    b = BolsaGatewaySimulada(comp)
    comp.falhar_proximas(1)
    with pytest.raises(IntegracaoIndisponivelError):
        b.enviar_ordem(ordem())
    assert b.ordens_recebidas == 0
    assert b.enviar_ordem(ordem()).status is StatusBolsa.EXECUTADA


def test_verificacao_de_disponibilidade():
    comp = ComportamentoSimulado()
    b = BolsaGatewaySimulada(comp)
    b.verificar_disponibilidade()
    comp.derrubar()
    with pytest.raises(IntegracaoIndisponivelError):
        b.verificar_disponibilidade()


def test_latencia_configurada_e_aplicada_no_envio():
    esperas = []
    b = BolsaGatewaySimulada(ComportamentoSimulado(latencia_segundos=1.5, dormir=esperas.append))
    b.enviar_ordem(ordem())
    assert esperas == [1.5]


@pytest.mark.parametrize("kw", [{"politica": "QUALQUER"}, {"fracao_parcial_percentual": 0},
                                {"fracao_parcial_percentual": 100}, {"fracao_parcial_percentual": True}])
def test_configuracao_invalida(kw):
    with pytest.raises(ValidacaoError):
        BolsaGatewaySimulada(**kw)


@pytest.mark.parametrize("campos", [
    dict(ordem_id=0), dict(ticker="X"), dict(lado="TROCA"), dict(tipo="STOP"), dict(quantidade=0), dict(preco_centavos=-1),
])
def test_ordem_para_a_bolsa_e_validada(campos):
    base = dict(ordem_id=1, ticker="PETR4", lado="COMPRA", tipo="LIMITE", quantidade=1, preco_centavos=1)
    base.update(campos)
    with pytest.raises(ValidacaoError):
        OrdemBolsa(**base)


def test_envio_de_objeto_que_nao_e_ordem_e_recusado():
    with pytest.raises(ValidacaoError):
        BolsaGatewaySimulada().enviar_ordem({"ordem_id": 1})
