"""Timeout e retentativa nas integrações, com worker, bolsa simulada e SQLite reais (TC-RNF09, TC-RNF10, TC-RN17,
TC-RN18). As latências são curtas para o teste ser rápido, mas as chamadas e as threads são de verdade."""
import time
from datetime import timedelta

import pytest

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, RetentativasEsgotadasError, TimeoutIntegracaoError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.infra.retentativa import PoliticaRetentativa, chamar_integracao
from sentinel.infra.worker_fila import Desfecho
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.bolsa_gateway import BolsaGatewaySimulada
from sentinel.integracoes.cotacao_provider import ProvedorCotacoesSimulado
from sentinel.repositorios.fila_repositorio import FilaRepositorio
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.notificacao_service import NotificacaoService
from sentinel.integracoes.notificador import NotificadorSimulado

from ._ambiente import SALDO, Ambiente

TIMEOUT = 0.05
LENTA = 0.4


class BolsaLentaNaPrimeira(BolsaGatewaySimulada):
    """A primeira chamada demora mais que o timeout, mas a bolsa RECEBE a ordem (timeout ambíguo)."""

    def __init__(self):
        super().__init__()
        self.chamadas = 0

    def enviar_ordem(self, ordem):
        self.chamadas += 1
        if self.chamadas == 1:
            time.sleep(LENTA)  # quem chamou já desistiu, mas a bolsa processa a ordem mesmo assim
        return super().enviar_ordem(ordem)


def ambiente(conn, **kw):
    kw.setdefault("timeout", TIMEOUT)
    return Ambiente(conn, **kw)


def item(a, oid):
    return FilaRepositorio(a.conn).obter_por_ordem(oid, "ENVIO")


# ---------- timeout ----------
def test_tc_rnf09_bolsa_lenta_e_abandonada_no_tempo_limite_sem_alterar_a_carteira(conn):
    comp = ComportamentoSimulado(latencia_segundos=LENTA)
    a = ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0))
    oid = a.comprar().ordem_id
    inicio = time.monotonic()
    [r] = a.worker.processar_pendentes()
    decorrido = time.monotonic() - inicio
    assert r.desfecho is Desfecho.REAGENDADO
    assert decorrido < 2 * LENTA  # duas tentativas abandonadas em ~2 × 0,05 s, não 2 × 0,4 s
    assert a.ordem(oid).status is S.VALIDADA                                       # RN18: a ordem não some
    c = a.conta()
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (SALDO - 350_000, 350_000)  # reserva mantida
    assert item(a, oid).estado == "PENDENTE"


def test_timeout_ambiguo_a_retentativa_nao_executa_duas_vezes(conn):
    bolsa = BolsaLentaNaPrimeira()
    a = ambiente(conn, politica=PoliticaRetentativa(3, LENTA + 0.1))
    a.worker._gateway = bolsa
    a.worker._dormir = time.sleep  # espera de verdade: a retentativa chega depois que a bolsa gravou a 1ª chamada
    oid = a.comprar().ordem_id
    [r] = a.worker.processar_pendentes()
    assert r.desfecho is Desfecho.PROCESSADO and r.status_ordem is S.EXECUTADA
    assert bolsa.chamadas == 2 and bolsa.ordens_recebidas == 1  # RN17: a bolsa viu a mesma ordem duas vezes
    c = a.conta()
    assert (c.saldo_disponivel_centavos, c.saldo_reservado_centavos) == (SALDO - 350_000, 0)
    assert a.posicao().quantidade_total == 200


def test_cotacao_com_timeout_e_retentativa(conn):
    comp = ComportamentoSimulado(latencia_segundos=LENTA)
    provedor = ProvedorCotacoesSimulado({"PETR4": 3550}, comportamento=comp)
    with pytest.raises(RetentativasEsgotadasError):
        chamar_integracao(lambda: provedor.obter_cotacao("PETR4"), politica=PoliticaRetentativa(2, 0),
                          timeout_segundos=TIMEOUT, dormir=lambda s: None)
    comp.configurar(latencia_segundos=0)
    assert chamar_integracao(lambda: provedor.obter_cotacao("PETR4"), timeout_segundos=TIMEOUT).preco_centavos > 0


