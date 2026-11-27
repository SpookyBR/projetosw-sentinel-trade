"""Motivos pelos quais uma ordem é rejeitada na validação (RF07, RN01 a RN07).

`mensagem_usuario` é fixa e segura para exibir; os números da regra violada vão em `detalhe`,
que é só para o log (RNF05).
"""
from __future__ import annotations

from enum import Enum

from sentinel.dominio.excecoes import SentinelError


class MotivoRejeicao(str, Enum):
    ATIVO_INDISPONIVEL = "ATIVO_INDISPONIVEL"
    MERCADO_FECHADO = "MERCADO_FECHADO"
    COTACAO_OBSOLETA = "COTACAO_OBSOLETA"
    PRECO_FORA_DA_FAIXA = "PRECO_FORA_DA_FAIXA"
    LIMITE_EXCEDIDO = "LIMITE_EXCEDIDO"
    SALDO_INSUFICIENTE = "SALDO_INSUFICIENTE"
    POSICAO_INSUFICIENTE = "POSICAO_INSUFICIENTE"


_MENSAGENS = {
    MotivoRejeicao.ATIVO_INDISPONIVEL: "Ativo indisponível para negociação.",
    MotivoRejeicao.MERCADO_FECHADO: "Mercado fechado.",
    MotivoRejeicao.COTACAO_OBSOLETA: "Cotação desatualizada. Tente novamente.",
    MotivoRejeicao.PRECO_FORA_DA_FAIXA: "Preço fora da faixa permitida.",
    MotivoRejeicao.LIMITE_EXCEDIDO: "A operação excede o limite de risco permitido.",
    MotivoRejeicao.SALDO_INSUFICIENTE: "Saldo insuficiente para esta operação.",
    MotivoRejeicao.POSICAO_INSUFICIENTE: "Quantidade insuficiente do ativo na carteira.",
}


class OrdemRejeitadaError(SentinelError):
    """A ordem não passou na validação. Quem trata é o serviço de ordens, que a leva a REJEITADA."""

    codigo = "ORDEM_REJEITADA"

    def __init__(self, motivo: MotivoRejeicao, detalhe: str = "") -> None:
        super().__init__(detalhe or motivo.value)
        self.motivo = motivo
        self.mensagem_usuario = _MENSAGENS[motivo]
