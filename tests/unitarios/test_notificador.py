"""Notificador simulado (canal externo de entrega, UC21, RT01)."""
import pytest

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, ValidacaoError
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.notificador import NotificadorExterno, NotificadorSimulado


def test_implementa_a_interface():
    assert isinstance(NotificadorSimulado(), NotificadorExterno)
    with pytest.raises(TypeError):
        NotificadorExterno()


def test_entrega_vai_para_a_caixa_de_saida():
    n = NotificadorSimulado()
    e = n.entregar(1, 7, "ORDEM_EXECUTADA", "Ordem 3 executada.")
    assert (e.usuario_id, e.tipo, e.mensagem, e.protocolo) == (7, "ORDEM_EXECUTADA", "Ordem 3 executada.", "N00000001")
    assert n.entregas() == [e] and n.entregas(usuario_id=8) == []


def test_reentrega_da_mesma_notificacao_nao_duplica():
    n = NotificadorSimulado()
    primeira = n.entregar(1, 7, "ORDEM_EXECUTADA", "a")
    assert n.entregar(1, 7, "ORDEM_EXECUTADA", "a") == primeira
    assert len(n.entregas()) == 1


def test_falha_simulada_nao_marca_como_entregue():
    comp = ComportamentoSimulado()
    n = NotificadorSimulado(comp)
    comp.falhar_proximas(1)
    with pytest.raises(IntegracaoIndisponivelError):
        n.entregar(1, 7, "ORDEM_REJEITADA", "x")
    assert n.entregas() == []
    n.entregar(1, 7, "ORDEM_REJEITADA", "x")
    assert len(n.entregas()) == 1


@pytest.mark.parametrize("args", [(0, 1, "T", "m"), (1, 0, "T", "m"), (1, 1, "", "m"), (1, 1, "T", ""),
                                  (1, 1, "T", "x" * 501), (1, 1, None, "m")])
def test_dados_invalidos_sao_recusados(args):
    with pytest.raises(ValidacaoError):
        NotificadorSimulado().entregar(*args)


def test_log_nao_contem_a_mensagem(caplog):
    caplog.set_level("INFO", logger="sentinel.notificador")
    NotificadorSimulado().entregar(1, 7, "ORDEM_EXECUTADA", "conteudo-da-mensagem")
    assert "conteudo-da-mensagem" not in caplog.text and "id=1" in caplog.text
