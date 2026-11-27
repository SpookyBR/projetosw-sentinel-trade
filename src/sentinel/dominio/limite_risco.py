"""Limite de risco do investidor, definido pelo administrador (RN03). Valores em centavos."""
from __future__ import annotations

from sentinel.dominio.excecoes import LimiteRiscoError, ValidacaoError
from sentinel.dominio.validacao import inteiro_nao_negativo, inteiro_positivo


class LimiteRisco:
    def __init__(self, investidor_id: int, max_por_operacao_centavos: int, max_diario_centavos: int) -> None:
        self.__investidor_id = inteiro_positivo(investidor_id, "Investidor")
        self.__por_operacao = inteiro_positivo(max_por_operacao_centavos, "Limite por operação")
        self.__diario = inteiro_positivo(max_diario_centavos, "Limite diário")
        if self.__diario < self.__por_operacao:
            raise ValidacaoError("O limite diário não pode ser menor que o limite por operação.")

    @property
    def investidor_id(self) -> int:
        return self.__investidor_id

    @property
    def max_por_operacao_centavos(self) -> int:
        return self.__por_operacao

    @property
    def max_diario_centavos(self) -> int:
        return self.__diario

    def verificar(self, valor_operacao_centavos: int, acumulado_dia_centavos: int = 0) -> None:
        """Levanta LimiteRiscoError se a operação passa do limite por operação ou do limite diário."""
        valor = inteiro_positivo(valor_operacao_centavos, "Valor da operação")
        acumulado = inteiro_nao_negativo(acumulado_dia_centavos, "Acumulado do dia")
        if valor > self.__por_operacao:
            raise LimiteRiscoError("valor=%d limite_operacao=%d" % (valor, self.__por_operacao))
        if acumulado + valor > self.__diario:
            raise LimiteRiscoError("acumulado=%d valor=%d limite_diario=%d" % (acumulado, valor, self.__diario))
