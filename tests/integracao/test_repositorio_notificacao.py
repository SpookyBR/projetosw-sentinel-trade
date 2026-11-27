"""NotificacaoRepositorio (TC-RF14, TC-RNF08)."""
import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.repositorios.notificacao_repositorio import NotificacaoRepositorio
from tests.integracao._fabricas import AGORA, novo_usuario


def test_inserir_e_listar_notificacoes_do_usuario(conn):
    ana = novo_usuario(conn)
    repo = NotificacaoRepositorio(conn)
    repo.inserir(ana.id, "ORDEM_EXECUTADA", "Sua ordem 1 foi executada.", AGORA)
    repo.inserir(ana.id, "ORDEM_REJEITADA", "Sua ordem 2 foi rejeitada.", AGORA)
    tipos = [n.tipo for n in repo.listar_do_usuario(ana.id)]
    assert tipos == ["ORDEM_REJEITADA", "ORDEM_EXECUTADA"]  # mais recentes primeiro


def test_tc_rnf08_usuario_so_ve_as_proprias_notificacoes(conn):
    ana = novo_usuario(conn, email="ana@orion.example")
    beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")
    repo = NotificacaoRepositorio(conn)
    repo.inserir(ana.id, "ORDEM_EXECUTADA", "da Ana", AGORA)
    repo.inserir(beto.id, "ORDEM_EXECUTADA", "do Beto", AGORA)
    assert [n.mensagem for n in repo.listar_do_usuario(ana.id)] == ["da Ana"]


def test_marcar_enviada_so_funciona_uma_vez(conn):
    ana = novo_usuario(conn)
    repo = NotificacaoRepositorio(conn)
    n = repo.inserir(ana.id, "ORDEM_EXECUTADA", "ok", AGORA)
    assert repo.listar_do_usuario(ana.id, apenas_nao_enviadas=True)[0].id == n.id
    assert repo.marcar_enviada(n.id, AGORA) is True
    assert repo.marcar_enviada(n.id, AGORA) is False
    assert repo.listar_do_usuario(ana.id, apenas_nao_enviadas=True) == []
    assert repo.obter(n.id).enviada_em == AGORA


@pytest.mark.parametrize("tipo", ["", "executada", "ORDEM EXECUTADA", "X", "A" * 41, "ORDEM_1", None, 5])
def test_tipo_fora_do_formato_e_recusado(conn, tipo):
    ana = novo_usuario(conn)
    with pytest.raises(ValidacaoError):
        NotificacaoRepositorio(conn).inserir(ana.id, tipo, "msg", AGORA)


@pytest.mark.parametrize("mensagem", ["", "   ", None, "x" * 501])
def test_mensagem_invalida_e_recusada(conn, mensagem):
    ana = novo_usuario(conn)
    with pytest.raises(ValidacaoError):
        NotificacaoRepositorio(conn).inserir(ana.id, "ORDEM_EXECUTADA", mensagem, AGORA)


def test_notificacao_para_usuario_inexistente_e_recusada(conn):
    with pytest.raises(ValidacaoError, match="inexistente"):
        NotificacaoRepositorio(conn).inserir(999, "ORDEM_EXECUTADA", "msg", AGORA)
