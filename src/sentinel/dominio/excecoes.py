"""Exceções do domínio.

Regra de segurança: `mensagem_usuario` é segura para exibir ao usuário.
`detalhe` é técnico e deve ir apenas para o log, nunca para a interface.
"""
from __future__ import annotations


class SentinelError(Exception):
    """Base de todas as exceções controladas do SentinelTrade."""

    codigo = "SENTINEL_ERRO"
    mensagem_usuario = "Não foi possível concluir a operação."

    def __init__(self, detalhe: str = "") -> None:
        super().__init__(detalhe or self.mensagem_usuario)
        self.detalhe = detalhe


class ValidacaoError(SentinelError):
    """Entrada inválida. O motivo é escrito pelo sistema, então é seguro exibir."""

    codigo = "VALIDACAO"

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.mensagem_usuario = motivo


class TransicaoInvalidaError(SentinelError):
    """Mudança de estado de ordem que o ciclo de vida não permite."""

    codigo = "TRANSICAO_INVALIDA"
    mensagem_usuario = "Esta operação não é permitida para o estado atual da ordem."

    def __init__(self, origem: str, destino: str) -> None:
        super().__init__("transição de %s para %s não permitida" % (origem, destino))
        self.origem = origem
        self.destino = destino


class AutorizacaoError(SentinelError):
    """O usuário autenticado não tem permissão para a operação (RN15)."""

    codigo = "AUTORIZACAO"
    mensagem_usuario = "Você não tem permissão para realizar esta operação."


class SaldoInsuficienteError(SentinelError):
    """Saldo disponível menor que o necessário (RN01)."""

    codigo = "SALDO_INSUFICIENTE"
    mensagem_usuario = "Saldo insuficiente para esta operação."


class PosicaoInsuficienteError(SentinelError):
    """Quantidade do ativo na carteira menor que a necessária; venda a descoberto é proibida (RN02)."""

    codigo = "POSICAO_INSUFICIENTE"
    mensagem_usuario = "Quantidade insuficiente do ativo na carteira."


class LimiteRiscoError(SentinelError):
    """A operação ultrapassa o limite por operação ou o limite diário (RN03)."""

    codigo = "LIMITE_RISCO"
    mensagem_usuario = "A operação excede o limite de risco permitido."


class OrdemDuplicadaError(SentinelError):
    """Já existe ordem com a mesma chave de idempotência para o investidor (RN08)."""

    codigo = "ORDEM_DUPLICADA"
    mensagem_usuario = "Esta ordem já foi recebida."


class IntegracaoIndisponivelError(SentinelError):
    """Um sistema externo simulado (cotações, bolsa, notificação) falhou de forma transitória (RT06).

    É o erro que a retentativa trata: pode dar certo numa nova tentativa.
    """

    codigo = "INTEGRACAO_INDISPONIVEL"
    mensagem_usuario = "Serviço externo indisponível no momento. Tente novamente em instantes."


class TimeoutIntegracaoError(IntegracaoIndisponivelError):
    """A chamada externa passou do tempo limite e foi abandonada (RNF09)."""

    codigo = "TIMEOUT_INTEGRACAO"


class RetentativasEsgotadasError(IntegracaoIndisponivelError):
    """Todas as tentativas permitidas falharam (RNF10). Quem chama decide: modo seguro, reagendar ou rejeitar."""

    codigo = "RETENTATIVAS_ESGOTADAS"

    def __init__(self, detalhe: str = "", tentativas: int = 0) -> None:
        super().__init__(detalhe)
        self.tentativas = tentativas


class AutenticacaoError(SentinelError):
    """Falha de login ou de sessão. A mensagem é a mesma para qualquer causa, para não revelar se o e-mail existe."""

    codigo = "AUTENTICACAO"
    mensagem_usuario = "Credenciais inválidas ou acesso temporariamente bloqueado."
