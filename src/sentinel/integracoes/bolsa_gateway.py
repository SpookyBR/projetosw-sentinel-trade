"""Bolsa/corretora (UC09, UC19): interface e implementação simulada (RT01, RT06).

A bolsa simulada é idempotente pelo identificador da ordem: receber de novo a mesma ordem (por
exemplo, numa retentativa depois de um timeout) devolve a resposta já dada, sem executar duas vezes
(RN17). A latência e as falhas são configuráveis por `ComportamentoSimulado`, para os testes de
timeout, retentativa e modo de indisponibilidade segura.

Simplificação documentada: a execução ocorre ao preço informado no envio (o preço limite, ou o
preço de referência usado na validação), de uma vez ou em parte, conforme a política configurada.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.ordem import LadoOrdem, TipoOrdem
from sentinel.dominio.validacao import converter_enum, inteiro_positivo, normalizar_ticker
from sentinel.integracoes._simulacao import ComportamentoSimulado


class StatusBolsa(str, Enum):
    ACEITA = "ACEITA"                                   # recebida, ainda sem execução
    PARCIALMENTE_EXECUTADA = "PARCIALMENTE_EXECUTADA"
    EXECUTADA = "EXECUTADA"
    REJEITADA = "REJEITADA"
    CANCELADA = "CANCELADA"


class PoliticaExecucao(str, Enum):
    """Como a bolsa simulada responde a uma ordem nova."""

    TOTAL = "TOTAL"                # executa toda a quantidade
    PARCIAL = "PARCIAL"            # executa só uma fração (o restante fica em aberto)
    SEM_EXECUCAO = "SEM_EXECUCAO"  # só aceita; a ordem fica aberta (útil para demonstrar cancelamento)
    REJEITAR = "REJEITAR"          # recusa a ordem


@dataclass(frozen=True)
class OrdemBolsa:
    """O que é transmitido à bolsa. `preco_centavos` é o preço de execução pretendido."""

    ordem_id: int
    ticker: str
    lado: LadoOrdem
    tipo: TipoOrdem
    quantidade: int
    preco_centavos: int

    def __post_init__(self) -> None:
        inteiro_positivo(self.ordem_id, "Ordem")
        object.__setattr__(self, "ticker", normalizar_ticker(self.ticker))
        object.__setattr__(self, "lado", converter_enum(LadoOrdem, self.lado, "Lado"))
        object.__setattr__(self, "tipo", converter_enum(TipoOrdem, self.tipo, "Tipo"))
        inteiro_positivo(self.quantidade, "Quantidade")
        inteiro_positivo(self.preco_centavos, "Preço")


@dataclass(frozen=True)
class RespostaBolsa:
    """Situação da ordem na bolsa. `quantidade_executada` é o total acumulado (não a última parcela)."""

    ordem_id: int
    status: StatusBolsa
    quantidade_executada: int
    preco_execucao_centavos: int | None
    protocolo: str
    motivo: str | None = None


class BolsaGateway(ABC):
    """Contrato da bolsa/corretora externa."""

    @abstractmethod
    def enviar_ordem(self, ordem: OrdemBolsa) -> RespostaBolsa:
        """Transmite a ordem. Idempotente pelo `ordem_id`. Pode levantar IntegracaoIndisponivelError."""

    @abstractmethod
    def cancelar_ordem(self, ordem_id: int) -> RespostaBolsa:
        """Pede o cancelamento do que ainda não foi executado. Idempotente. Pode levantar IntegracaoIndisponivelError."""

    @abstractmethod
    def verificar_disponibilidade(self) -> None:
        """Verificação de saúde (health check). Levanta IntegracaoIndisponivelError se a bolsa estiver fora."""


class BolsaGatewaySimulada(BolsaGateway):
    def __init__(self, comportamento: ComportamentoSimulado | None = None,
                 politica: PoliticaExecucao | str = PoliticaExecucao.TOTAL, fracao_parcial_percentual: int = 50) -> None:
        self.__comportamento = comportamento or ComportamentoSimulado()
        self.__trava = threading.Lock()
        self.__ordens: dict[int, RespostaBolsa] = {}
        self.__politica = PoliticaExecucao.TOTAL
        self.__fracao = 50
        self.configurar(politica=politica, fracao_parcial_percentual=fracao_parcial_percentual)

    # ---- configuração (simulação) ----
    def configurar(self, *, politica: PoliticaExecucao | str | None = None,
                   fracao_parcial_percentual: int | None = None) -> None:
        with self.__trava:
            if politica is not None:
                self.__politica = converter_enum(PoliticaExecucao, politica, "Política de execução")
            if fracao_parcial_percentual is not None:
                if isinstance(fracao_parcial_percentual, bool) or not isinstance(fracao_parcial_percentual, int) \
                        or not 1 <= fracao_parcial_percentual <= 99:
                    raise ValidacaoError("A fração parcial deve ser um percentual entre 1 e 99.")
                self.__fracao = fracao_parcial_percentual

    @property
    def comportamento(self) -> ComportamentoSimulado:
        return self.__comportamento

    @property
    def politica(self) -> PoliticaExecucao:
        return self.__politica

    @property
    def ordens_recebidas(self) -> int:
        """Quantas ordens distintas a bolsa recebeu (reenvios da mesma ordem não contam)."""
        with self.__trava:
            return len(self.__ordens)

    def situacao(self, ordem_id: int) -> RespostaBolsa | None:
        """Consulta local da simulação (não passa pela latência nem pelas falhas)."""
        with self.__trava:
            return self.__ordens.get(ordem_id)

    # ---- contrato ----
    def verificar_disponibilidade(self) -> None:
        self.__comportamento.aplicar("bolsa")

    def enviar_ordem(self, ordem: OrdemBolsa) -> RespostaBolsa:
        if not isinstance(ordem, OrdemBolsa):
            raise ValidacaoError("Ordem inválida para a bolsa.")
        self.__comportamento.aplicar("bolsa")
        with self.__trava:
            existente = self.__ordens.get(ordem.ordem_id)
            if existente is not None:  # reenvio: devolve a mesma resposta, sem executar de novo (RN17)
                return existente
            resposta = self._responder(ordem)
            self.__ordens[ordem.ordem_id] = resposta
            return resposta

    def cancelar_ordem(self, ordem_id: int) -> RespostaBolsa:
        inteiro_positivo(ordem_id, "Ordem")
        self.__comportamento.aplicar("bolsa")
        with self.__trava:
            atual = self.__ordens.get(ordem_id)
            if atual is None:
                raise ValidacaoError("Ordem desconhecida pela bolsa.")
            if atual.status in (StatusBolsa.ACEITA, StatusBolsa.PARCIALMENTE_EXECUTADA):
                atual = RespostaBolsa(ordem_id, StatusBolsa.CANCELADA, atual.quantidade_executada,
                                      atual.preco_execucao_centavos, atual.protocolo)
                self.__ordens[ordem_id] = atual
            return atual  # já executada, rejeitada ou cancelada: devolve a situação final, sem mudar nada

    # ---- regra da simulação ----
    def _responder(self, ordem: OrdemBolsa) -> RespostaBolsa:
        protocolo = "B%08d" % ordem.ordem_id
        politica = self.__politica
        if politica is PoliticaExecucao.REJEITAR:
            return RespostaBolsa(ordem.ordem_id, StatusBolsa.REJEITADA, 0, None, protocolo, "recusada pela bolsa simulada")
        if politica is PoliticaExecucao.SEM_EXECUCAO:
            return RespostaBolsa(ordem.ordem_id, StatusBolsa.ACEITA, 0, None, protocolo)
        if politica is PoliticaExecucao.PARCIAL and ordem.quantidade > 1:
            executada = max(1, ordem.quantidade * self.__fracao // 100)
            return RespostaBolsa(ordem.ordem_id, StatusBolsa.PARCIALMENTE_EXECUTADA, executada,
                                 ordem.preco_centavos, protocolo)
        return RespostaBolsa(ordem.ordem_id, StatusBolsa.EXECUTADA, ordem.quantidade, ordem.preco_centavos, protocolo)
