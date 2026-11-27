"""Montagem da aplicação (composition root): cria a conexão, as integrações simuladas e os serviços.

É o único ponto que conhece todas as camadas. A interface recebe a `Aplicacao` pronta e só chama serviços;
nunca abre conexão nem escreve SQL.

Processamento assíncrono: `iniciar_processamento()` roda a recuperação da fila (RNF13) e liga o worker numa
thread com conexão própria (o SQLite não compartilha conexão entre threads). Isso exige banco em arquivo.
Nos testes, `processar_fila()` faz uma rodada síncrona com a conexão principal.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from sentinel.infra.adaptadores import (
    AuditoriaOrdens, CotacoesSQLite, FilaOrdensSQLite, OrdensSQLite, RelogioFuncao,
)
from sentinel.infra.banco import carregar_seed, conectar, criar_schema, transacao
from sentinel.infra.configuracao import Configuracao
from sentinel.infra.recuperacao import RelatorioRecuperacao, recuperar_fila
from sentinel.infra.worker_fila import ResultadoItem, WorkerEmSegundoPlano, WorkerFila
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.bolsa_gateway import BolsaGatewaySimulada
from sentinel.integracoes.cotacao_provider import ProvedorCotacoesSimulado
from sentinel.integracoes.notificador import NotificadorSimulado
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.servicos._comum import agora_utc
from sentinel.servicos.administracao_service import AdministracaoService
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.auth_service import AuthService
from sentinel.servicos.calendario_pregao import CalendarioPregao
from sentinel.servicos.carteira_service import CarteiraService
from sentinel.servicos.cotacao_service import CotacaoService
from sentinel.servicos.execucao_ordem_service import ExecucaoOrdemService
from sentinel.servicos.modo_seguro_service import EnvioOrdemService, ModoSeguroService
from sentinel.servicos.notificacao_service import NotificacaoService
from sentinel.servicos.ordem_service import OrdemService
from sentinel.servicos.risco_service import RiscoService
from sentinel.servicos.validador_ordem import ValidadorOrdem
from sentinel.servicos.verificador_auditoria import VerificadorAuditoria


class CalendarioDemonstracao(CalendarioPregao):
    """Pregão sempre aberto. SÓ para demonstrar fora do horário (SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO=1)."""

    def esta_aberto(self, agora: datetime) -> bool:
        super().esta_aberto(agora)  # mantém a validação do horário (precisa ter fuso)
        return True


@dataclass
class Simulacao:
    """Integrações simuladas compartilhadas por todas as threads (são seguras para uso concorrente)."""

    bolsa: BolsaGatewaySimulada
    provedor_cotacoes: ProvedorCotacoesSimulado
    notificador: NotificadorSimulado


@dataclass
class Servicos:
    """Serviços ligados a UMA conexão (cada thread monta os seus)."""

    auditoria: AuditoriaService
    notificacoes: NotificacaoService
    modo_seguro: ModoSeguroService
    execucao: ExecucaoOrdemService
    worker: WorkerFila


@dataclass
class Aplicacao:
    conn: sqlite3.Connection
    caminho_banco: str
    configuracao: Configuracao
    relogio: Callable[[], datetime]
    simulacao: Simulacao
    auditoria: AuditoriaService
    auth: AuthService
    notificacoes: NotificacaoService
    modo_seguro: ModoSeguroService
    execucao: ExecucaoOrdemService
    cotacoes: CotacaoService
    carteira: CarteiraService
    ordens: EnvioOrdemService
    administracao: AdministracaoService
    verificador_auditoria: VerificadorAuditoria
    worker: WorkerFila
    _em_segundo_plano: WorkerEmSegundoPlano | None = field(default=None, repr=False)

    # ------------------------------------------------------------------ processamento assíncrono
    def recuperar(self) -> RelatorioRecuperacao:
        return recuperar_fila(self.conn, self.auditoria, self.relogio)

    def iniciar_processamento(self, intervalo_segundos: float = 0.5) -> RelatorioRecuperacao:
        """Recupera a fila e liga o worker em segundo plano (banco em arquivo)."""
        if self.caminho_banco == ":memory:":
            raise RuntimeError("o processamento em segundo plano exige banco em arquivo")
        relatorio = self.recuperar()

        def fabrica():
            conn = conectar(self.caminho_banco)
            servicos = _montar_servicos(conn, self.configuracao, self.simulacao, self.relogio)
            return (lambda: _ciclo(servicos)), conn.close

        self._em_segundo_plano = WorkerEmSegundoPlano(fabrica, intervalo_segundos)
        self._em_segundo_plano.iniciar()
        return relatorio

    def processar_fila(self) -> list[ResultadoItem]:
        """Uma rodada síncrona (fila de ordens e entrega de notificações) na conexão principal."""
        resultados = self.worker.processar_pendentes()
        self.notificacoes.despachar_pendentes()
        return resultados

    @property
    def processamento_ativo(self) -> bool:
        return self._em_segundo_plano is not None and self._em_segundo_plano.ativo

    def encerrar(self) -> None:
        if self._em_segundo_plano is not None:
            self._em_segundo_plano.parar()
            self._em_segundo_plano = None
        self.conn.close()


def _ciclo(servicos: Servicos) -> int:
    processados = len(servicos.worker.processar_pendentes())
    return processados + servicos.notificacoes.despachar_pendentes()


def montar_simulacao(configuracao: Configuracao, conn: sqlite3.Connection,
                     relogio: Callable[[], datetime] = agora_utc) -> Simulacao:
    c = configuracao
    semente = None if c.semente_simulacao < 0 else c.semente_simulacao
    bolsa = BolsaGatewaySimulada(
        ComportamentoSimulado(c.bolsa_latencia_segundos, c.bolsa_taxa_falha, semente),
        politica=c.bolsa_politica_execucao)
    # Preço de referência do provedor: a última cotação gravada de cada ativo (o seed de demonstração grava uma).
    cotacoes = CotacaoRepositorio(conn)
    referencias = {}
    for ativo in AtivoRepositorio(conn).listar():
        ultima = cotacoes.ultima(ativo.ticker)
        if ultima is not None:
            referencias[ativo.ticker] = ultima.preco_centavos
    provedor = ProvedorCotacoesSimulado(
        referencias, comportamento=ComportamentoSimulado(c.cotacoes_latencia_segundos, c.cotacoes_taxa_falha, semente),
        relogio=relogio, semente=semente)  # mesmo relógio da aplicação: a idade da cotação (RN07) é comparável
    notificador = NotificadorSimulado(ComportamentoSimulado(0.0, c.notificador_taxa_falha, semente))
    return Simulacao(bolsa, provedor, notificador)


def _montar_servicos(conn: sqlite3.Connection, config: Configuracao, sim: Simulacao,
                     relogio: Callable[[], datetime]) -> Servicos:
    politica, timeout = config.politica_retentativa(), config.timeout_integracao_segundos
    auditoria = AuditoriaService(conn, relogio)
    notificacoes = NotificacaoService(conn, auditoria, sim.notificador, relogio=relogio, politica=politica,
                                      timeout_segundos=timeout)
    modo = ModoSeguroService(conn, auditoria, config.politica_modo_seguro, relogio,
                             timedelta(seconds=config.intervalo_verificacao_saude_segundos))
    execucao = ExecucaoOrdemService(conn, auditoria, notificacoes, relogio)
    worker = WorkerFila(conn, sim.bolsa, execucao, politica=politica, timeout_segundos=timeout, relogio=relogio,
                        modo_seguro=modo)
    return Servicos(auditoria, notificacoes, modo, execucao, worker)


def montar_aplicacao(caminho_banco: str | Path = ":memory:", configuracao: Configuracao | None = None, *,
                     relogio: Callable[[], datetime] = agora_utc) -> Aplicacao:
    """Abre o banco (criando o esquema e os dados-base se faltarem; é idempotente) e monta os serviços."""
    config = configuracao or Configuracao()
    caminho = str(caminho_banco)
    conn = conectar(caminho)
    criar_schema(conn)
    carregar_seed(conn)
    sim = montar_simulacao(config, conn, relogio)
    s = _montar_servicos(conn, config, sim, relogio)
    auth = AuthService(conn, s.auditoria, relogio)
    ordem_service = OrdemService(
        ordens=OrdensSQLite(conn), contas=ContaRepositorio(conn), posicoes=PosicaoRepositorio(conn),
        limites=LimiteRiscoRepositorio(conn), ativos=AtivoRepositorio(conn), cotacoes=CotacoesSQLite(conn),
        validador=ValidadorOrdem(CalendarioDemonstracao() if config.demo_mercado_sempre_aberto else CalendarioPregao(),
                                 RiscoService()), auditoria=AuditoriaOrdens(s.auditoria),
        notificador=s.notificacoes, unidade_de_trabalho=lambda: transacao(conn), relogio=RelogioFuncao(relogio),
        fila=FilaOrdensSQLite(conn))
    cotacoes = CotacaoService(conn, sim.provedor_cotacoes, politica=config.politica_retentativa(),
                              timeout_segundos=config.timeout_integracao_segundos, relogio=relogio)
    return Aplicacao(
        conn=conn, caminho_banco=caminho, configuracao=config, relogio=relogio, simulacao=sim, auditoria=s.auditoria,
        auth=auth, notificacoes=s.notificacoes, modo_seguro=s.modo_seguro, execucao=s.execucao, cotacoes=cotacoes,
        carteira=CarteiraService(conn), ordens=EnvioOrdemService(ordem_service, s.modo_seguro, s.notificacoes),
        administracao=AdministracaoService(conn, s.auditoria, s.modo_seguro, relogio,
                                           ao_cadastrar_ativo=sim.provedor_cotacoes.definir_referencia),
        verificador_auditoria=VerificadorAuditoria(conn, relogio), worker=s.worker)
