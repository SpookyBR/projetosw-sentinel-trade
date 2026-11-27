"""Tempo limite das chamadas externas e configuração (TC-RNF09)."""
import threading
import time

import pytest

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, TimeoutIntegracaoError, ValidacaoError
from sentinel.infra.configuracao import Configuracao
from sentinel.infra.timeout import executar_com_timeout


def test_devolve_o_resultado_dentro_do_prazo():
    assert executar_com_timeout(lambda: 42, 1.0) == 42


def test_tc_rnf09_chamada_lenta_e_abandonada_no_tempo_limite():
    liberar = threading.Event()
    inicio = time.monotonic()
    with pytest.raises(TimeoutIntegracaoError) as erro:
        executar_com_timeout(lambda: liberar.wait(5), 0.1, nome="bolsa")
    decorrido = time.monotonic() - inicio
    liberar.set()  # deixa a thread abandonada terminar
    assert decorrido < 1.0
    assert "bolsa" in erro.value.detalhe
    assert isinstance(erro.value, IntegracaoIndisponivelError)  # timeout é tratado como falha transitória


def test_excecao_da_funcao_e_repassada():
    def falha():
        raise ValidacaoError("dado ruim")
    with pytest.raises(ValidacaoError, match="dado ruim"):
        executar_com_timeout(falha, 1.0)


def test_resultado_none_e_devolvido():
    assert executar_com_timeout(lambda: None, 1.0) is None


@pytest.mark.parametrize("limite", [0, -1, 301, True, "3"])
def test_tempo_limite_invalido(limite):
    with pytest.raises(ValidacaoError):
        executar_com_timeout(lambda: 1, limite)


def test_mensagem_ao_usuario_nao_expoe_detalhe_tecnico():
    with pytest.raises(TimeoutIntegracaoError) as erro:
        executar_com_timeout(lambda: time.sleep(0.5), 0.05, nome="bolsa")
    assert "bolsa" not in erro.value.mensagem_usuario


# ---------- configuração ----------
def test_configuracao_padrao():
    assert Configuracao().timeout_integracao_segundos == 3.0


def test_configuracao_lida_do_ambiente():
    assert Configuracao.do_ambiente({"SENTINEL_TIMEOUT_INTEGRACAO_SEGUNDOS": "0.5"}).timeout_integracao_segundos == 0.5


def test_variavel_vazia_mantem_o_padrao():
    assert Configuracao.do_ambiente({"SENTINEL_TIMEOUT_INTEGRACAO_SEGUNDOS": " "}).timeout_integracao_segundos == 3.0


@pytest.mark.parametrize("valor", ["abc", "0", "-2", "1000"])
def test_valor_invalido_no_ambiente_e_recusado(valor):
    with pytest.raises(ValidacaoError):
        Configuracao.do_ambiente({"SENTINEL_TIMEOUT_INTEGRACAO_SEGUNDOS": valor})
