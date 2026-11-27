"""Portas (interfaces) que os serviços esperam da persistência e das integrações.

Os serviços só conhecem estes contratos. A camada `repositorios` e a `integracoes` entregam
implementações concretas (SQLite, corretora simulada...), e os testes usam implementações em memória.
Todas as chamadas de uma operação acontecem dentro de uma `UnidadeDeTrabalho`, que é a transação (RNF14).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.conta import Conta
from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import SentinelError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import LadoOrdem, Ordem, TipoOrdem
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.status_ordem import StatusOrdem


@dataclass(frozen=True)
class OrdemPersistida:
    """Retrato de uma ordem já gravada, para consultas e para reconhecer reenvios (RN08)."""

    id: int
    investidor_id: int
    ticker: str
    lado: LadoOrdem
    tipo: TipoOrdem
    quantidade: int
    preco_centavos: int | None
    status: StatusOrdem
    quantidade_executada: int = 0
    preco_reserva_centavos: int | None = None  # preço usado para reservar o saldo de uma compra (RN09)

    @property
    def quantidade_restante(self) -> int:
        return self.quantidade - self.quantidade_executada


class CorretoraIndisponivelError(SentinelError):
    """A corretora não respondeu (timeout, falha de comunicação). A ordem deve ser preservada (RN18)."""

    codigo = "CORRETORA_INDISPONIVEL"
    mensagem_usuario = "A corretora está indisponível no momento. Sua ordem foi preservada."


class CorretoraOrdemFinalizadaError(SentinelError):
    """A corretora informa que a ordem já foi executada ou encerrada e não pode ser cancelada."""

    codigo = "CORRETORA_ORDEM_FINALIZADA"
    mensagem_usuario = "A ordem já foi finalizada na corretora e não pode ser cancelada."


class UnidadeDeTrabalho(Protocol):
    """Transação: confirma ao sair do bloco e desfaz tudo se houver exceção.

    Para o SQLite, é o `transacao()` de `infra.banco` (BEGIN IMMEDIATE), que serializa as escritas.
    É isso que torna seguro o "procurar a chave e depois gravar" da idempotência.
    """

    def __enter__(self) -> object: ...
    def __exit__(self, tipo, valor, traceback) -> bool | None: ...


class RepositorioOrdens(Protocol):
    def buscar_por_chave(self, investidor_id: int, chave_idempotencia: str) -> OrdemPersistida | None: ...
    def inserir(self, ordem: Ordem, agora: datetime) -> int: ...
    def atualizar_status(self, ordem_id: int, status: StatusOrdem, agora: datetime) -> None: ...
    def obter(self, ordem_id: int) -> OrdemPersistida | None: ...
    def registrar_preco_reserva(self, ordem_id: int, preco_centavos: int) -> None: ...
    def registrar_execucao(self, ordem_id: int, id_externo: str, quantidade: int, preco_centavos: int,
                           agora: datetime) -> None:
        """Grava a execução e soma `quantidade` em quantidade_executada, na mesma transação."""
    def execucao_registrada(self, ordem_id: int, id_externo: str) -> bool:
        """True se a corretora já informou esta execução (RN17)."""

    def acumulado_do_dia(self, investidor_id: int, agora: datetime) -> int:
        """Soma, em centavos, das ordens do dia que ainda contam para o limite diário (não rejeitadas nem canceladas).

        O serviço chama antes de inserir a ordem nova, então ela não entra na soma."""


class RepositorioContas(Protocol):
    def obter(self, investidor_id: int) -> Conta | None: ...
    def salvar(self, conta: Conta) -> None: ...


class RepositorioPosicoes(Protocol):
    def obter(self, investidor_id: int, ticker: str) -> Posicao | None: ...
    def salvar(self, posicao: Posicao) -> None: ...


class RepositorioLimites(Protocol):
    def obter(self, investidor_id: int) -> LimiteRisco | None: ...


class RepositorioAtivos(Protocol):
    def obter(self, ticker: str) -> Ativo | None: ...


class ProvedorCotacoes(Protocol):
    def ultima(self, ticker: str) -> Cotacao | None: ...


class Corretora(Protocol):
    """Corretora/Bolsa simulada. As respostas (execução, rejeição) chegam depois, pelo ExecucaoService.

    Os dois métodos são idempotentes pelo id da ordem: repetir a chamada não duplica nada (RN17).
    """

    def enviar(self, ordem: OrdemPersistida) -> None:
        """Levanta CorretoraIndisponivelError se não houver resposta dentro do timeout (RNF09)."""

    def cancelar(self, ordem_id: int) -> None:
        """Levanta CorretoraIndisponivelError ou CorretoraOrdemFinalizadaError."""


class Auditoria(Protocol):
    def registrar(self, *, usuario_id: int | None, acao: str, resultado: str, correlacao_id: str,
                  detalhe: str = "") -> None: ...


class Notificador(Protocol):
    def enviar(self, usuario_id: int, tipo: str, mensagem: str) -> None: ...


class Relogio(Protocol):
    def agora(self) -> datetime:
        """Instante atual, sempre com fuso."""


__all__ = [
    "Auditoria", "Corretora", "CorretoraIndisponivelError", "CorretoraOrdemFinalizadaError", "Notificador", "OrdemPersistida", "ProvedorCotacoes", "RepositorioAtivos",
    "RepositorioContas", "RepositorioLimites", "RepositorioOrdens", "RepositorioPosicoes", "Relogio",
    "UnidadeDeTrabalho",
]
