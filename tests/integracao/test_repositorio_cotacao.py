"""CotacaoRepositorio (TC-RF04, TC-RN07)."""
from datetime import timedelta

import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from tests.integracao._fabricas import AGORA


def test_ultima_cotacao_e_a_mais_recente(conn):
    repo = CotacaoRepositorio(conn)
    repo.inserir("PETR4", 3500, AGORA)
    repo.inserir("PETR4", 3600, AGORA + timedelta(minutes=1))
    repo.inserir("PETR4", 3550, AGORA - timedelta(minutes=5))  # chegou atrasada, mas é mais antiga
    ultima = repo.ultima("PETR4")
    assert ultima.preco_centavos == 3600
    assert ultima.cotado_em == AGORA + timedelta(minutes=1)


def test_ativo_sem_cotacao_devolve_none(conn):
    assert CotacaoRepositorio(conn).ultima("VALE3") is None


def test_historico_vem_do_mais_recente_e_respeita_o_limite(conn):
    repo = CotacaoRepositorio(conn)
    for i in range(5):
        repo.inserir("VALE3", 6000 + i, AGORA + timedelta(minutes=i))
    precos = [c.preco_centavos for c in repo.historico("VALE3", limite=3)]
    assert precos == [6004, 6003, 6002]


@pytest.mark.parametrize("limite", [0, -5, True, "10", None])
def test_limite_invalido_do_historico_usa_o_padrao(conn, limite):
    repo = CotacaoRepositorio(conn)
    repo.inserir("VALE3", 6000, AGORA)
    assert len(repo.historico("VALE3", limite=limite)) == 1


@pytest.mark.parametrize("preco", [0, -1, 1.5, "3500", None, True])
def test_preco_invalido_do_provedor_e_recusado(conn, preco):
    with pytest.raises(ValidacaoError):
        CotacaoRepositorio(conn).inserir("PETR4", preco, AGORA)


def test_cotacao_de_ativo_inexistente_e_recusada(conn):
    with pytest.raises(ValidacaoError, match="inexistente"):
        CotacaoRepositorio(conn).inserir("ZZZZ9", 100, AGORA)


def test_data_sem_fuso_e_recusada(conn):
    with pytest.raises(ValidacaoError):
        CotacaoRepositorio(conn).inserir("PETR4", 3500, AGORA.replace(tzinfo=None))
