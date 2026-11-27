"""Worker da fila de ordens: processamento assíncrono (RNF12, RT04, UC09, UC19).

Para cada item da tabela `fila_ordens` (cancelamentos primeiro):
  1. reserva o item (PENDENTE -> PROCESSANDO), numa transação curta;
  2. chama a bolsa FORA de transação, com timeout e retentativa (RT06) — uma bolsa lenta não trava o banco;
  3. numa única transação aplica a resposta (ordem, execução, conta, posição, reserva, auditoria e
     notificação) e conclui o item (RNF14).

Se o processo cair entre os passos 2 e 3, o item fica PROCESSANDO e a recuperação o devolve à fila. Reenviar é
seguro: a bolsa é idempotente pelo id da ordem e só a diferença executada é liquidada (RN17).

Falha de integração depois das retentativas: o sistema entra em modo de indisponibilidade segura (RN14), a falha é
auditada e o investidor é avisado na primeira vez (RN13). Conforme a política do modo seguro, o item é reagendado
(ENFILEIRAR: a ordem segue pendente, com a reserva) ou a ordem ainda não transmitida é rejeitada com a reserva
devolvida (RECUSAR). Pedidos de cancelamento são sempre reagendados. Enquanto o modo seguro durar, o worker não
transmite nada: só verifica a saúde da bolsa e, quando ela volta, reprocessa a fila (cancelamentos primeiro).
A ordem e a carteira nunca mudam por causa da falha (RN18).

Erro inesperado num item não derruba o worker: o item é reagendado e o erro vai para o log com o código de
correlação, sem dado sensível.

SQLite: cada thread usa a própria conexão. `WorkerEmSegundoPlano` recebe uma fábrica e monta o worker
dentro da thread dele.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable

from sentinel.dominio.excecoes import RetentativasEsgotadasError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.infra.banco import transacao
from sentinel.infra.retentativa import PoliticaRetentativa, chamar_integracao
from sentinel.infra.timeout import TIMEOUT_PADRAO_SEGUNDOS
from sentinel.integracoes.bolsa_gateway import BolsaGateway, RespostaBolsa, StatusBolsa
from sentinel.repositorios.fila_repositorio import FilaRepositorio, ItemFila, TipoItemFila
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from sentinel.servicos._comum import agora_utc
from sentinel.servicos.auditoria_service import novo_id_correlacao
from sentinel.servicos.execucao_ordem_service import ExecucaoOrdemService
from sentinel.servicos.modo_seguro_service import ModoSeguroService, PoliticaModoSeguro

_log = logging.getLogger("sentinel.worker")

# Espera antes de reprocessar um item cuja integração falhou (cresce a cada ciclo, até o teto).
POLITICA_REPROCESSAMENTO = PoliticaRetentativa(max_tentativas=10, espera_inicial_segundos=5.0, fator=2.0,
                                               espera_maxima_segundos=60.0)


class Desfecho(str, Enum):
    PROCESSADO = "PROCESSADO"            # resposta da bolsa aplicada
    JA_FINALIZADA = "JA_FINALIZADA"      # a ordem já estava em estado final: item só concluído
    REAGENDADO = "REAGENDADO"            # integração indisponível: volta à fila mais tarde
    RECUSADO = "RECUSADO"                # indisponível e política RECUSAR: ordem rejeitada, reserva devolvida
    ERRO = "ERRO"                        # erro inesperado: item reagendado, detalhe no log


@dataclass(frozen=True)
class ResultadoItem:
    item_id: int
    ordem_id: int
    tipo: TipoItemFila
    desfecho: Desfecho
    status_ordem: StatusOrdem | None = None


class WorkerFila:
    def __init__(
        self,
        conn: sqlite3.Connection,
        gateway: BolsaGateway,
        execucao: ExecucaoOrdemService,
        *,
        politica: PoliticaRetentativa = PoliticaRetentativa(),
        timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
        politica_reprocessamento: PoliticaRetentativa = POLITICA_REPROCESSAMENTO,
        relogio: Callable[[], datetime] = agora_utc,
        dormir: Callable[[float], None] = time.sleep,
        modo_seguro: ModoSeguroService | None = None,
    ) -> None:
        self._conn = conn
        self._gateway = gateway
        self._execucao = execucao
        self._politica = politica
        self._timeout = timeout_segundos
        self._reprocessamento = politica_reprocessamento
        self._relogio = relogio
        self._dormir = dormir
        self._modo = modo_seguro
        self._fila = FilaRepositorio(conn)
        self._ordens = OrdemRepositorio(conn)

    # ------------------------------------------------------------------ API
    def processar_um(self) -> ResultadoItem | None:
        """Processa o próximo item vencido. None quando não há nada a fazer (ou o modo seguro segue ativo)."""
        if self._modo is not None and not self._modo.tentar_restabelecer(self._verificar_saude):
            return None
        with transacao(self._conn):
            item = self._fila.reservar_proximo(self._relogio())
        if item is None:
            return None
        try:
            if item.tipo is TipoItemFila.ENVIO:
                return self._processar(item, self._enviar)
            return self._processar(item, self._cancelar)
        except Exception:  # um item ruim não pode derrubar o worker
            correlacao = novo_id_correlacao()
            _log.exception("erro inesperado no item da fila item=%d ordem=%d correlacao=%s", item.id, item.ordem_id, correlacao)
            self._reagendar(item)
            return ResultadoItem(item.id, item.ordem_id, item.tipo, Desfecho.ERRO)

    def processar_pendentes(self, maximo: int = 100) -> list[ResultadoItem]:
        """Processa até `maximo` itens vencidos e devolve o que aconteceu com cada um."""
        resultados: list[ResultadoItem] = []
        for _ in range(maximo):
            resultado = self.processar_um()
            if resultado is None:
                break
            resultados.append(resultado)
        return resultados

    # ------------------------------------------------------------------ passos
    def _processar(self, item: ItemFila, chamada: Callable) -> ResultadoItem:
        registro = self._ordens.obter(item.ordem_id)
        if registro is None or registro.status.eh_final:
            with transacao(self._conn):
                self._fila.concluir(item.id)
            return ResultadoItem(item.id, item.ordem_id, item.tipo, Desfecho.JA_FINALIZADA,
                                 registro.status if registro else None)
        try:
            resposta = chamada(registro)
        except RetentativasEsgotadasError:
            return self._tratar_indisponibilidade(item, registro)
        with transacao(self._conn):
            atualizado = self._execucao.aplicar_resposta(item.ordem_id, resposta)
            self._fila.concluir(item.id)
        return ResultadoItem(item.id, item.ordem_id, item.tipo, Desfecho.PROCESSADO, atualizado.status)

    def _tratar_indisponibilidade(self, item: ItemFila, registro) -> ResultadoItem:
        recusar = (self._modo is not None and self._modo.politica is PoliticaModoSeguro.RECUSAR
                   and item.tipo is TipoItemFila.ENVIO and registro.status is StatusOrdem.VALIDADA)
        with transacao(self._conn):
            if self._modo is not None:
                self._modo.ativar("retentativas esgotadas na bolsa")
            if recusar:
                self._execucao.registrar_falha_transmissao(item.ordem_id, item.tipo, notificar=False)
                atualizado = self._execucao.rejeitar_por_indisponibilidade(item.ordem_id)
                self._fila.concluir(item.id)
                return ResultadoItem(item.id, item.ordem_id, item.tipo, Desfecho.RECUSADO, atualizado.status)
            self._execucao.registrar_falha_transmissao(item.ordem_id, item.tipo, notificar=item.tentativas == 1)
            self._fila.reagendar(item.id, self._proxima_tentativa(item))
        return ResultadoItem(item.id, item.ordem_id, item.tipo, Desfecho.REAGENDADO, registro.status)

    def _verificar_saude(self) -> None:
        """Health check da bolsa: uma tentativa só, com tempo limite."""
        self._chamar_uma_vez(self._gateway.verificar_disponibilidade, "bolsa.saude")

    def _chamar_uma_vez(self, funcao: Callable[[], None], nome: str) -> None:
        chamar_integracao(funcao, politica=PoliticaRetentativa(max_tentativas=1), timeout_segundos=self._timeout,
                          nome=nome, dormir=self._dormir)

    def _enviar(self, registro) -> RespostaBolsa:
        if registro.status is StatusOrdem.CRIADA:  # não deveria estar na fila: a criação é uma transação só
            raise ValidacaoError("Ordem ainda não validada na fila de envio.")
        ordem = self._execucao.ordem_para_bolsa(registro)
        return self._chamar(lambda: self._gateway.enviar_ordem(ordem), "bolsa.enviar")

    def _cancelar(self, registro) -> RespostaBolsa:
        if registro.status not in (StatusOrdem.ENVIADA, StatusOrdem.PARCIALMENTE_EXECUTADA):
            raise ValidacaoError("Cancelamento na fila para ordem que não pode ser cancelada.")
        resposta = self._chamar(lambda: self._gateway.cancelar_ordem(registro.id), "bolsa.cancelar")
        if resposta.status not in (StatusBolsa.CANCELADA, StatusBolsa.EXECUTADA, StatusBolsa.REJEITADA):
            raise ValidacaoError("Resposta inesperada da bolsa ao cancelamento.")
        return resposta

    def _chamar(self, funcao: Callable[[], RespostaBolsa], nome: str) -> RespostaBolsa:
        return chamar_integracao(funcao, politica=self._politica, timeout_segundos=self._timeout, nome=nome,
                                 dormir=self._dormir)

    def _proxima_tentativa(self, item: ItemFila) -> datetime:
        n = min(max(item.tentativas, 1), self._reprocessamento.max_tentativas)
        return self._relogio() + timedelta(seconds=self._reprocessamento.espera_apos_falha(n))

    def _reagendar(self, item: ItemFila) -> None:
        try:
            with transacao(self._conn):
                self._fila.reagendar(item.id, self._proxima_tentativa(item))
        except Exception:
            _log.exception("não foi possível reagendar o item %d; a recuperação ao reiniciar o devolverá à fila", item.id)


class WorkerEmSegundoPlano:
    """Roda o processamento assíncrono numa thread própria, com conexão própria (SQLite), até `parar()`.

    `fabrica()` é chamada DENTRO da thread e devolve (ciclo, liberar): `ciclo()` faz uma rodada de trabalho
    (fila de ordens, entrega de notificações...) e devolve quantas coisas processou; `liberar()` fecha a conexão.
    Sem trabalho, a thread espera `intervalo_segundos` antes da próxima rodada.
    """

    def __init__(self, fabrica: Callable[[], tuple[Callable[[], int], Callable[[], None]]],
                 intervalo_segundos: float = 0.5) -> None:
        if isinstance(intervalo_segundos, bool) or not isinstance(intervalo_segundos, (int, float)) \
                or not 0 < intervalo_segundos <= 60:
            raise ValidacaoError("Intervalo do worker inválido.")
        self._fabrica = fabrica
        self._intervalo = float(intervalo_segundos)
        self._parar = threading.Event()
        self._pronto = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def ativo(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def iniciar(self) -> None:
        if self.ativo:
            return
        self._parar.clear()
        self._pronto.clear()
        self._thread = threading.Thread(target=self._laco, name="sentinel-worker-fila", daemon=True)
        self._thread.start()
        self._pronto.wait(5)

    def parar(self, espera_segundos: float = 10.0) -> None:
        self._parar.set()
        if self._thread is not None:
            self._thread.join(espera_segundos)

    def _laco(self) -> None:
        try:
            ciclo, liberar = self._fabrica()
        except Exception:
            _log.exception("não foi possível iniciar o worker")
            self._pronto.set()
            return
        self._pronto.set()
        try:
            while not self._parar.is_set():
                try:
                    processados = ciclo()
                except Exception:
                    _log.exception("falha no ciclo do worker; nova tentativa no próximo ciclo")
                    processados = 0
                if not processados:
                    self._parar.wait(self._intervalo)
        finally:
            liberar()
