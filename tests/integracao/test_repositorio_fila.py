"""FilaRepositorio: fila persistida, prioridade de cancelamento e recuperação (TC-RNF12, TC-RNF13, TC-RN14)."""
from datetime import timedelta

import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.repositorios.fila_repositorio import FilaRepositorio, TipoItemFila
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from tests.integracao._fabricas import AGORA, nova_ordem_compra, novo_usuario


def _ordens(conn, quantas=1):
    ana = novo_usuario(conn)
    repo = OrdemRepositorio(conn)
    return [repo.inserir(nova_ordem_compra(ana.id, chave="k%d" % i), AGORA).id for i in range(quantas)]


def test_enfileirar_e_reservar_o_proximo(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    item = fila.enfileirar(ordem_id, TipoItemFila.ENVIO, AGORA)
    assert item.estado == "PENDENTE" and item.tentativas == 0
    reservado = fila.reservar_proximo(AGORA)
    assert reservado.id == item.id and reservado.estado == "PROCESSANDO" and reservado.tentativas == 1
    assert fila.reservar_proximo(AGORA) is None  # nada mais a processar


def test_enfileirar_duas_vezes_o_mesmo_trabalho_nao_duplica(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    primeiro = fila.enfileirar(ordem_id, "ENVIO", AGORA)
    segundo = fila.enfileirar(ordem_id, "ENVIO", AGORA + timedelta(hours=1))
    assert primeiro.id == segundo.id
    assert conn.execute("SELECT COUNT(*) FROM fila_ordens").fetchone()[0] == 1


def test_tc_rn14_cancelamento_tem_prioridade_sobre_envio(conn):
    a, b = _ordens(conn, 2)
    fila = FilaRepositorio(conn)
    fila.enfileirar(a, "ENVIO", AGORA)
    fila.enfileirar(b, "CANCELAMENTO", AGORA)  # entrou depois, mas sai primeiro
    assert fila.reservar_proximo(AGORA).tipo is TipoItemFila.CANCELAMENTO
    assert fila.reservar_proximo(AGORA).tipo is TipoItemFila.ENVIO


def test_item_so_e_reservado_quando_vence_a_proxima_tentativa(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    fila.enfileirar(ordem_id, "ENVIO", AGORA, proxima_tentativa_em=AGORA + timedelta(seconds=30))
    assert fila.reservar_proximo(AGORA) is None
    assert fila.reservar_proximo(AGORA + timedelta(seconds=30)) is not None


def test_concluir_tira_o_item_da_fila(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    fila.enfileirar(ordem_id, "ENVIO", AGORA)
    item = fila.reservar_proximo(AGORA)
    fila.concluir(item.id)
    assert fila.obter(item.id).estado == "CONCLUIDA"
    assert fila.reservar_proximo(AGORA + timedelta(days=1)) is None
    with pytest.raises(ValidacaoError):  # concluir de novo não é permitido
        fila.concluir(item.id)


def test_tc_rnf10_reagendar_devolve_o_item_com_espera_e_conta_tentativas(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    fila.enfileirar(ordem_id, "ENVIO", AGORA)
    item = fila.reservar_proximo(AGORA)
    fila.reagendar(item.id, AGORA + timedelta(seconds=2))
    assert fila.reservar_proximo(AGORA + timedelta(seconds=1)) is None
    de_novo = fila.reservar_proximo(AGORA + timedelta(seconds=2))
    assert de_novo.id == item.id and de_novo.tentativas == 2


def test_reagendar_item_que_nao_esta_em_processamento_falha(conn):
    (ordem_id,) = _ordens(conn)
    fila = FilaRepositorio(conn)
    item = fila.enfileirar(ordem_id, "ENVIO", AGORA)
    with pytest.raises(ValidacaoError):
        fila.reagendar(item.id, AGORA)


def test_tc_rnf13_recuperacao_apos_reinicio_devolve_processando_para_pendente(conn):
    a, b = _ordens(conn, 2)
    fila = FilaRepositorio(conn)
    fila.enfileirar(a, "ENVIO", AGORA)
    fila.enfileirar(b, "ENVIO", AGORA)
    fila.reservar_proximo(AGORA)  # o sistema "cai" com um item PROCESSANDO
    assert fila.contar_por_estado() == {"PENDENTE": 1, "PROCESSANDO": 1, "CONCLUIDA": 0}
    assert fila.recuperar_processando() == 1
    assert fila.contar_por_estado() == {"PENDENTE": 2, "PROCESSANDO": 0, "CONCLUIDA": 0}


def test_dois_workers_nao_reservam_o_mesmo_item(conn, tmp_path):
    from sentinel.infra.banco import conectar, criar_schema, carregar_seed
    caminho = tmp_path / "fila.db"
    c1 = conectar(caminho)
    criar_schema(c1)
    carregar_seed(c1)
    (ordem_id,) = _ordens(c1)
    FilaRepositorio(c1).enfileirar(ordem_id, "ENVIO", AGORA)
    c2 = conectar(caminho)
    primeiro = FilaRepositorio(c1).reservar_proximo(AGORA)
    segundo = FilaRepositorio(c2).reservar_proximo(AGORA)
    assert primeiro is not None and segundo is None
    c1.close()
    c2.close()


def test_tipo_ou_ordem_invalidos_sao_recusados(conn):
    fila = FilaRepositorio(conn)
    with pytest.raises(ValidacaoError):
        fila.enfileirar(1, "TRANSMITIR", AGORA)
    with pytest.raises(ValidacaoError, match="inexistente"):
        fila.enfileirar(999, "ENVIO", AGORA)
