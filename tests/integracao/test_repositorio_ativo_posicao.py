"""AtivoRepositorio e PosicaoRepositorio: ativos, carteira e preço médio (TC-RF03, TC-RN02, TC-RN05, TC-RNF08)."""
import pytest

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.posicao import Posicao
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from tests.integracao._fabricas import novo_usuario


# ---------- ativos ----------
def test_ativos_do_seed_sao_listados_em_ordem(conn):
    assert [a.ticker for a in AtivoRepositorio(conn).listar()] == ["BOVA11", "HGLG11", "ITUB4", "PETR4", "VALE3"]


def test_obter_ativo_normaliza_o_ticker(conn):
    ativo = AtivoRepositorio(conn).obter(" petr4 ")
    assert ativo.ticker == "PETR4" and ativo.habilitado


def test_obter_ativo_inexistente_devolve_none(conn):
    assert AtivoRepositorio(conn).obter("ABCD3") is None


def test_ticker_fora_do_padrao_e_recusado_antes_do_banco(conn):
    with pytest.raises(ValidacaoError):
        AtivoRepositorio(conn).obter("PETR4' OR '1'='1")


def test_inserir_ativo_novo_e_duplicado(conn):
    repo = AtivoRepositorio(conn)
    repo.inserir(Ativo("MGLU3", "ACAO"))
    assert repo.obter("MGLU3").tipo.value == "ACAO"
    with pytest.raises(ValidacaoError, match="já cadastrado"):
        repo.inserir(Ativo("MGLU3", "ACAO"))


def test_tc_rn05_desabilitar_ativo_e_filtrar_habilitados(conn):
    repo = AtivoRepositorio(conn)
    ativo = repo.obter("PETR4")
    ativo.desabilitar()
    repo.salvar(ativo)
    assert not repo.obter("PETR4").habilitado
    assert "PETR4" not in [a.ticker for a in repo.listar(apenas_habilitados=True)]


def test_salvar_ativo_inexistente_falha(conn):
    with pytest.raises(ValidacaoError):
        AtivoRepositorio(conn).salvar(Ativo("ZZZZ9", "ETF"))


# ---------- posições ----------
def test_tc_rf03_carteira_com_quantidades_e_preco_medio(conn):
    ana = novo_usuario(conn)
    repo = PosicaoRepositorio(conn)
    posicao = Posicao(ana.id, "PETR4")
    posicao.adicionar(100, 3000)
    posicao.adicionar(100, 4000)
    repo.salvar(posicao)
    lida = repo.obter(ana.id, "PETR4")
    assert lida.quantidade_disponivel == 200 and lida.preco_medio_centavos == 3500


def test_salvar_duas_vezes_atualiza_em_vez_de_duplicar(conn):
    ana = novo_usuario(conn)
    repo = PosicaoRepositorio(conn)
    posicao = Posicao(ana.id, "VALE3", 50, 0, 6000)
    repo.salvar(posicao)
    posicao.reservar(20)
    repo.salvar(posicao)
    assert len(repo.listar_do_investidor(ana.id)) == 1
    lida = repo.obter(ana.id, "VALE3")
    assert (lida.quantidade_disponivel, lida.quantidade_reservada) == (30, 20)


def test_tc_rnf08_listar_carteira_so_devolve_posicoes_do_proprio_investidor(conn):
    ana = novo_usuario(conn, email="ana@orion.example")
    beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")
    repo = PosicaoRepositorio(conn)
    repo.salvar(Posicao(ana.id, "PETR4", 10, 0, 3000))
    repo.salvar(Posicao(beto.id, "VALE3", 99, 0, 6000))
    assert [p.ticker for p in repo.listar_do_investidor(ana.id)] == ["PETR4"]
    assert repo.obter(ana.id, "VALE3") is None


def test_posicao_de_ativo_ou_investidor_inexistente_e_recusada(conn):
    ana = novo_usuario(conn)
    repo = PosicaoRepositorio(conn)
    with pytest.raises(ValidacaoError):
        repo.salvar(Posicao(ana.id, "ZZZZ9", 1, 0, 100))
    with pytest.raises(ValidacaoError):
        repo.salvar(Posicao(999, "PETR4", 1, 0, 100))


def test_tc_rn02_venda_alem_da_posicao_falha_no_dominio_e_nada_e_gravado(conn):
    from sentinel.dominio.excecoes import PosicaoInsuficienteError
    ana = novo_usuario(conn)
    repo = PosicaoRepositorio(conn)
    repo.salvar(Posicao(ana.id, "PETR4", 10, 0, 3000))
    posicao = repo.obter(ana.id, "PETR4")
    with pytest.raises(PosicaoInsuficienteError):
        posicao.reservar(11)
    assert repo.obter(ana.id, "PETR4").quantidade_disponivel == 10
