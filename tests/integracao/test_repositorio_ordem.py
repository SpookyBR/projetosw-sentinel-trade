"""OrdemRepositorio: persistência, idempotência e transição de estados (TC-RF08, TC-RF11, TC-RN08, TC-RN10)."""
from datetime import timedelta

import pytest

from sentinel.dominio.excecoes import OrdemDuplicadaError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.ordem import LadoOrdem, OrdemCompra, OrdemVenda
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from tests.integracao._fabricas import AGORA, nova_ordem_compra, novo_usuario


def test_inserir_grava_a_ordem_no_estado_criada(conn):
    ana = novo_usuario(conn)
    registro = OrdemRepositorio(conn).inserir(nova_ordem_compra(ana.id), AGORA)
    assert registro.status is StatusOrdem.CRIADA
    assert (registro.ticker, registro.quantidade, registro.preco_centavos) == ("PETR4", 100, 3500)
    assert registro.lado is LadoOrdem.COMPRA and registro.quantidade_executada == 0


def test_tc_rn08_chave_repetida_levanta_ordem_duplicada_e_nao_cria_outra(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    original = repo.inserir(nova_ordem_compra(ana.id, chave="abc"), AGORA)
    with pytest.raises(OrdemDuplicadaError):
        repo.inserir(nova_ordem_compra(ana.id, chave="abc", quantidade=999), AGORA)
    assert conn.execute("SELECT COUNT(*) FROM ordens").fetchone()[0] == 1
    assert repo.obter_por_chave(ana.id, "abc").id == original.id  # o serviço devolve a original


def test_mesma_chave_para_investidores_diferentes_e_permitida(conn):
    ana = novo_usuario(conn, email="ana@orion.example")
    beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")
    repo = OrdemRepositorio(conn)
    repo.inserir(nova_ordem_compra(ana.id, chave="k"), AGORA)
    repo.inserir(nova_ordem_compra(beto.id, chave="k"), AGORA)
    assert conn.execute("SELECT COUNT(*) FROM ordens").fetchone()[0] == 2


def test_ordem_de_ativo_ou_investidor_inexistente_e_recusada(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    with pytest.raises(ValidacaoError):
        repo.inserir(nova_ordem_compra(ana.id, ticker="ZZZZ9"), AGORA)
    with pytest.raises(ValidacaoError):
        repo.inserir(nova_ordem_compra(999), AGORA)


def test_tc_rf11_fluxo_completo_de_status(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    for destino in (StatusOrdem.VALIDADA, StatusOrdem.ENVIADA):
        ordem = repo.atualizar_status(ordem.id, destino, AGORA + timedelta(minutes=1))
    ordem = repo.atualizar_status(ordem.id, StatusOrdem.PARCIALMENTE_EXECUTADA, AGORA, quantidade_executada=40)
    assert ordem.quantidade_restante == 60
    ordem = repo.atualizar_status(ordem.id, "EXECUTADA", AGORA, quantidade_executada=100)
    assert ordem.status is StatusOrdem.EXECUTADA and ordem.quantidade_restante == 0
    assert ordem.atualizada_em == AGORA


@pytest.mark.parametrize("final", ["EXECUTADA", "REJEITADA", "CANCELADA"])
def test_tc_rn10_estado_final_nao_muda_mais(conn, final):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    caminho = {"EXECUTADA": ["VALIDADA", "ENVIADA", "EXECUTADA"], "REJEITADA": ["REJEITADA"],
               "CANCELADA": ["VALIDADA", "ENVIADA", "CANCELADA"]}[final]
    for etapa in caminho:
        ordem = repo.atualizar_status(ordem.id, etapa, AGORA, quantidade_executada=100 if etapa == "EXECUTADA" else None)
    for destino in StatusOrdem:
        with pytest.raises(TransicaoInvalidaError):
            repo.atualizar_status(ordem.id, destino, AGORA)
    assert repo.obter(ordem.id).status.value == final


@pytest.mark.parametrize("destino", ["EXECUTADA", "ENVIADA", "CANCELADA", "PARCIALMENTE_EXECUTADA"])
def test_pular_etapas_e_recusado(conn, destino):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    with pytest.raises(TransicaoInvalidaError):
        repo.atualizar_status(ordem.id, destino, AGORA)
    assert repo.obter(ordem.id).status is StatusOrdem.CRIADA


def test_status_desconhecido_e_ordem_inexistente_sao_recusados(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    with pytest.raises(ValidacaoError):
        repo.atualizar_status(ordem.id, "INVENTADO", AGORA)
    with pytest.raises(ValidacaoError, match="inexistente"):
        repo.atualizar_status(999, "VALIDADA", AGORA)


@pytest.mark.parametrize("executada", [-1, 101, 1.5, True])
def test_quantidade_executada_invalida_e_recusada(conn, executada):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    repo.atualizar_status(ordem.id, "VALIDADA", AGORA)
    repo.atualizar_status(ordem.id, "ENVIADA", AGORA)
    with pytest.raises(ValidacaoError):
        repo.atualizar_status(ordem.id, "PARCIALMENTE_EXECUTADA", AGORA, quantidade_executada=executada)


def test_quantidade_executada_nao_pode_diminuir(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    repo.atualizar_status(ordem.id, "VALIDADA", AGORA)
    repo.atualizar_status(ordem.id, "ENVIADA", AGORA)
    repo.atualizar_status(ordem.id, "PARCIALMENTE_EXECUTADA", AGORA, quantidade_executada=50)
    with pytest.raises(ValidacaoError):
        repo.atualizar_status(ordem.id, "EXECUTADA", AGORA, quantidade_executada=10)


def test_atualizacao_concorrente_perde_a_corrida_com_erro_de_transicao(conn):
    """Se outro processo mudou o status depois da leitura, o UPDATE (compare-and-swap) não grava."""
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    ordem = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    original_obter = repo.obter
    chamadas = {"n": 0}

    def obter_com_corrida(ordem_id):
        registro = original_obter(ordem_id)
        chamadas["n"] += 1
        if chamadas["n"] == 1:  # depois da primeira leitura, outro processo rejeita a ordem
            conn.execute("UPDATE ordens SET status = 'REJEITADA' WHERE id = ?", (ordem_id,))
        return registro

    repo.obter = obter_com_corrida
    with pytest.raises(TransicaoInvalidaError):
        repo.atualizar_status(ordem.id, "VALIDADA", AGORA)
    assert original_obter(ordem.id).status is StatusOrdem.REJEITADA


def test_tc_rnf08_historico_so_devolve_ordens_do_proprio_investidor_e_filtra_status(conn):
    ana = novo_usuario(conn, email="ana@orion.example")
    beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")
    repo = OrdemRepositorio(conn)
    a1 = repo.inserir(nova_ordem_compra(ana.id, chave="a1"), AGORA)
    repo.inserir(nova_ordem_compra(ana.id, chave="a2"), AGORA)
    repo.inserir(nova_ordem_compra(beto.id, chave="b1"), AGORA)
    repo.atualizar_status(a1.id, "VALIDADA", AGORA)
    assert len(repo.listar_do_investidor(ana.id)) == 2
    assert [o.id for o in repo.listar_do_investidor(ana.id, status="VALIDADA")] == [a1.id]
    assert all(o.investidor_id == ana.id for o in repo.listar_do_investidor(ana.id))


def test_listar_por_status(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    o = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    repo.atualizar_status(o.id, "VALIDADA", AGORA)
    repo.atualizar_status(o.id, "ENVIADA", AGORA)
    assert [x.id for x in repo.listar_por_status("ENVIADA")] == [o.id]
    assert repo.listar_por_status(StatusOrdem.CRIADA) == []


@pytest.mark.parametrize("status", ["CRIADA", "VALIDADA", "ENVIADA", "PARCIALMENTE_EXECUTADA", "EXECUTADA",
                                    "REJEITADA", "CANCELADA"])
def test_para_dominio_reconstitui_o_status_gravado(conn, status):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    registro = repo.inserir(nova_ordem_compra(ana.id), AGORA)
    conn.execute("UPDATE ordens SET status = ? WHERE id = ?", (status, registro.id))
    ordem = repo.obter(registro.id).para_dominio()
    assert isinstance(ordem, OrdemCompra) and ordem.status.value == status
    assert ordem.chave_idempotencia == "k1" and ordem.quantidade == 100


def test_para_dominio_de_venda_e_ordem_a_mercado(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    registro = repo.inserir(OrdemVenda(ana.id, "VALE3", 10, "MERCADO", "v1"), AGORA)
    ordem = registro.para_dominio()
    assert isinstance(ordem, OrdemVenda) and ordem.preco_centavos is None


def _execucao(conn, ordem_id, quantidade, preco):
    conn.execute("INSERT INTO execucoes (ordem_id, quantidade, preco_centavos, executada_em) VALUES (?, ?, ?, ?)",
                 (ordem_id, quantidade, preco, "2026-11-10T12:00:00+00:00"))


def test_tc_rn03_valor_comprometido_no_dia(conn):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    inicio, fim = AGORA.replace(hour=0), AGORA.replace(hour=0) + timedelta(days=1)
    viva = repo.inserir(nova_ordem_compra(ana.id, chave="a", quantidade=100, preco=3000), AGORA)       # 300.000
    rejeitada = repo.inserir(nova_ordem_compra(ana.id, chave="b", quantidade=100, preco=9000), AGORA)  # não conta
    repo.atualizar_status(rejeitada.id, "REJEITADA", AGORA)
    cancelada = repo.inserir(nova_ordem_compra(ana.id, chave="c", quantidade=100, preco=9000), AGORA)  # não conta
    for etapa in ("VALIDADA", "ENVIADA", "CANCELADA"):
        repo.atualizar_status(cancelada.id, etapa, AGORA)
    mercado = repo.inserir(OrdemCompra(ana.id, "PETR4", 10, "MERCADO", "d"), AGORA)                  # só o executado
    _execucao(conn, mercado.id, 4, 3500)                                                                # 14.000
    repo.inserir(nova_ordem_compra(ana.id, chave="ontem", preco=9999), AGORA - timedelta(days=1))     # outro dia
    assert viva.id and repo.valor_comprometido_no_dia(ana.id, inicio, fim) == 314_000


def test_valor_comprometido_ignora_ordens_de_outro_investidor(conn):
    ana = novo_usuario(conn, email="ana@orion.example")
    beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")
    repo = OrdemRepositorio(conn)
    repo.inserir(nova_ordem_compra(beto.id, chave="b", quantidade=100, preco=1000), AGORA)
    inicio = AGORA.replace(hour=0)
    assert repo.valor_comprometido_no_dia(ana.id, inicio, inicio + timedelta(days=1)) == 0
