"""Posição do investidor em um ativo: quantidade disponível, reservada e preço médio (RN02, RN09)."""
from __future__ import annotations

from sentinel.dominio.excecoes import PosicaoInsuficienteError, ValidacaoError
from sentinel.dominio.validacao import inteiro_nao_negativo, inteiro_positivo, normalizar_ticker


class Posicao:
    def __init__(
        self,
        investidor_id: int,
        ticker: str,
        quantidade_disponivel: int = 0,
        quantidade_reservada: int = 0,
        preco_medio_centavos: int = 0,
    ) -> None:
        self.__investidor_id = inteiro_positivo(investidor_id, "Investidor")
        self.__ticker = normalizar_ticker(ticker)
        self.__disponivel = inteiro_nao_negativo(quantidade_disponivel, "Quantidade disponível")
        self.__reservada = inteiro_nao_negativo(quantidade_reservada, "Quantidade reservada")
        self.__preco_medio = inteiro_nao_negativo(preco_medio_centavos, "Preço médio")

    @property
    def investidor_id(self) -> int:
        return self.__investidor_id

    @property
    def ticker(self) -> str:
        return self.__ticker

    @property
    def quantidade_disponivel(self) -> int:
        return self.__disponivel

    @property
    def quantidade_reservada(self) -> int:
        return self.__reservada

    @property
    def quantidade_total(self) -> int:
        return self.__disponivel + self.__reservada

    @property
    def preco_medio_centavos(self) -> int:
        return self.__preco_medio

    def adicionar(self, quantidade: int, preco_centavos: int) -> None:
        """Compra executada: soma a quantidade e recalcula o preço médio (arredondado ao centavo)."""
        qtd = inteiro_positivo(quantidade, "Quantidade")
        preco = inteiro_positivo(preco_centavos, "Preço")
        novo_total = self.quantidade_total + qtd
        custo = self.quantidade_total * self.__preco_medio + qtd * preco
        self.__preco_medio = (custo + novo_total // 2) // novo_total
        self.__disponivel += qtd

    def reservar(self, quantidade: int) -> None:
        """Separa as unidades de uma venda validada. Falha se não houver o bastante (sem venda a descoberto)."""
        qtd = inteiro_positivo(quantidade, "Quantidade")
        if qtd > self.__disponivel:
            raise PosicaoInsuficienteError("necessaria=%d disponivel=%d" % (qtd, self.__disponivel))
        self.__disponivel -= qtd
        self.__reservada += qtd

    def liberar(self, quantidade: int) -> None:
        """Devolve unidades reservadas (venda rejeitada ou cancelada)."""
        qtd = self._validar_reserva(quantidade)
        self.__reservada -= qtd
        self.__disponivel += qtd

    def consumir_reserva(self, quantidade: int) -> None:
        """Venda executada: as unidades saem da carteira. O preço médio das restantes não muda."""
        qtd = self._validar_reserva(quantidade)
        self.__reservada -= qtd
        if self.quantidade_total == 0:
            self.__preco_medio = 0

    def _validar_reserva(self, quantidade: int) -> int:
        qtd = inteiro_positivo(quantidade, "Quantidade")
        if qtd > self.__reservada:
            raise ValidacaoError("A quantidade excede o total reservado.")
        return qtd
