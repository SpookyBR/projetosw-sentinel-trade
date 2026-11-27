"""Provedor de cotações simulado e comportamento configurável das integrações (TC-RF04, RT01)."""
from datetime import datetime, timezone

import pytest

from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import IntegracaoIndisponivelError, ValidacaoError
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.cotacao_provider import CotacaoProvider, ProvedorCotacoesSimulado

AGORA = datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc)


def provedor(**kw):
    base = dict(relogio=lambda: AGORA, semente=7)
    base.update(kw)
    return ProvedorCotacoesSimulado({"PETR4": 3550, "BOVA11": 12850}, **base)


def test_provedor_simulado_implementa_a_interface():
    assert isinstance(provedor(), CotacaoProvider)
    with pytest.raises(TypeError):
        CotacaoProvider()  # interface abstrata


def test_tc_rf04_cotacao_tem_preco_horario_e_variacao():
    c = provedor().obter_cotacao("petr4")
    assert isinstance(c, Cotacao)
    assert c.ticker == "PETR4" and c.preco_centavos > 0 and c.horario == AGORA
    assert isinstance(c.variacao_bps, int)


def test_oscilacao_fica_dentro_do_limite_configurado():
    p = provedor(oscilacao_maxima_bps=50)
    anterior = 3550
    for _ in range(200):
        atual = p.obter_cotacao("PETR4").preco_centavos
        assert abs(atual - anterior) <= anterior * 50 // 10_000 + 1
        anterior = atual


def test_mesma_semente_gera_a_mesma_sequencia():
    a, b = provedor(semente=1), provedor(semente=1)
    assert [a.obter_cotacao("PETR4").preco_centavos for _ in range(5)] == \
           [b.obter_cotacao("PETR4").preco_centavos for _ in range(5)]


def test_variacao_e_medida_contra_o_preco_de_referencia():
    p = provedor(oscilacao_maxima_bps=0)
    c = p.obter_cotacao("PETR4")
    assert (c.preco_centavos, c.variacao_bps) == (3550, 0)


@pytest.mark.parametrize("ticker", ["XXXX3", "ITUB4"])
def test_ativo_nao_coberto_e_recusado(ticker):
    with pytest.raises(ValidacaoError):
        provedor().obter_cotacao(ticker)


@pytest.mark.parametrize("ticker", ["PETR", "'; DROP TABLE cotacoes;--", None, 4])
def test_ticker_invalido_e_recusado_antes_de_chamar_o_provedor(ticker):
    p = provedor()
    with pytest.raises(ValidacaoError):
        p.obter_cotacao(ticker)
    assert p.comportamento.chamadas == 0


def test_tickers_cobertos():
    assert provedor().tickers_cobertos() == frozenset({"PETR4", "BOVA11"})


@pytest.mark.parametrize("precos", [{"PETR4": 0}, {"PETR4": -1}, {"INVALIDO": 100}, {"PETR4": 1.5}])
def test_preco_de_referencia_invalido_e_recusado(precos):
    with pytest.raises(ValidacaoError):
        ProvedorCotacoesSimulado(precos)


# ---------- comportamento simulado (latência e falhas) ----------
def test_falhas_programadas_e_depois_volta_a_responder():
    comp = ComportamentoSimulado()
    p = provedor(comportamento=comp)
    comp.falhar_proximas(2)
    for _ in range(2):
        with pytest.raises(IntegracaoIndisponivelError):
            p.obter_cotacao("PETR4")
    assert p.obter_cotacao("PETR4").preco_centavos > 0
    assert comp.chamadas == 3


def test_fora_do_ar_falha_ate_restabelecer():
    comp = ComportamentoSimulado()
    p = provedor(comportamento=comp)
    comp.derrubar()
    with pytest.raises(IntegracaoIndisponivelError) as erro:
        p.obter_cotacao("PETR4")
    assert erro.value.mensagem_usuario == IntegracaoIndisponivelError.mensagem_usuario
    comp.restabelecer()
    assert p.obter_cotacao("PETR4")


def test_latencia_configurada_e_aplicada():
    esperas = []
    comp = ComportamentoSimulado(latencia_segundos=0.25, dormir=esperas.append)
    provedor(comportamento=comp).obter_cotacao("PETR4")
    assert esperas == [0.25]


def test_taxa_de_falha_total_sempre_falha_e_zero_nunca_falha():
    sempre = ComportamentoSimulado(taxa_falha=1.0, semente=3)
    nunca = ComportamentoSimulado(taxa_falha=0.0, semente=3)
    for _ in range(20):
        with pytest.raises(IntegracaoIndisponivelError):
            sempre.aplicar("x")
        nunca.aplicar("x")


@pytest.mark.parametrize("kw", [{"latencia_segundos": -1}, {"taxa_falha": 1.5}, {"taxa_falha": -0.1},
                                {"latencia_segundos": True}, {"taxa_falha": "0.5"}])
def test_configuracao_invalida_e_recusada(kw):
    with pytest.raises(ValidacaoError):
        ComportamentoSimulado(**kw)


def test_falhar_proximas_recusa_valor_invalido():
    with pytest.raises(ValidacaoError):
        ComportamentoSimulado().falhar_proximas(-1)


def test_definir_referencia_passa_a_cobrir_o_ativo():
    p = provedor(oscilacao_maxima_bps=0)
    p.definir_referencia("ITUB4", 3280)
    assert p.obter_cotacao("ITUB4").preco_centavos == 3280 and "ITUB4" in p.tickers_cobertos()
    with pytest.raises(ValidacaoError):
        p.definir_referencia("ITUB4", 0)
