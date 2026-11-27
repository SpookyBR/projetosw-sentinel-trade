"""Ambiente de integração: serviços reais sobre SQLite em memória, bolsa simulada e relógio controlado.

O horário padrão é uma quarta-feira às 11h de Brasília (pregão aberto).
"""
from datetime import datetime, timedelta, timezone

from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.posicao import Posicao
from sentinel.infra.adaptadores import (
    AuditoriaOrdens, CotacoesSQLite, FilaOrdensSQLite, OrdensSQLite, RelogioFuncao,
)
from sentinel.infra.banco import transacao
from sentinel.infra.retentativa import PoliticaRetentativa
from sentinel.infra.worker_fila import WorkerFila
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.bolsa_gateway import BolsaGatewaySimulada
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.repositorios.reserva_repositorio import ReservaRepositorio
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.calendario_pregao import CalendarioPregao
from sentinel.servicos.execucao_ordem_service import ExecucaoOrdemService
from sentinel.servicos.modo_seguro_service import EnvioOrdemService, ModoSeguroService
from sentinel.servicos.ordem_service import OrdemService
from sentinel.servicos.risco_service import RiscoService
from sentinel.servicos.validador_ordem import ValidadorOrdem

from ._fabricas import Relogio, novo_usuario

PREGAO = datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc)  # quarta-feira, 11h em Brasília
SALDO = 1_000_000           # R$ 10.000,00
QTD_PETR4 = 100


class NotificacoesGravadas:
    """Porta Notificador que só grava (para os testes que não envolvem o serviço de notificação)."""

    def __init__(self):
        self.enviadas = []

    def enviar(self, usuario_id, tipo, mensagem):
        self.enviadas.append((usuario_id, tipo, mensagem))

    def tipos(self):
        return [t for _, t, _ in self.enviadas]


class Ambiente:
    def __init__(self, conn, *, politica_bolsa="TOTAL", notificador=None, comportamento=None,
                 politica=PoliticaRetentativa(3, 0.0), timeout=1.0, email="ana@orion.example",
                 politica_modo_seguro="ENFILEIRAR", com_modo_seguro=True):
        self.conn = conn
        self.relogio = Relogio(PREGAO)
        self.auditoria = AuditoriaService(conn, self.relogio)
        self.notificador = notificador or NotificacoesGravadas()
        self.investidor = self.novo_investidor(email)
        self.comportamento = comportamento or ComportamentoSimulado()
        self.bolsa = BolsaGatewaySimulada(self.comportamento, politica=politica_bolsa)
        self.ordens = OrdemService(
            ordens=OrdensSQLite(conn), contas=ContaRepositorio(conn), posicoes=PosicaoRepositorio(conn),
            limites=LimiteRiscoRepositorio(conn), ativos=AtivoRepositorio(conn), cotacoes=CotacoesSQLite(conn),
            validador=ValidadorOrdem(CalendarioPregao(), RiscoService()), auditoria=AuditoriaOrdens(self.auditoria),
            notificador=self.notificador, unidade_de_trabalho=lambda: transacao(conn),
            relogio=RelogioFuncao(self.relogio), fila=FilaOrdensSQLite(conn))
        self.execucao = ExecucaoOrdemService(conn, self.auditoria, self.notificador, self.relogio)
        self.modo = ModoSeguroService(conn, self.auditoria, politica_modo_seguro, self.relogio)
        self.envio = EnvioOrdemService(self.ordens, self.modo, self.notificador)
        self.esperas = []
        self.worker = WorkerFila(conn, self.bolsa, self.execucao, politica=politica, timeout_segundos=timeout,
                                 relogio=self.relogio, dormir=self.esperas.append,
                                 modo_seguro=self.modo if com_modo_seguro else None)

    def novo_investidor(self, email):
        u = novo_usuario(self.conn, email=email)
        with transacao(self.conn):
            ContaRepositorio(self.conn).criar(u.id, SALDO)
            LimiteRiscoRepositorio(self.conn).salvar(LimiteRisco(u.id, 1_000_000, 3_000_000))
            PosicaoRepositorio(self.conn).salvar(Posicao(u.id, "PETR4", QTD_PETR4, 0, 3000))
            if CotacaoRepositorio(self.conn).ultima("PETR4") is None:
                CotacaoRepositorio(self.conn).inserir("PETR4", 3500, PREGAO - timedelta(seconds=2))
        return u

    # ---- atalhos ----
    def comprar(self, usuario=None, **kw):
        base = dict(lado="COMPRA", ticker="PETR4", quantidade=100, tipo="LIMITE", chave_idempotencia="c1",
                    preco_centavos=3500)
        base.update(kw)
        return self.ordens.criar(usuario or self.investidor, **base)

    def enviar(self, usuario=None, **kw):
        """Como a interface envia: passando pelo modo seguro."""
        base = dict(lado="COMPRA", ticker="PETR4", quantidade=100, tipo="LIMITE", chave_idempotencia="e1",
                    preco_centavos=3500)
        base.update(kw)
        return self.envio.criar(usuario or self.investidor, **base)

    def vender(self, usuario=None, **kw):
        base = dict(lado="VENDA", ticker="PETR4", quantidade=40, tipo="LIMITE", chave_idempotencia="v1",
                    preco_centavos=3500)
        base.update(kw)
        return self.ordens.criar(usuario or self.investidor, **base)

    def conta(self, usuario=None):
        return ContaRepositorio(self.conn).obter((usuario or self.investidor).id)

    def posicao(self, usuario=None, ticker="PETR4"):
        return PosicaoRepositorio(self.conn).obter((usuario or self.investidor).id, ticker)

    def ordem(self, ordem_id):
        return OrdemRepositorio(self.conn).obter(ordem_id)

    def reserva(self, ordem_id):
        return ReservaRepositorio(self.conn).obter(ordem_id)

    def fila(self):
        return FilaRepositorio(self.conn).contar_por_estado()

    def acoes_auditadas(self):
        return [r["acao"] for r in self.conn.execute("SELECT acao FROM auditoria ORDER BY id")]
