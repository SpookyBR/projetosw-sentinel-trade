"""Validação de uma ordem antes da transmissão à corretora (RF07, UC07 e UC08).

O validador só decide: não altera a ordem, a conta nem a posição. Reservar o saldo (RN09) e levar a
ordem a VALIDADA ou REJEITADA é trabalho do serviço de ordens.

Ordem das verificações: ativo, mercado aberto, cotação, faixa de preço, limites de risco, saldo ou posição.
A primeira que falha rejeita a ordem. Taxas de corretagem ainda não são modeladas (valem zero).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.conta import Conta
from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import AutorizacaoError, LimiteRiscoError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import LadoOrdem, Ordem, TipoOrdem
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.rejeicao import MotivoRejeicao, OrdemRejeitadaError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.servicos.calendario_pregao import CalendarioPregao
from sentinel.servicos.risco_service import RiscoService

IDADE_MAXIMA_COTACAO = timedelta(seconds=10)  # RN07 (referência)
FAIXA_PRECO_PERCENTUAL = 10  # RN06 (referência): ±10% do último preço


@dataclass(frozen=True)
class ResultadoValidacao:
    valor_operacao_centavos: int
    reserva: int  # centavos (compra) ou quantidade de ativos (venda), conforme RN09
    preco_referencia_centavos: int


class ValidadorOrdem:
    def __init__(
        self,
        calendario: CalendarioPregao,
        risco: RiscoService,
        *,
        idade_maxima_cotacao: timedelta = IDADE_MAXIMA_COTACAO,
        faixa_preco_percentual: int = FAIXA_PRECO_PERCENTUAL,
    ) -> None:
        if idade_maxima_cotacao <= timedelta(0):
            raise ValidacaoError("A idade máxima da cotação deve ser positiva.")
        if isinstance(faixa_preco_percentual, bool) or not isinstance(faixa_preco_percentual, int) \
                or faixa_preco_percentual <= 0:
            raise ValidacaoError("A faixa de preço deve ser um percentual inteiro positivo.")
        self.__calendario = calendario
        self.__risco = risco
        self.__idade_maxima = idade_maxima_cotacao
        self.__faixa = faixa_preco_percentual

    def validar(
        self,
        ordem: Ordem,
        *,
        ativo: Ativo,
        conta: Conta,
        posicao: Posicao | None,
        limite: LimiteRisco,
        cotacao: Cotacao,
        acumulado_dia_centavos: int,
        agora: datetime,
    ) -> ResultadoValidacao:
        """Devolve o resultado se a ordem é válida; senão levanta OrdemRejeitadaError com o motivo."""
        if ordem.status is not StatusOrdem.CRIADA:
            raise TransicaoInvalidaError(ordem.status.value, StatusOrdem.VALIDADA.value)
        self._conferir_consistencia(ordem, ativo, conta, posicao, limite, cotacao)

        # RN05: ativo habilitado para negociação
        if not ativo.habilitado:
            raise OrdemRejeitadaError(MotivoRejeicao.ATIVO_INDISPONIVEL, "ticker=%s" % ativo.ticker)

        # RN04: mercado aberto
        if not self.__calendario.esta_aberto(agora):
            raise OrdemRejeitadaError(MotivoRejeicao.MERCADO_FECHADO)

        # RN06 e RN07: cotação e faixa de preço
        idade = agora - cotacao.horario
        if idade < timedelta(0):
            raise ValidacaoError("Cotação inválida.")
        if ordem.tipo is TipoOrdem.MERCADO and idade > self.__idade_maxima:
            raise OrdemRejeitadaError(MotivoRejeicao.COTACAO_OBSOLETA, "idade_s=%d" % idade.total_seconds())
        if ordem.tipo is TipoOrdem.LIMITE:
            ref = cotacao.preco_centavos
            if abs(ordem.preco_centavos - ref) * 100 > ref * self.__faixa:
                raise OrdemRejeitadaError(
                    MotivoRejeicao.PRECO_FORA_DA_FAIXA, "preco=%d referencia=%d" % (ordem.preco_centavos, ref))

        # RN03: limites de risco
        try:
            valor = self.__risco.verificar_limites(ordem, limite, acumulado_dia_centavos, cotacao.preco_centavos)
        except LimiteRiscoError as erro:
            raise OrdemRejeitadaError(MotivoRejeicao.LIMITE_EXCEDIDO, erro.detalhe) from None

        # RN01 e RN02: saldo (compra) ou posição (venda) — UC08
        reserva = ordem.calcular_reserva(cotacao.preco_centavos)
        if ordem.lado is LadoOrdem.COMPRA:
            if reserva > conta.saldo_disponivel_centavos:
                raise OrdemRejeitadaError(
                    MotivoRejeicao.SALDO_INSUFICIENTE,
                    "necessario=%d disponivel=%d" % (reserva, conta.saldo_disponivel_centavos))
        else:
            disponivel = posicao.quantidade_disponivel if posicao is not None else 0
            if reserva > disponivel:
                raise OrdemRejeitadaError(
                    MotivoRejeicao.POSICAO_INSUFICIENTE, "necessario=%d disponivel=%d" % (reserva, disponivel))

        return ResultadoValidacao(valor, reserva, cotacao.preco_centavos)

    @staticmethod
    def _conferir_consistencia(ordem, ativo, conta, posicao, limite, cotacao) -> None:
        """Os dados passados têm de ser do mesmo investidor e do mesmo ativo da ordem (RN15)."""
        donos = [conta.investidor_id, limite.investidor_id]
        if posicao is not None:
            donos.append(posicao.investidor_id)
        if any(d != ordem.investidor_id for d in donos):
            raise AutorizacaoError("dados de outro investidor na validação da ordem")
        tickers = [ativo.ticker, cotacao.ticker]
        if posicao is not None:
            tickers.append(posicao.ticker)
        if any(t != ordem.ticker for t in tickers):
            raise ValidacaoError("Dados inconsistentes para o ativo da ordem.")
