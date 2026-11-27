"""Retentativa com espera crescente (TC-RNF10)."""
import pytest

from sentinel.dominio.excecoes import (
    IntegracaoIndisponivelError, RetentativasEsgotadasError, TimeoutIntegracaoError, ValidacaoError,
)
from sentinel.infra.configuracao import Configuracao
from sentinel.infra.retentativa import PoliticaRetentativa, chamar_integracao, executar_com_retentativa


class Falhador:
    """Falha `n` vezes com o erro dado e depois devolve 'ok'."""

    def __init__(self, n, erro=IntegracaoIndisponivelError):
        self.n, self.erro, self.chamadas = n, erro, 0

    def __call__(self):
        self.chamadas += 1
        if self.chamadas <= self.n:
            raise self.erro("falha %d" % self.chamadas)
        return "ok"


def test_esperas_crescem_geometricamente_e_respeitam_o_maximo():
    p = PoliticaRetentativa(max_tentativas=6, espera_inicial_segundos=0.5, fator=2, espera_maxima_segundos=3)
    assert p.esperas() == [0.5, 1.0, 2.0, 3.0, 3.0]


def test_politica_padrao_de_referencia():
    assert PoliticaRetentativa().max_tentativas == 3
    assert PoliticaRetentativa().esperas() == [0.2, 0.4]


def test_sucesso_depois_de_falhas_transitorias():
    esperas, f = [], Falhador(2)
    assert executar_com_retentativa(f, PoliticaRetentativa(3, 0.1, 2), dormir=esperas.append) == "ok"
    assert f.chamadas == 3 and esperas == [0.1, 0.2]


def test_tc_rnf10_no_maximo_n_tentativas_e_depois_esgota():
    esperas, f = [], Falhador(99)
    with pytest.raises(RetentativasEsgotadasError) as erro:
        executar_com_retentativa(f, PoliticaRetentativa(3, 0.1, 3), dormir=esperas.append, nome="bolsa")
    assert f.chamadas == 3 and erro.value.tentativas == 3
    assert esperas == [0.1, pytest.approx(0.3)]  # não espera depois da última tentativa
    assert isinstance(erro.value, IntegracaoIndisponivelError)


def test_erro_que_nao_e_transitorio_nao_e_repetido():
    f = Falhador(5, erro=ValidacaoError)
    with pytest.raises(ValidacaoError):
        executar_com_retentativa(f, dormir=lambda s: None)
    assert f.chamadas == 1


def test_callback_de_falha_recebe_cada_tentativa():
    vistas = []
    with pytest.raises(RetentativasEsgotadasError):
        executar_com_retentativa(Falhador(9), PoliticaRetentativa(2, 0), dormir=lambda s: None,
                                 ao_falhar=lambda n, e: vistas.append((n, e.codigo)))
    assert vistas == [(1, "INTEGRACAO_INDISPONIVEL"), (2, "INTEGRACAO_INDISPONIVEL")]


def test_uma_unica_tentativa_nao_espera():
    esperas = []
    with pytest.raises(RetentativasEsgotadasError):
        executar_com_retentativa(Falhador(1), PoliticaRetentativa(1), dormir=esperas.append)
    assert esperas == []


def test_chamar_integracao_aplica_timeout_em_cada_tentativa():
    import time
    chamadas = []

    def lenta():
        chamadas.append(1)
        time.sleep(0.3)

    with pytest.raises(RetentativasEsgotadasError):
        chamar_integracao(lenta, politica=PoliticaRetentativa(2, 0), timeout_segundos=0.05, dormir=lambda s: None)
    assert len(chamadas) == 2


def test_chamar_integracao_timeout_e_retentado_e_depois_responde():
    import time
    estado = {"n": 0}

    def primeira_lenta():
        estado["n"] += 1
        if estado["n"] == 1:
            time.sleep(0.3)
        return "ok"

    assert chamar_integracao(primeira_lenta, politica=PoliticaRetentativa(2, 0), timeout_segundos=0.05,
                             dormir=lambda s: None) == "ok"
    assert issubclass(TimeoutIntegracaoError, IntegracaoIndisponivelError)


@pytest.mark.parametrize("kw", [dict(max_tentativas=0), dict(max_tentativas=11), dict(max_tentativas=2.5),
                                dict(espera_inicial_segundos=-1), dict(fator=0.5), dict(espera_maxima_segundos=601)])
def test_politica_invalida(kw):
    with pytest.raises(ValidacaoError):
        PoliticaRetentativa(**kw)


def test_configuracao_monta_a_politica_a_partir_do_ambiente():
    c = Configuracao.do_ambiente({"SENTINEL_MAX_TENTATIVAS": "4", "SENTINEL_ESPERA_INICIAL_SEGUNDOS": "1",
                                  "SENTINEL_FATOR_ESPERA": "3"})
    assert c.politica_retentativa().esperas() == [1.0, 3.0, 5.0]


def test_configuracao_recusa_tentativas_invalidas():
    with pytest.raises(ValidacaoError):
        Configuracao.do_ambiente({"SENTINEL_MAX_TENTATIVAS": "0"})
