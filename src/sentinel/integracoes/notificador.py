"""Serviço externo de notificação (UC21): interface e implementação simulada (RT01).

Divisão de responsabilidades, para não duplicar o que já existe:
- esta integração só ENTREGA uma notificação já registrada (simula e-mail ou push);
- decidir quais eventos são críticos, gravar a notificação na tabela `notificacoes` e auditar é do
  `NotificacaoService` (camada de serviços), que é quem os outros serviços chamam pela porta `Notificador`.

A entrega é idempotente pelo id da notificação: uma retentativa depois de timeout não entrega duas vezes.
"""
from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.validacao import inteiro_positivo, texto_nao_vazio
from sentinel.integracoes._simulacao import ComportamentoSimulado

_log = logging.getLogger("sentinel.notificador")


@dataclass(frozen=True)
class Entrega:
    notificacao_id: int
    usuario_id: int
    tipo: str
    mensagem: str
    protocolo: str


class NotificadorExterno(ABC):
    """Contrato do canal externo de entrega de notificações."""

    @abstractmethod
    def entregar(self, notificacao_id: int, usuario_id: int, tipo: str, mensagem: str) -> Entrega:
        """Entrega a notificação ao investidor. Idempotente pelo `notificacao_id`.
        Pode levantar IntegracaoIndisponivelError."""


class NotificadorSimulado(NotificadorExterno):
    """Canal simulado: guarda as entregas em memória (caixa de saída) e registra no log da aplicação."""

    def __init__(self, comportamento: ComportamentoSimulado | None = None) -> None:
        self.__comportamento = comportamento or ComportamentoSimulado()
        self.__entregas: dict[int, Entrega] = {}
        self.__trava = threading.Lock()

    @property
    def comportamento(self) -> ComportamentoSimulado:
        return self.__comportamento

    def entregas(self, usuario_id: int | None = None) -> list[Entrega]:
        """Caixa de saída da simulação, na ordem de entrega."""
        with self.__trava:
            todas = list(self.__entregas.values())
        return [e for e in todas if usuario_id is None or e.usuario_id == usuario_id]

    def entregar(self, notificacao_id: int, usuario_id: int, tipo: str, mensagem: str) -> Entrega:
        inteiro_positivo(notificacao_id, "Notificação")
        inteiro_positivo(usuario_id, "Usuário")
        if not isinstance(tipo, str) or not tipo.strip():
            raise ValidacaoError("Tipo de notificação inválido.")
        texto = texto_nao_vazio(mensagem, "Mensagem", 500)
        self.__comportamento.aplicar("notificador")
        with self.__trava:
            existente = self.__entregas.get(notificacao_id)
            if existente is not None:  # retentativa: já entregue, não entrega de novo
                return existente
            entrega = Entrega(notificacao_id, usuario_id, tipo, texto, "N%08d" % notificacao_id)
            self.__entregas[notificacao_id] = entrega
        _log.info("notificacao entregue id=%d usuario=%d tipo=%s", notificacao_id, usuario_id, tipo)
        return entrega
