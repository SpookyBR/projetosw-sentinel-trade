"""Transmissão, execução e cancelamento de ordens (UC09, UC10, UC19; RF09, RF10, RN09, RN10, RN13, RN17).

DEPENDÊNCIA: no plano de commits, "execução e cancelamento com liberação de reserva" é do núcleo de
ordens (Miguel) e ainda não existia. O worker da fila precisa disso, então este serviço traz o mínimo
necessário, sobre os mesmos repositórios e regras do domínio. Se o núcleo ganhar a sua versão, este
serviço deve ser substituído por ela, e não mantido em paralelo.

Regras aplicadas:
- toda mudança de status segue o mapa de transições do domínio (o repositório confere de novo);
- a resposta da bolsa traz a quantidade executada ACUMULADA; só a diferença para o que já foi gravado é
  liquidada, então uma resposta repetida não executa duas vezes (RN17);
- execução consome a reserva; rejeição e cancelamento liberam o que restou (RN09), tudo na mesma
  transação da mudança de status, da auditoria e da notificação (RNF14);
- cancelamento só em ENVIADA ou PARCIALMENTE_EXECUTADA (RN10, Anexo A); pedir de novo é seguro.
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.excecoes import AutorizacaoError, SentinelError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.moeda import formatar_reais
from sentinel.dominio.ordem import LadoOrdem, TipoOrdem
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import inteiro_positivo
from sentinel.integracoes.bolsa_gateway import OrdemBolsa, RespostaBolsa, StatusBolsa
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.execucao_repositorio import ExecucaoRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio, TipoItemFila
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio, RegistroOrdem
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.repositorios.reserva_repositorio import Reserva, ReservaRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.servicos._comum import agora_utc, transacao_ou_existente
from sentinel.servicos.auditoria_service import AuditoriaService, novo_id_correlacao
from sentinel.servicos.portas import Notificador

_log = logging.getLogger("sentinel.execucao")
_CANCELAVEIS = (StatusOrdem.ENVIADA, StatusOrdem.PARCIALMENTE_EXECUTADA)


@dataclass(frozen=True)
class ResultadoCancelamento:
    ordem_id: int
    status: StatusOrdem
    enfileirado: bool      # True: pedido aceito e colocado na fila (o cancelamento é confirmado pela bolsa)
    ja_cancelada: bool = False


class ExecucaoOrdemService:
    def __init__(self, conn: sqlite3.Connection, auditoria: AuditoriaService, notificador: Notificador,
                 relogio: Callable[[], datetime] = agora_utc) -> None:
        self._conn = conn
        self._auditoria = auditoria
        self._notificador = notificador
        self._relogio = relogio
        self._ordens = OrdemRepositorio(conn)
        self._contas = ContaRepositorio(conn)
        self._posicoes = PosicaoRepositorio(conn)
        self._reservas = ReservaRepositorio(conn)
        self._execucoes = ExecucaoRepositorio(conn)
        self._fila = FilaRepositorio(conn)
        self._cotacoes = CotacaoRepositorio(conn)

    # ================================================================== pedido de cancelamento (UC10)
    def solicitar_cancelamento(self, usuario: Usuario, ordem_id: int) -> ResultadoCancelamento:
        """Aceita o pedido e o coloca na fila (cancelamentos têm prioridade, RN14). Idempotente."""
        correlacao = novo_id_correlacao()
        try:
            exigir_permissao(usuario, Permissao.CANCELAR_ORDEM)
        except AutorizacaoError:
            self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO, correlacao,
                                      usuario_id=usuario.id if isinstance(usuario, Usuario) else None,
                                      detalhe={"operacao": "cancelar_ordem"})
            raise
        inteiro_positivo(ordem_id, "Ordem")
        erro: SentinelError | None = None
        resultado: ResultadoCancelamento | None = None
        with transacao_ou_existente(self._conn):
            registro = self._ordens.obter(ordem_id)
            if registro is None or registro.investidor_id != usuario.id:  # mesma resposta: não revela se a ordem existe
                self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO, correlacao,
                                          usuario_id=usuario.id, detalhe={"operacao": "cancelar_ordem", "ordem_id": ordem_id})
                erro = AutorizacaoError("ordem inexistente ou de outro investidor")
            elif registro.status is StatusOrdem.CANCELADA:
                resultado = ResultadoCancelamento(ordem_id, registro.status, False, ja_cancelada=True)
            elif registro.status in _CANCELAVEIS:
                self._fila.enfileirar(ordem_id, TipoItemFila.CANCELAMENTO, self._relogio())
                self._auditoria.registrar(AcaoAuditoria.CANCELAMENTO_SOLICITADO, ResultadoAuditoria.SUCESSO,
                                          self._correlacao(ordem_id), usuario_id=usuario.id, detalhe={"ordem_id": ordem_id})
                resultado = ResultadoCancelamento(ordem_id, registro.status, True)
            else:
                self._auditoria.registrar(AcaoAuditoria.CANCELAMENTO_SOLICITADO, ResultadoAuditoria.FALHA,
                                          self._correlacao(ordem_id), usuario_id=usuario.id,
                                          detalhe={"ordem_id": ordem_id, "status": registro.status.value})
                erro = TransicaoInvalidaError(registro.status.value, StatusOrdem.CANCELADA.value)
        if erro is not None:  # levantado depois de confirmar a auditoria da tentativa
            raise erro
        return resultado  # type: ignore[return-value]

    # ================================================================== transmissão (UC09)
    def ordem_para_bolsa(self, registro: RegistroOrdem) -> OrdemBolsa:
        """Monta o que vai para a bolsa. O preço é o limite; na compra a mercado, o preço de referência da reserva."""
        if registro.tipo is TipoOrdem.LIMITE:
            preco = registro.preco_centavos
        elif registro.lado is LadoOrdem.COMPRA:
            preco = self._reserva(registro.id).valor_reservado // registro.quantidade
        else:
            cotacao = self._cotacoes.ultima(registro.ticker)
            if cotacao is None:
                raise ValidacaoError("Sem cotação para executar a venda a mercado.")
            preco = cotacao.preco_centavos
        return OrdemBolsa(registro.id, registro.ticker, registro.lado, registro.tipo, registro.quantidade, preco)  # type: ignore[arg-type]

    # ================================================================== resposta da bolsa (UC19)
    def aplicar_resposta(self, ordem_id: int, resposta: RespostaBolsa) -> RegistroOrdem:
        """Atualiza ordem, execuções, conta, posição e reserva conforme a resposta, numa só transação."""
        if not isinstance(resposta, RespostaBolsa) or resposta.ordem_id != ordem_id:
            raise ValidacaoError("Resposta da bolsa inválida.")
        with transacao_ou_existente(self._conn):
            registro = self._ordens.obter(ordem_id)
            if registro is None:
                raise ValidacaoError("Ordem inexistente.")
            if registro.status.eh_final:  # resposta repetida ou atrasada: ignorada (RN17)
                _log.info("resposta da bolsa ignorada ordem=%d status=%s", ordem_id, registro.status.value)
                return registro
            reserva = self._reserva(ordem_id)
            correlacao = reserva.correlacao_id
            agora = self._relogio()
            if registro.status is StatusOrdem.VALIDADA:
                registro = self._ordens.atualizar_status(ordem_id, StatusOrdem.ENVIADA, agora)
                self._auditar(AcaoAuditoria.ORDEM_ENVIADA, ResultadoAuditoria.SUCESSO, correlacao, registro,
                              {"protocolo": resposta.protocolo})
            if registro.status not in _CANCELAVEIS:
                raise ValidacaoError("Estado da ordem incompatível com a resposta da bolsa.")
            return self._aplicar(registro, reserva, resposta, correlacao, agora)

    def rejeitar_por_indisponibilidade(self, ordem_id: int) -> RegistroOrdem:
        """Política RECUSAR do modo seguro (RN14): a ordem que não pôde ser transmitida é rejeitada e a reserva volta."""
        with transacao_ou_existente(self._conn):
            registro = self._ordens.obter(ordem_id)
            if registro is None or registro.status is not StatusOrdem.VALIDADA:
                raise ValidacaoError("Só uma ordem validada e ainda não transmitida pode ser recusada assim.")
            reserva = self._reserva(ordem_id)
            registro = self._ordens.atualizar_status(ordem_id, StatusOrdem.REJEITADA, self._relogio())
            self._liberar_restante(registro, reserva)
            self._auditar(AcaoAuditoria.ORDEM_REJEITADA, ResultadoAuditoria.FALHA, reserva.correlacao_id, registro,
                          {"motivo": "CORRETORA_INDISPONIVEL"})
            self._notificador.enviar(registro.investidor_id, "FALHA_CORRETORA",
                                     "Ordem %d rejeitada: a corretora está indisponível. A reserva foi liberada." % ordem_id)
            return registro

    def registrar_falha_transmissao(self, ordem_id: int, tipo: TipoItemFila, notificar: bool) -> None:
        """Falha de integração depois das retentativas: auditoria e, se pedido, aviso ao investidor (RN13, RN18).
        A ordem e a carteira não mudam."""
        with transacao_ou_existente(self._conn):
            registro = self._ordens.obter(ordem_id)
            if registro is None:
                return
            correlacao = self._correlacao(ordem_id)
            self._auditar(AcaoAuditoria.FALHA_INTEGRACAO, ResultadoAuditoria.FALHA, correlacao, registro,
                          {"operacao": tipo.value, "status": registro.status.value})
            if notificar:
                if tipo is TipoItemFila.ENVIO:
                    texto = ("A corretora está indisponível. A ordem %d continua registrada, com a reserva mantida, "
                             "e será reenviada automaticamente." % ordem_id)
                else:
                    texto = ("A corretora está indisponível. O pedido de cancelamento da ordem %d será "
                             "reprocessado com prioridade." % ordem_id)
                self._notificador.enviar(registro.investidor_id, "FALHA_CORRETORA", texto)

    # ================================================================== passos internos
    def _aplicar(self, registro: RegistroOrdem, reserva: Reserva, resposta: RespostaBolsa, correlacao: str,
                 agora: datetime) -> RegistroOrdem:
        total = resposta.quantidade_executada
        if isinstance(total, bool) or not isinstance(total, int) or not 0 <= total <= registro.quantidade:
            raise ValidacaoError("Quantidade executada informada pela bolsa é inválida.")
        delta = max(0, total - registro.quantidade_executada)  # resposta antiga não "desexecuta" nada (RN17)
        total = registro.quantidade_executada + delta

        destino: StatusOrdem | None
        if resposta.status is StatusBolsa.ACEITA:
            destino = None
        elif resposta.status is StatusBolsa.REJEITADA:
            destino = StatusOrdem.REJEITADA
        elif resposta.status is StatusBolsa.CANCELADA:
            destino = StatusOrdem.CANCELADA
        else:  # EXECUTADA ou PARCIALMENTE_EXECUTADA
            destino = StatusOrdem.PARCIALMENTE_EXECUTADA
        if total == registro.quantidade and destino is not StatusOrdem.REJEITADA:
            destino = StatusOrdem.EXECUTADA
        if destino is StatusOrdem.REJEITADA and delta > 0:
            raise ValidacaoError("Bolsa rejeitou uma ordem que informa execução.")
        if destino is registro.status:
            if delta > 0:  # nova parcela sem mudança de estado: a tabela de ordens só grava junto com a transição
                raise ValidacaoError("Execução parcial adicional não suportada nesta versão.")
            return registro  # nada mudou (por exemplo, resposta repetida)

        if delta > 0:
            preco = resposta.preco_execucao_centavos
            inteiro_positivo(preco, "Preço de execução")
            self._liquidar(registro, delta, preco)  # type: ignore[arg-type]
        if destino is None:
            return registro
        registro = self._ordens.atualizar_status(registro.id, destino, agora, quantidade_executada=total)
        if destino.eh_final:
            self._liberar_restante(registro, self._reserva(registro.id))
        self._auditar_e_notificar(registro, destino, delta, resposta, correlacao)
        return registro

    def _liquidar(self, registro: RegistroOrdem, quantidade: int, preco: int) -> None:
        """Consome a reserva e move dinheiro e ativos (RN09). Valores em centavos."""
        valor = quantidade * preco
        conta = self._contas.obter(registro.investidor_id)
        if conta is None:
            raise ValidacaoError("Conta inexistente.")
        posicao = self._posicoes.obter(registro.investidor_id, registro.ticker)
        if registro.lado is LadoOrdem.COMPRA:
            conta.consumir_reserva(valor)
            self._reservas.consumir(registro.id, valor)
            posicao = posicao or Posicao(registro.investidor_id, registro.ticker)
            posicao.adicionar(quantidade, preco)
        else:
            if posicao is None:
                raise ValidacaoError("Posição inexistente para a venda executada.")
            posicao.consumir_reserva(quantidade)
            self._reservas.consumir(registro.id, quantidade)
            conta.creditar(valor)
        self._contas.salvar(conta)
        self._posicoes.salvar(posicao)
        self._execucoes.inserir(registro.id, quantidade, preco, self._relogio())

    def _liberar_restante(self, registro: RegistroOrdem, reserva: Reserva) -> None:
        restante = reserva.restante
        if restante <= 0:
            return
        if registro.lado is LadoOrdem.COMPRA:
            conta = self._contas.obter(registro.investidor_id)
            if conta is None:
                raise ValidacaoError("Conta inexistente.")
            conta.liberar(restante)
            self._contas.salvar(conta)
        else:
            posicao = self._posicoes.obter(registro.investidor_id, registro.ticker)
            if posicao is None:
                raise ValidacaoError("Posição inexistente.")
            posicao.liberar(restante)
            self._posicoes.salvar(posicao)
        self._reservas.liberar(registro.id, restante)

    def _auditar_e_notificar(self, registro: RegistroOrdem, destino: StatusOrdem, delta: int,
                             resposta: RespostaBolsa, correlacao: str) -> None:
        detalhe = {"protocolo": resposta.protocolo, "executada_agora": delta,
                   "executada_total": registro.quantidade_executada}
        if delta > 0:
            preco = formatar_reais(resposta.preco_execucao_centavos)  # type: ignore[arg-type]
            execucao = "%d %s a %s" % (delta, registro.ticker, preco)
        else:
            execucao = ""
        if destino is StatusOrdem.EXECUTADA:
            self._auditar(AcaoAuditoria.ORDEM_EXECUTADA, ResultadoAuditoria.SUCESSO, correlacao, registro, detalhe)
            texto = "Ordem %d executada (%s)." % (registro.id, execucao) if execucao else "Ordem %d executada." % registro.id
            self._notificador.enviar(registro.investidor_id, "ORDEM_EXECUTADA", texto)
        elif destino is StatusOrdem.PARCIALMENTE_EXECUTADA:
            self._auditar(AcaoAuditoria.ORDEM_EXECUTADA, ResultadoAuditoria.SUCESSO, correlacao, registro,
                          dict(detalhe, parcial=True))
            self._notificador.enviar(registro.investidor_id, "ORDEM_PARCIALMENTE_EXECUTADA",
                                     "Ordem %d parcialmente executada (%s); restam %d." % (
                                         registro.id, execucao, registro.quantidade_restante))
        elif destino is StatusOrdem.REJEITADA:
            self._auditar(AcaoAuditoria.ORDEM_REJEITADA, ResultadoAuditoria.FALHA, correlacao, registro,
                          dict(detalhe, motivo="CORRETORA"))
            self._notificador.enviar(registro.investidor_id, "ORDEM_REJEITADA",
                                     "Ordem %d rejeitada pela corretora. A reserva foi liberada." % registro.id)
        elif destino is StatusOrdem.CANCELADA:
            self._auditar(AcaoAuditoria.ORDEM_CANCELADA, ResultadoAuditoria.SUCESSO, correlacao, registro, detalhe)
            texto = "Ordem %d cancelada. Executado: %d de %d; a reserva restante foi liberada." % (
                registro.id, registro.quantidade_executada, registro.quantidade)
            self._notificador.enviar(registro.investidor_id, "ORDEM_CANCELADA", texto)

    def _reserva(self, ordem_id: int) -> Reserva:
        reserva = self._reservas.obter(ordem_id)
        if reserva is None:
            raise ValidacaoError("Ordem sem reserva registrada.")
        return reserva

    def _correlacao(self, ordem_id: int) -> str:
        reserva = self._reservas.obter(ordem_id)
        return reserva.correlacao_id if reserva is not None else novo_id_correlacao()

    def _auditar(self, acao: AcaoAuditoria, resultado: ResultadoAuditoria, correlacao: str,
                 registro: RegistroOrdem, extra: dict) -> None:
        detalhe = {"ordem_id": registro.id, "status": registro.status.value}
        detalhe.update(extra)
        self._auditoria.registrar(acao, resultado, correlacao, usuario_id=None, detalhe=detalhe)  # evento do sistema
