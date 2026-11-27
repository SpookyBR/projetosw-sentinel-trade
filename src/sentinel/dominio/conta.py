"""Conta do investidor: saldo disponível e saldo reservado (RN01, RN09). Valores em centavos."""
from __future__ import annotations

from sentinel.dominio.excecoes import SaldoInsuficienteError, ValidacaoError
from sentinel.dominio.validacao import inteiro_nao_negativo, inteiro_positivo


class Conta:
    def __init__(self, investidor_id: int, saldo_disponivel_centavos: int = 0, saldo_reservado_centavos: int = 0) -> None:
        self.__investidor_id = inteiro_positivo(investidor_id, "Investidor")
        self.__disponivel = inteiro_nao_negativo(saldo_disponivel_centavos, "Saldo disponível")
        self.__reservado = inteiro_nao_negativo(saldo_reservado_centavos, "Saldo reservado")

    @property
    def investidor_id(self) -> int:
        return self.__investidor_id

    @property
    def saldo_disponivel_centavos(self) -> int:
        return self.__disponivel

    @property
    def saldo_reservado_centavos(self) -> int:
        return self.__reservado

    @property
    def saldo_total_centavos(self) -> int:
        return self.__disponivel + self.__reservado

    def creditar(self, valor_centavos: int) -> None:
        """Entrada de dinheiro: depósito ou resultado de uma venda executada."""
        self.__disponivel += inteiro_positivo(valor_centavos, "Valor")

    def reservar(self, valor_centavos: int) -> None:
        """Separa o valor de uma compra validada. Falha se o saldo disponível não cobre (RN01)."""
        valor = inteiro_positivo(valor_centavos, "Valor")
        if valor > self.__disponivel:
            raise SaldoInsuficienteError("necessario=%d disponivel=%d" % (valor, self.__disponivel))
        self.__disponivel -= valor
        self.__reservado += valor

    def liberar(self, valor_centavos: int) -> None:
        """Devolve ao saldo disponível uma reserva (ordem rejeitada ou cancelada)."""
        valor = self._validar_reserva(valor_centavos)
        self.__reservado -= valor
        self.__disponivel += valor

    def consumir_reserva(self, valor_centavos: int) -> None:
        """Gasta a reserva (compra executada). O dinheiro sai da conta."""
        valor = self._validar_reserva(valor_centavos)
        self.__reservado -= valor

    def _validar_reserva(self, valor_centavos: int) -> int:
        valor = inteiro_positivo(valor_centavos, "Valor")
        if valor > self.__reservado:
            raise ValidacaoError("O valor excede o saldo reservado.")
        return valor
