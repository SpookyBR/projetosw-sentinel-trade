"""Controle de risco: valor da operação, limites por operação e diário (RN03) e ajuste de limites (RF14, RF18)."""
from __future__ import annotations

from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import Ordem, TipoOrdem
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import inteiro_positivo


class RiscoService:
    def valor_da_operacao(self, ordem: Ordem, preco_referencia_centavos: int) -> int:
        """Quantidade × preço, em centavos. Ordem a limite usa o preço dela; a mercado, a cotação."""
        preco = ordem.preco_centavos if ordem.tipo is TipoOrdem.LIMITE else preco_referencia_centavos
        return ordem.quantidade * inteiro_positivo(preco, "Preço")

    def verificar_limites(
        self,
        ordem: Ordem,
        limite: LimiteRisco,
        acumulado_dia_centavos: int,
        preco_referencia_centavos: int,
    ) -> int:
        """Levanta LimiteRiscoError se a ordem passa do limite. Devolve o valor da operação quando passa."""
        valor = self.valor_da_operacao(ordem, preco_referencia_centavos)
        limite.verificar(valor, acumulado_dia_centavos)
        return valor

    def definir_limite(
        self,
        usuario: Usuario,
        investidor_id: int,
        max_por_operacao_centavos: int,
        max_diario_centavos: int,
    ) -> LimiteRisco:
        """Cria o novo limite do investidor. Só quem tem GERIR_LIMITES_RISCO (Administrador e Analista) pode.

        Salvar o limite e registrar a auditoria da alteração ficam para a camada de persistência.
        """
        usuario.exigir_permissao(Permissao.GERIR_LIMITES_RISCO)
        return LimiteRisco(investidor_id, max_por_operacao_centavos, max_diario_centavos)
