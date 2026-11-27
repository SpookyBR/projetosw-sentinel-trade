"""Transmissão, execução, rejeição pela corretora e cancelamento de ordens (UC09, UC19, UC10).

Depois de `OrdemService.criar` (ordem VALIDADA), este serviço leva a ordem até o fim do ciclo de vida e cuida
das reservas (RN09):
  - transmitir: VALIDADA para ENVIADA;
  - processar_execucao: execução total ou parcial informada pela corretora; o saldo ou a posição reservados
    são consumidos e o resultado vai para a carteira;
  - processar_rejeicao: a corretora recusou; a reserva restante volta a ficar disponível;
  - cancelar: o investidor desiste; a reserva restante volta a ficar disponível.

Regras de projeto:
  * Nenhuma chamada à corretora acontece dentro de uma transação: o banco não fica travado esperando a rede.
    Cada operação lê o estado, chama a corretora e depois grava, relendo o estado antes de aplicar.
  * Respostas repetidas ou fora de hora da corretora são ignoradas e auditadas, nunca aplicadas duas vezes
    (RN16, RN17). Indisponibilidade da corretora não apaga a ordem nem mexe na carteira (RN18).
  * Todo evento gera auditoria; execução, rejeição e cancelamento geram notificação (RN13).
Retentativas com espera crescente e a fila de reprocessamento (RNF10, RNF12) ficam fora deste serviço.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable

from sentinel.dominio.conta import Conta
from sentinel.dominio.excecoes import AutorizacaoError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.ordem import LadoOrdem, TipoOrdem
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import inteiro_positivo, texto_nao_vazio
from sentinel.servicos.portas import (
    Auditoria, Corretora, CorretoraIndisponivelError, CorretoraOrdemFinalizadaError, Notificador, OrdemPersistida,
    RepositorioContas, RepositorioOrdens, RepositorioPosicoes, Relogio, UnidadeDeTrabalho,
)


@dataclass(frozen=True)
class ResultadoTransmissao:
    ordem_id: int
    status: StatusOrdem
    enviada: bool  # True quando a corretora aceitou a ordem
    ja_enviada: bool  # True quando a ordem já tinha sido enviada antes (nada foi reenviado)
    correlacao_id: str
    mensagem: str | None = None


@dataclass(frozen=True)
class ResultadoProcessamento:
    """Resultado de uma execução ou rejeição informada pela corretora."""

    ordem_id: int
    status: StatusOrdem
    aplicada: bool
    duplicada: bool  # resposta já recebida antes (RN17)
    correlacao_id: str
    motivo_ignorada: str | None = None


@dataclass(frozen=True)
class ResultadoCancelamento:
    ordem_id: int
    status: StatusOrdem
    cancelada: bool
    ja_cancelada: bool  # a ordem já estava cancelada; nada mudou
    pendente: bool  # a corretora não respondeu; a ordem segue como estava
    correlacao_id: str
    mensagem: str | None = None


def _nova_correlacao() -> str:
    return uuid.uuid4().hex


def _reais(centavos: int) -> str:
    return "R$ %d,%02d" % divmod(centavos, 100)


def _concluir(saida):
    """Os erros que precisam de auditoria confirmada são devolvidos pela transação e levantados só depois dela."""
    if isinstance(saida, Exception):
        raise saida
    return saida


class ExecucaoService:
    def __init__(
        self,
        *,
        ordens: RepositorioOrdens,
        contas: RepositorioContas,
        posicoes: RepositorioPosicoes,
        corretora: Corretora,
        auditoria: Auditoria,
        notificador: Notificador,
        unidade_de_trabalho: Callable[[], UnidadeDeTrabalho],
        relogio: Relogio,
        gerar_correlacao: Callable[[], str] = _nova_correlacao,
    ) -> None:
        self.__ordens = ordens
        self.__contas = contas
        self.__posicoes = posicoes
        self.__corretora = corretora
        self.__auditoria = auditoria
        self.__notificador = notificador
        self.__uow = unidade_de_trabalho
        self.__relogio = relogio
        self.__gerar_correlacao = gerar_correlacao

    # ================================================================== transmitir (UC09)
    def transmitir(self, ordem_id: int) -> ResultadoTransmissao:
        correlacao = self.__gerar_correlacao()
        with self.__uow():
            saida = self._preparar_transmissao(ordem_id, correlacao)
        if not isinstance(saida, OrdemPersistida):
            return _concluir(saida)
        ordem = saida

        try:
            self.__corretora.enviar(ordem)
        except CorretoraIndisponivelError as erro:
            with self.__uow():  # RN18: a ordem continua VALIDADA e com a reserva; nada é apagado
                self._auditar(ordem.investidor_id, "ORDEM_TRANSMITIR", "FALHA_CORRETORA", correlacao, erro.detalhe)
            return ResultadoTransmissao(ordem.id, ordem.status, False, False, correlacao, erro.mensagem_usuario)

        corrigir = False
        with self.__uow():
            atual = self._obter(ordem.id)
            if atual.status is StatusOrdem.VALIDADA:
                self.__ordens.atualizar_status(ordem.id, StatusOrdem.ENVIADA, self.__relogio.agora())
                self._auditar(ordem.investidor_id, "ORDEM_ENVIADA", "OK", correlacao, "ordem_id=%d" % ordem.id)
                status = StatusOrdem.ENVIADA
            else:  # a corretora já respondeu enquanto gravávamos; vale o estado mais recente
                status = atual.status
                if status is StatusOrdem.CANCELADA:  # cancelada enquanto enviávamos: a corretora precisa saber
                    self._auditar(ordem.investidor_id, "ORDEM_TRANSMITIR", "ENVIADA_APOS_CANCELAMENTO", correlacao,
                                  "ordem_id=%d" % ordem.id)
                    corrigir = True
        if corrigir:
            try:
                self.__corretora.cancelar(ordem.id)
            except (CorretoraIndisponivelError, CorretoraOrdemFinalizadaError) as erro:
                with self.__uow():
                    self._auditar(ordem.investidor_id, "ORDEM_CANCELAR", "FALHA_CORRETORA", correlacao, erro.detalhe)
        return ResultadoTransmissao(ordem.id, status, True, False, correlacao)

    def _preparar_transmissao(self, ordem_id, correlacao):
        ordem = self._obter(ordem_id)
        if ordem.status in (StatusOrdem.ENVIADA, StatusOrdem.PARCIALMENTE_EXECUTADA, StatusOrdem.EXECUTADA):
            self._auditar(ordem.investidor_id, "ORDEM_TRANSMITIR", "REENVIO_IGNORADO", correlacao, "ordem_id=%d" % ordem.id)
            return ResultadoTransmissao(ordem.id, ordem.status, False, True, correlacao)
        if ordem.status is not StatusOrdem.VALIDADA:
            self._auditar(ordem.investidor_id, "ORDEM_TRANSMITIR", "RECUSADA_ESTADO_" + ordem.status.value,
                          correlacao, "ordem_id=%d" % ordem.id)
            return TransicaoInvalidaError(ordem.status.value, StatusOrdem.ENVIADA.value)
        return ordem

    # ================================================================== execução (UC19)
    def processar_execucao(self, ordem_id: int, *, id_externo: str, quantidade: int,
                           preco_centavos: int) -> ResultadoProcessamento:
        id_externo = texto_nao_vazio(id_externo, "Identificador da execução", 64)
        quantidade = inteiro_positivo(quantidade, "Quantidade executada")
        preco_centavos = inteiro_positivo(preco_centavos, "Preço de execução")
        correlacao = self.__gerar_correlacao()
        agora = self.__relogio.agora()

        with self.__uow():
            ordem = self._obter(ordem_id)
            if self.__ordens.execucao_registrada(ordem.id, id_externo):  # RN17
                self._auditar(ordem.investidor_id, "EXECUCAO_RECEBIDA", "DUPLICADA_IGNORADA", correlacao,
                              "ordem_id=%d id_externo=%s" % (ordem.id, id_externo))
                return ResultadoProcessamento(ordem.id, ordem.status, False, True, correlacao)

            motivo = self._motivo_para_ignorar(ordem, quantidade, preco_centavos)
            if motivo:
                self._auditar(ordem.investidor_id, "EXECUCAO_RECEBIDA", motivo, correlacao,
                              "ordem_id=%d id_externo=%s quantidade=%d preco=%d" % (
                                  ordem.id, id_externo, quantidade, preco_centavos))
                return ResultadoProcessamento(ordem.id, ordem.status, False, False, correlacao, motivo)

            self._aplicar_na_carteira(ordem, quantidade, preco_centavos)
            self.__ordens.registrar_execucao(ordem.id, id_externo, quantidade, preco_centavos, agora)
            total = ordem.quantidade_executada + quantidade == ordem.quantidade
            novo = StatusOrdem.EXECUTADA if total else StatusOrdem.PARCIALMENTE_EXECUTADA
            if novo is not ordem.status:  # parcial seguida de parcial continua no mesmo estado
                self.__ordens.atualizar_status(ordem.id, novo, agora)
            self._auditar(ordem.investidor_id, "ORDEM_EXECUTADA", "TOTAL" if total else "PARCIAL", correlacao,
                          "ordem_id=%d id_externo=%s quantidade=%d preco=%d" % (
                              ordem.id, id_externo, quantidade, preco_centavos))
            self.__notificador.enviar(
                ordem.investidor_id, "ORDEM_EXECUTADA",
                "Ordem %d %s: %d de %s a %s." % (
                    ordem.id, "executada" if total else "executada parcialmente", quantidade, ordem.ticker,
                    _reais(preco_centavos)))
            return ResultadoProcessamento(ordem.id, novo, True, False, correlacao)

    @staticmethod
    def _motivo_para_ignorar(ordem: OrdemPersistida, quantidade: int, preco: int) -> str | None:
        if ordem.status not in (StatusOrdem.ENVIADA, StatusOrdem.PARCIALMENTE_EXECUTADA):
            return "ESTADO_" + ordem.status.value  # RN16: estado final não volta atrás
        if quantidade > ordem.quantidade_restante:
            return "QUANTIDADE_ACIMA_DO_RESTANTE"
        if ordem.lado is LadoOrdem.COMPRA:
            if ordem.preco_reserva_centavos is None:
                raise ValidacaoError("Reserva da ordem inconsistente.")
            if preco > ordem.preco_reserva_centavos:
                return "PRECO_ACIMA_DO_RESERVADO"
        elif ordem.tipo is TipoOrdem.LIMITE and preco < ordem.preco_centavos:
            return "PRECO_ABAIXO_DO_LIMITE"
        return None

    def _aplicar_na_carteira(self, ordem: OrdemPersistida, quantidade: int, preco: int) -> None:
        if ordem.lado is LadoOrdem.COMPRA:
            conta = self._conta(ordem.investidor_id)
            reservado, custo = quantidade * ordem.preco_reserva_centavos, quantidade * preco
            conta.consumir_reserva(reservado)
            if reservado > custo:  # executou a preço melhor que o reservado: a diferença volta ao saldo
                conta.creditar(reservado - custo)
            self.__contas.salvar(conta)
            posicao = self.__posicoes.obter(ordem.investidor_id, ordem.ticker) or Posicao(ordem.investidor_id, ordem.ticker)
            posicao.adicionar(quantidade, preco)
            self.__posicoes.salvar(posicao)
        else:
            posicao = self._posicao(ordem)
            posicao.consumir_reserva(quantidade)
            self.__posicoes.salvar(posicao)
            conta = self._conta(ordem.investidor_id)
            conta.creditar(quantidade * preco)
            self.__contas.salvar(conta)

    # ================================================================== rejeição pela corretora
    def processar_rejeicao(self, ordem_id: int, *, motivo: str = "") -> ResultadoProcessamento:
        correlacao = self.__gerar_correlacao()
        agora = self.__relogio.agora()
        detalhe_externo = (motivo if isinstance(motivo, str) else "")[:200]  # texto de fora: só vai para o log

        with self.__uow():
            ordem = self._obter(ordem_id)
            if ordem.status is StatusOrdem.REJEITADA:  # RN17
                self._auditar(ordem.investidor_id, "REJEICAO_RECEBIDA", "DUPLICADA_IGNORADA", correlacao,
                              "ordem_id=%d" % ordem.id)
                return ResultadoProcessamento(ordem.id, ordem.status, False, True, correlacao)
            if not ordem.status.pode_ir_para(StatusOrdem.REJEITADA):
                motivo_ignorada = "ESTADO_" + ordem.status.value
                self._auditar(ordem.investidor_id, "REJEICAO_RECEBIDA", motivo_ignorada, correlacao,
                              "ordem_id=%d" % ordem.id)
                return ResultadoProcessamento(ordem.id, ordem.status, False, False, correlacao, motivo_ignorada)

            self._liberar_reserva(ordem)
            self.__ordens.atualizar_status(ordem.id, StatusOrdem.REJEITADA, agora)
            self._auditar(ordem.investidor_id, "ORDEM_REJEITADA", "CORRETORA", correlacao,
                          "ordem_id=%d motivo_externo=%s" % (ordem.id, detalhe_externo))
            self.__notificador.enviar(ordem.investidor_id, "ORDEM_REJEITADA",
                                      "Ordem %d rejeitada pela corretora." % ordem.id)
            return ResultadoProcessamento(ordem.id, StatusOrdem.REJEITADA, True, False, correlacao)

    # ================================================================== cancelamento (UC10)
    def cancelar(self, usuario: Usuario, ordem_id: int) -> ResultadoCancelamento:
        correlacao = self.__gerar_correlacao()
        try:
            usuario.exigir_permissao(Permissao.CANCELAR_ORDEM)
        except AutorizacaoError:
            self._auditar_isolado(usuario.id, "ORDEM_CANCELAR", "NEGADO", correlacao)
            raise

        with self.__uow():
            saida = self._preparar_cancelamento(usuario, ordem_id, correlacao)
        if not isinstance(saida, OrdemPersistida):
            return _concluir(saida)
        ordem = saida

        if ordem.status is StatusOrdem.VALIDADA:  # nunca foi enviada: não há o que cancelar na corretora
            with self.__uow():
                saida = self._finalizar_cancelamento(usuario, ordem.id, correlacao)
            return _concluir(saida)

        try:
            self.__corretora.cancelar(ordem.id)
        except CorretoraIndisponivelError as erro:
            with self.__uow():  # a ordem fica como estava; o cancelamento é refeito depois (RN14)
                self._auditar(usuario.id, "ORDEM_CANCELAR", "FALHA_CORRETORA", correlacao, erro.detalhe)
            return ResultadoCancelamento(ordem.id, ordem.status, False, False, True, correlacao, erro.mensagem_usuario)
        except CorretoraOrdemFinalizadaError as erro:
            with self.__uow():  # a execução ainda vai chegar por processar_execucao
                self._auditar(usuario.id, "ORDEM_CANCELAR", "RECUSADA_PELA_CORRETORA", correlacao, erro.detalhe)
            raise TransicaoInvalidaError(ordem.status.value, StatusOrdem.CANCELADA.value) from None

        with self.__uow():
            saida = self._finalizar_cancelamento(usuario, ordem.id, correlacao)
        return _concluir(saida)

    def _preparar_cancelamento(self, usuario, ordem_id, correlacao):
        ordem = self.__ordens.obter(ordem_id) if isinstance(ordem_id, int) and not isinstance(ordem_id, bool) else None
        if ordem is None or ordem.investidor_id != usuario.id:  # RN15; a mesma resposta evita revelar ordens alheias
            self._auditar(usuario.id, "ORDEM_CANCELAR", "NEGADO", correlacao, "ordem_id=%s" % ordem_id)
            return AutorizacaoError("ordem inexistente ou de outro investidor")
        if ordem.status is StatusOrdem.CANCELADA:  # repetir o pedido não tem efeito novo
            self._auditar(usuario.id, "ORDEM_CANCELAR", "REENVIO_IGNORADO", correlacao, "ordem_id=%d" % ordem.id)
            return ResultadoCancelamento(ordem.id, ordem.status, False, True, False, correlacao)
        if not ordem.status.pode_ir_para(StatusOrdem.CANCELADA):  # RN10, RN16
            self._auditar(usuario.id, "ORDEM_CANCELAR", "RECUSADA_ESTADO_" + ordem.status.value, correlacao,
                          "ordem_id=%d" % ordem.id)
            return TransicaoInvalidaError(ordem.status.value, StatusOrdem.CANCELADA.value)
        return ordem

    def _finalizar_cancelamento(self, usuario, ordem_id, correlacao):
        agora = self.__relogio.agora()
        ordem = self._obter(ordem_id)  # relê: pode ter havido execução enquanto a corretora respondia
        if ordem.status is StatusOrdem.CANCELADA:
            return ResultadoCancelamento(ordem.id, ordem.status, False, True, False, correlacao)
        if not ordem.status.pode_ir_para(StatusOrdem.CANCELADA):
            self._auditar(usuario.id, "ORDEM_CANCELAR", "RECUSADA_ESTADO_" + ordem.status.value, correlacao,
                          "ordem_id=%d" % ordem.id)
            return TransicaoInvalidaError(ordem.status.value, StatusOrdem.CANCELADA.value)
        self._liberar_reserva(ordem)  # só o que ainda não foi executado
        self.__ordens.atualizar_status(ordem.id, StatusOrdem.CANCELADA, agora)
        self._auditar(usuario.id, "ORDEM_CANCELADA", "OK", correlacao,
                      "ordem_id=%d restante=%d" % (ordem.id, ordem.quantidade_restante))
        self.__notificador.enviar(usuario.id, "ORDEM_CANCELADA", "Ordem %d cancelada." % ordem.id)
        return ResultadoCancelamento(ordem.id, StatusOrdem.CANCELADA, True, False, False, correlacao)

    # ================================================================== apoio
    def _liberar_reserva(self, ordem: OrdemPersistida) -> None:
        """Devolve ao saldo (compra) ou à quantidade disponível (venda) o que ainda estava reservado (RN09)."""
        restante = ordem.quantidade_restante
        if restante <= 0:
            return
        if ordem.lado is LadoOrdem.COMPRA:
            if ordem.preco_reserva_centavos is None:
                raise ValidacaoError("Reserva da ordem inconsistente.")
            conta = self._conta(ordem.investidor_id)
            conta.liberar(restante * ordem.preco_reserva_centavos)
            self.__contas.salvar(conta)
        else:
            posicao = self._posicao(ordem)
            posicao.liberar(restante)
            self.__posicoes.salvar(posicao)

    def _obter(self, ordem_id) -> OrdemPersistida:
        ordem = self.__ordens.obter(ordem_id) if isinstance(ordem_id, int) and not isinstance(ordem_id, bool) else None
        if ordem is None:
            raise ValidacaoError("Ordem não encontrada.")
        return ordem

    def _conta(self, investidor_id: int) -> Conta:
        conta = self.__contas.obter(investidor_id)
        if conta is None:
            raise ValidacaoError("Conta não encontrada.")
        return conta

    def _posicao(self, ordem: OrdemPersistida) -> Posicao:
        posicao = self.__posicoes.obter(ordem.investidor_id, ordem.ticker)
        if posicao is None:
            raise ValidacaoError("Posição não encontrada.")
        return posicao

    def _auditar(self, usuario_id, acao, resultado, correlacao, detalhe="") -> None:
        self.__auditoria.registrar(
            usuario_id=usuario_id, acao=acao, resultado=resultado, correlacao_id=correlacao, detalhe=detalhe)

    def _auditar_isolado(self, usuario_id, acao, resultado, correlacao) -> None:
        with self.__uow():
            self._auditar(usuario_id, acao, resultado, correlacao)
