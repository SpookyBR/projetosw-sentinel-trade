"""Criação de ordens de compra e de venda (UC05, UC06): idempotência, validação e reservas.

Fluxo de `criar`:
  1. confere a permissão (RN15);
  2. monta a ordem, o que valida os dados de entrada (RN05);
  3. dentro de uma transação: reconhece reenvio pela chave (RN08), grava a ordem como CRIADA,
     valida (UC07), reserva saldo ou quantidade (RN09) e leva a ordem a VALIDADA ou REJEITADA.

Uma rejeição por regra de negócio NÃO é exceção: a ordem REJEITADA é gravada, auditada e notificada, e o
resultado informa o motivo. Só dados inválidos, falta de permissão e conflito de chave viram exceção.
A transmissão à corretora (VALIDADA para ENVIADA), a execução e o cancelamento ficam em outro serviço.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Protocol

from sentinel.dominio.excecoes import (
    AutorizacaoError, PosicaoInsuficienteError, SaldoInsuficienteError, SentinelError, ValidacaoError,
)
from sentinel.dominio.ordem import LadoOrdem, Ordem, OrdemCompra, OrdemVenda
from sentinel.dominio.rejeicao import MotivoRejeicao, OrdemRejeitadaError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import converter_enum
from sentinel.servicos.portas import (
    Auditoria, Notificador, OrdemPersistida, ProvedorCotacoes, RepositorioAtivos, RepositorioContas,
    RepositorioLimites, RepositorioOrdens, RepositorioPosicoes, Relogio, UnidadeDeTrabalho,
)
from sentinel.servicos.validador_ordem import ValidadorOrdem


class ConflitoIdempotenciaError(SentinelError):
    """A chave de idempotência já pertence a uma ordem diferente desta."""

    codigo = "CONFLITO_IDEMPOTENCIA"
    mensagem_usuario = "Esta chave de idempotência já foi usada em outra ordem."


@dataclass(frozen=True)
class ResultadoCriacao:
    ordem_id: int
    status: StatusOrdem
    duplicada: bool  # True quando a chave já existia e a ordem original foi devolvida (RN08)
    correlacao_id: str  # liga ordem, auditoria e notificação (RNF19)
    motivo: MotivoRejeicao | None = None
    mensagem: str | None = None  # texto seguro para exibir ao usuário quando houve rejeição


class FilaOrdens(Protocol):
    """Recebe a ordem validada para transmissão assíncrona, na mesma transação da validação."""

    def enfileirar_envio(self, ordem_id: int, reserva: int, correlacao_id: str, agora: datetime) -> None: ...


def _nova_correlacao() -> str:
    return uuid.uuid4().hex


class OrdemService:
    def __init__(
        self,
        *,
        ordens: RepositorioOrdens,
        contas: RepositorioContas,
        posicoes: RepositorioPosicoes,
        limites: RepositorioLimites,
        ativos: RepositorioAtivos,
        cotacoes: ProvedorCotacoes,
        validador: ValidadorOrdem,
        auditoria: Auditoria,
        notificador: Notificador,
        unidade_de_trabalho: Callable[[], UnidadeDeTrabalho],
        relogio: Relogio,
        gerar_correlacao: Callable[[], str] = _nova_correlacao,
        fila: FilaOrdens | None = None,
    ) -> None:
        self.__ordens = ordens
        self.__contas = contas
        self.__posicoes = posicoes
        self.__limites = limites
        self.__ativos = ativos
        self.__cotacoes = cotacoes
        self.__validador = validador
        self.__auditoria = auditoria
        self.__notificador = notificador
        self.__uow = unidade_de_trabalho
        self.__relogio = relogio
        self.__gerar_correlacao = gerar_correlacao
        self.__fila = fila

    # ------------------------------------------------------------------ API
    def criar(
        self,
        usuario: Usuario,
        *,
        lado: LadoOrdem | str,
        ticker: str,
        quantidade: int,
        tipo: str,
        chave_idempotencia: str,
        preco_centavos: int | None = None,
    ) -> ResultadoCriacao:
        correlacao = self.__gerar_correlacao()
        agora = self.__relogio.agora()

        try:
            usuario.exigir_permissao(Permissao.ENVIAR_ORDEM)
        except AutorizacaoError:
            self._auditar_isolado(usuario.id, "ORDEM_CRIAR", "NEGADO", correlacao)
            raise

        try:
            ordem = self._montar_ordem(usuario, lado, ticker, quantidade, tipo, chave_idempotencia, preco_centavos)
        except ValidacaoError:
            self._auditar_isolado(usuario.id, "ORDEM_CRIAR", "DADOS_INVALIDOS", correlacao)
            raise

        with self.__uow():
            saida = self._criar_na_transacao(usuario, ordem, correlacao, agora)
        if isinstance(saida, Exception):  # o conflito só é levantado depois de confirmar a auditoria dele
            raise saida
        return saida

    # ------------------------------------------------------------------ passos internos
    @staticmethod
    def _montar_ordem(usuario, lado, ticker, quantidade, tipo, chave, preco) -> Ordem:
        classe = OrdemCompra if converter_enum(LadoOrdem, lado, "Lado da ordem") is LadoOrdem.COMPRA else OrdemVenda
        return classe(usuario.id, ticker, quantidade, tipo, chave, preco_centavos=preco)

    def _criar_na_transacao(self, usuario, ordem, correlacao, agora) -> ResultadoCriacao | ConflitoIdempotenciaError:
        existente = self.__ordens.buscar_por_chave(usuario.id, ordem.chave_idempotencia)
        if existente is not None:
            return self._tratar_reenvio(usuario, ordem, existente, correlacao)

        # lido antes de inserir, para a própria ordem não contar duas vezes no limite diário (a transação já está aberta)
        acumulado_dia = self.__ordens.acumulado_do_dia(usuario.id, agora)
        ordem_id = self.__ordens.inserir(ordem, agora)
        self._auditar(usuario.id, "ORDEM_CRIADA", "OK", correlacao, self._resumo(ordem, ordem_id))

        try:
            ativo = self.__ativos.obter(ordem.ticker)
            if ativo is None:
                raise OrdemRejeitadaError(MotivoRejeicao.ATIVO_INDISPONIVEL, "ativo inexistente")
            cotacao = self.__cotacoes.ultima(ordem.ticker)
            if cotacao is None:
                raise OrdemRejeitadaError(MotivoRejeicao.COTACAO_OBSOLETA, "sem cotação disponível")
            limite = self.__limites.obter(usuario.id)
            if limite is None:
                raise OrdemRejeitadaError(MotivoRejeicao.LIMITE_EXCEDIDO, "investidor sem limite de risco definido")
            conta = self.__contas.obter(usuario.id)
            if conta is None:
                raise OrdemRejeitadaError(MotivoRejeicao.SALDO_INSUFICIENTE, "investidor sem conta")
            posicao = self.__posicoes.obter(usuario.id, ordem.ticker)

            resultado = self.__validador.validar(
                ordem, ativo=ativo, conta=conta, posicao=posicao, limite=limite, cotacao=cotacao,
                acumulado_dia_centavos=acumulado_dia, agora=agora)
            self._reservar(ordem, conta, posicao, resultado.reserva)  # RN09
            if ordem.lado is LadoOrdem.COMPRA:  # a liberação e a execução precisam saber a que preço se reservou
                preco_reserva = ordem.preco_centavos if ordem.preco_centavos is not None \
                    else resultado.preco_referencia_centavos
                self.__ordens.registrar_preco_reserva(ordem_id, preco_reserva)
        except OrdemRejeitadaError as erro:
            return self._rejeitar(usuario, ordem, ordem_id, erro, correlacao, agora)

        ordem.transicionar(StatusOrdem.VALIDADA)
        self.__ordens.atualizar_status(ordem_id, ordem.status, agora)
        if self.__fila is not None:  # grava a reserva e coloca a ordem na fila de envio, na mesma transação
            self.__fila.enfileirar_envio(ordem_id, resultado.reserva, correlacao, agora)
        self._auditar(usuario.id, "ORDEM_VALIDADA", "OK", correlacao, "reserva=%d" % resultado.reserva)
        return ResultadoCriacao(ordem_id, ordem.status, False, correlacao)

    def _reservar(self, ordem, conta, posicao, reserva) -> None:
        """Separa o saldo (compra) ou a quantidade (venda). Se o dado mudou desde a validação, rejeita."""
        try:
            if ordem.lado is LadoOrdem.COMPRA:
                conta.reservar(reserva)
                self.__contas.salvar(conta)
            else:
                if posicao is None:
                    raise PosicaoInsuficienteError("sem posição")
                posicao.reservar(reserva)
                self.__posicoes.salvar(posicao)
        except SaldoInsuficienteError as erro:
            raise OrdemRejeitadaError(MotivoRejeicao.SALDO_INSUFICIENTE, erro.detalhe) from None
        except PosicaoInsuficienteError as erro:
            raise OrdemRejeitadaError(MotivoRejeicao.POSICAO_INSUFICIENTE, erro.detalhe) from None

    def _rejeitar(self, usuario, ordem, ordem_id, erro, correlacao, agora) -> ResultadoCriacao:
        ordem.transicionar(StatusOrdem.REJEITADA)
        self.__ordens.atualizar_status(ordem_id, ordem.status, agora)
        self._auditar(usuario.id, "ORDEM_REJEITADA", erro.motivo.value, correlacao, erro.detalhe)
        self.__notificador.enviar(
            usuario.id, "ORDEM_REJEITADA", "Ordem %d rejeitada. %s" % (ordem_id, erro.mensagem_usuario))  # RN13
        return ResultadoCriacao(ordem_id, ordem.status, False, correlacao, erro.motivo, erro.mensagem_usuario)

    def _tratar_reenvio(self, usuario, ordem, existente: OrdemPersistida, correlacao):
        """RN08: a mesma chave devolve a ordem original. Se o conteúdo for diferente, é conflito."""
        mesma = (existente.ticker, existente.lado, existente.tipo, existente.quantidade, existente.preco_centavos) == \
                (ordem.ticker, ordem.lado, ordem.tipo, ordem.quantidade, ordem.preco_centavos)
        if not mesma:
            self._auditar(usuario.id, "ORDEM_CRIAR", "CONFLITO_IDEMPOTENCIA", correlacao, "ordem_id=%d" % existente.id)
            return ConflitoIdempotenciaError("chave já usada na ordem %d com outro conteúdo" % existente.id)
        self._auditar(usuario.id, "ORDEM_CRIAR", "REENVIO_IGNORADO", correlacao, "ordem_id=%d" % existente.id)
        return ResultadoCriacao(existente.id, existente.status, True, correlacao)

    # ------------------------------------------------------------------ auditoria
    def _auditar(self, usuario_id, acao, resultado, correlacao, detalhe="") -> None:
        self.__auditoria.registrar(
            usuario_id=usuario_id, acao=acao, resultado=resultado, correlacao_id=correlacao, detalhe=detalhe)

    def _auditar_isolado(self, usuario_id, acao, resultado, correlacao) -> None:
        """Audita uma tentativa que não chegou a gravar ordem, na própria transação."""
        with self.__uow():
            self._auditar(usuario_id, acao, resultado, correlacao)

    @staticmethod
    def _resumo(ordem: Ordem, ordem_id: int) -> str:
        # Sem a chave de idempotência nem dados pessoais: só o necessário para reconstruir o fluxo.
        return "ordem_id=%d lado=%s ticker=%s quantidade=%d tipo=%s" % (
            ordem_id, ordem.lado.value, ordem.ticker, ordem.quantidade, ordem.tipo.value)