def test_canal_de_notificacao_lento_nao_trava_e_deixa_pendente(conn):
    a = ambiente(conn)
    comp = ComportamentoSimulado(latencia_segundos=LENTA)
    servico = NotificacaoService(conn, AuditoriaService(conn, a.relogio), NotificadorSimulado(comp),
                                 relogio=a.relogio, politica=PoliticaRetentativa(1, 0), timeout_segundos=TIMEOUT)
    servico.enviar(a.investidor.id, "ORDEM_EXECUTADA", "x")
    inicio = time.monotonic()
    assert servico.despachar_pendentes() == 0
    assert time.monotonic() - inicio < LENTA


# ---------- retentativa ----------
def test_tc_rnf10_falhas_transitorias_sao_retentadas_com_espera_crescente(conn):
    comp = ComportamentoSimulado()
    a = ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(3, 0.2, 2))
    oid = a.comprar().ordem_id
    comp.falhar_proximas(2)
    [r] = a.worker.processar_pendentes()
    assert (r.desfecho, r.status_ordem) == (Desfecho.PROCESSADO, S.EXECUTADA)
    assert comp.chamadas == 3
    assert a.esperas == [0.2, 0.4]
    assert a.bolsa.ordens_recebidas == 1 and a.ordem(oid).quantidade_executada == 100


def test_tc_rnf10_no_maximo_n_tentativas_e_reagendamento_crescente(conn):
    comp = ComportamentoSimulado()  # sem modo seguro: isola o reagendamento do próprio worker
    a = ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(3, 0.1, 3), com_modo_seguro=False)
    oid = a.comprar().ordem_id
    comp.derrubar()
    [r] = a.worker.processar_pendentes()
    assert r.desfecho is Desfecho.REAGENDADO
    assert comp.chamadas == 3                       # exatamente N tentativas
    assert a.esperas == [0.1, pytest.approx(0.3)]  # espera crescente entre elas
    primeiro = item(a, oid)
    assert primeiro.proxima_tentativa_em == a.relogio() + timedelta(seconds=5)
    assert a.worker.processar_pendentes() == []      # ainda não venceu
    a.relogio.avancar(seconds=5)
    a.worker.processar_pendentes()
    assert comp.chamadas == 6
    assert item(a, oid).proxima_tentativa_em == a.relogio() + timedelta(seconds=10)  # o reagendamento também cresce
    assert item(a, oid).tentativas == 2


def test_falha_definitiva_e_auditada_e_o_investidor_e_avisado_uma_vez(conn):
    comp = ComportamentoSimulado()
    a = ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0), com_modo_seguro=False)
    a.comprar()
    comp.derrubar()
    a.worker.processar_pendentes()
    a.relogio.avancar(minutes=1)
    a.worker.processar_pendentes()
    assert a.acoes_auditadas().count("FALHA_INTEGRACAO") == 2
    assert a.notificador.tipos() == ["FALHA_CORRETORA"]


def test_erro_de_dado_nao_e_retentado(conn):
    comp = ComportamentoSimulado()
    a = ambiente(conn, comportamento=comp)
    oid = a.vender(tipo="MERCADO", preco_centavos=None).ordem_id
    conn.execute("DELETE FROM cotacoes")  # sem cotação, a venda a mercado não tem preço para a bolsa
    [r] = a.worker.processar_pendentes()
    assert r.desfecho is Desfecho.ERRO and comp.chamadas == 0
    assert item(a, oid).estado == "PENDENTE"  # volta à fila; nada se perde


def test_timeout_e_tratado_como_falha_transitoria():
    assert issubclass(TimeoutIntegracaoError, IntegracaoIndisponivelError)
    assert issubclass(RetentativasEsgotadasError, IntegracaoIndisponivelError)
