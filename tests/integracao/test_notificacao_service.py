"""Serviço de notificação de eventos críticos (TC-RF13, TC-RN13, TC-RNF14, TC-RNF22)."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.usuario import Administrador
from sentinel.infra.banco import transacao
from sentinel.infra.retentativa import PoliticaRetentativa
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.notificador import NotificadorSimulado
from sentinel.repositorios.notificacao_repositorio import NotificacaoRepositorio
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.notificacao_service import NotificacaoService, TipoNotificacao

from ._ambiente import Ambiente
from ._fabricas import Relogio, novo_usuario


class Cenario:
    def __init__(self, conn):
        self.conn = conn
        self.relogio = Relogio()
        self.canal_comp = ComportamentoSimulado()
        self.canal = NotificadorSimulado(self.canal_comp)
        self.servico = NotificacaoService(conn, AuditoriaService(conn, self.relogio), self.canal, relogio=self.relogio,
                                          politica=PoliticaRetentativa(2, 0), timeout_segundos=1, dormir=lambda s: None)
        self.ana = novo_usuario(conn)
        self.beto = novo_usuario(conn, email="beto@orion.example", nome="Beto")

    def pendentes(self):
        return NotificacaoRepositorio(self.conn).listar_nao_enviadas()


@pytest.fixture
def c(conn):
    return Cenario(conn)


@pytest.mark.parametrize("tipo", list(TipoNotificacao))
def test_tc_rn13_eventos_criticos_sao_registrados_e_auditados(c, tipo):
    c.servico.enviar(c.ana.id, tipo.value, "Mensagem de teste.")
    [n] = c.pendentes()
    assert (n.usuario_id, n.tipo, n.enviada_em) == (c.ana.id, tipo.value, None)
    acao = c.conn.execute("SELECT acao FROM auditoria ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert acao == "NOTIFICACAO_GERADA"


@pytest.mark.parametrize("tipo", ["LOGIN", "PROMOCAO", "ordem_executada", "", None])
def test_tipo_que_nao_e_evento_critico_e_recusado(c, tipo):
    with pytest.raises(ValidacaoError):
        c.servico.enviar(c.ana.id, tipo, "x")
    assert c.pendentes() == []


def test_destinatario_sem_perfil_de_investidor_e_recusado(c):
    admin = novo_usuario(c.conn, email="adm@orion.example", perfil="ADMINISTRADOR")
    with pytest.raises(ValidacaoError):
        c.servico.enviar(admin.id, "ORDEM_EXECUTADA", "x")
    with pytest.raises(ValidacaoError):
        c.servico.enviar(9999, "ORDEM_EXECUTADA", "x")


def test_tc_rnf14_notificacao_some_se_a_operacao_for_desfeita(c):
    with pytest.raises(RuntimeError):
        with transacao(c.conn):
            c.servico.enviar(c.ana.id, "ORDEM_EXECUTADA", "não deveria ficar")
            raise RuntimeError("falha no meio da operação")
    assert c.pendentes() == []


def test_despacho_entrega_e_marca_como_enviada(c):
    c.servico.enviar(c.ana.id, "ORDEM_EXECUTADA", "Ordem 1 executada.")
    c.servico.enviar(c.beto.id, "ORDEM_CANCELADA", "Ordem 2 cancelada.")
    assert c.servico.despachar_pendentes() == 2
    assert c.pendentes() == []
    assert [(e.usuario_id, e.tipo) for e in c.canal.entregas()] == [(c.ana.id, "ORDEM_EXECUTADA"), (c.beto.id, "ORDEM_CANCELADA")]
    assert c.servico.despachar_pendentes() == 0  # nada é entregue duas vezes


def test_canal_fora_do_ar_mantem_pendente_e_entrega_depois(c):
    c.servico.enviar(c.ana.id, "FALHA_CORRETORA", "Corretora indisponível.")
    c.canal_comp.derrubar()
    assert c.servico.despachar_pendentes() == 0
    assert len(c.pendentes()) == 1 and c.canal.entregas() == []
    c.canal_comp.restabelecer()
    assert c.servico.despachar_pendentes() == 1
    assert len(c.canal.entregas()) == 1


def test_falha_transitoria_do_canal_e_retentada(c):
    c.servico.enviar(c.ana.id, "ORDEM_EXECUTADA", "x")
    c.canal_comp.falhar_proximas(1)
    assert c.servico.despachar_pendentes() == 1
    assert c.canal_comp.chamadas == 2


def test_tc_rnf22_investidor_so_lista_as_proprias_notificacoes(c):
    c.servico.enviar(c.ana.id, "ORDEM_EXECUTADA", "da Ana")
    c.servico.enviar(c.beto.id, "ORDEM_EXECUTADA", "do Beto")
    assert [n.mensagem for n in c.servico.listar(c.ana)] == ["da Ana"]
    with pytest.raises(AutorizacaoError):
        c.servico.listar(Administrador(50, "Adm", "adm@orion.example", "h"))


def test_fluxo_completo_execucao_gera_notificacao_entregue(conn):
    canal = NotificadorSimulado()
    relogio = Relogio()
    servico = NotificacaoService(conn, AuditoriaService(conn, relogio), canal, relogio=relogio,
                                 politica=PoliticaRetentativa(1, 0), timeout_segundos=1)
    a = Ambiente(conn, notificador=servico)
    oid = a.comprar().ordem_id
    a.worker.processar_pendentes()
    assert servico.despachar_pendentes() == 1
    [entrega] = canal.entregas(a.investidor.id)
    assert entrega.tipo == "ORDEM_EXECUTADA" and ("Ordem %d" % oid) in entrega.mensagem
