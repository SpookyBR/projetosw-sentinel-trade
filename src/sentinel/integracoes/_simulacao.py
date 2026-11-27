"""Comportamento configurável das integrações simuladas: latência e falhas (RT01, RT06).

Serve para demonstrar e testar timeout, retentativa e modo de indisponibilidade segura sem depender
de serviço real. Nada aqui acessa rede.
"""
from __future__ import annotations

import random
import threading
import time
from typing import Callable

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, ValidacaoError


class ComportamentoSimulado:
    """Latência e falhas de uma integração simulada. Seguro para uso por várias threads.

    - `latencia_segundos`: espera aplicada a cada chamada (simula rede lenta);
    - `taxa_falha`: probabilidade (0 a 1) de cada chamada falhar com IntegracaoIndisponivelError;
    - `falhar_proximas(n)`: força as próximas n chamadas a falhar (determinístico, para testes e demonstração);
    - `fora_do_ar`: enquanto verdadeiro, toda chamada falha.
    """

    def __init__(self, latencia_segundos: float = 0.0, taxa_falha: float = 0.0, semente: int | None = None,
                 dormir: Callable[[float], None] = time.sleep) -> None:
        self.__trava = threading.Lock()
        self.__aleatorio = random.Random(semente)  # simulação, não criptografia
        self.__dormir = dormir
        self.__falhas_forcadas = 0
        self.__fora_do_ar = False
        self.__latencia = 0.0
        self.__taxa = 0.0
        self.__chamadas = 0
        self.configurar(latencia_segundos=latencia_segundos, taxa_falha=taxa_falha)

    # ---- configuração ----
    def configurar(self, *, latencia_segundos: float | None = None, taxa_falha: float | None = None) -> None:
        with self.__trava:
            if latencia_segundos is not None:
                if isinstance(latencia_segundos, bool) or not isinstance(latencia_segundos, (int, float)) \
                        or latencia_segundos < 0:
                    raise ValidacaoError("A latência simulada deve ser um número maior ou igual a zero.")
                self.__latencia = float(latencia_segundos)
            if taxa_falha is not None:
                if isinstance(taxa_falha, bool) or not isinstance(taxa_falha, (int, float)) or not 0 <= taxa_falha <= 1:
                    raise ValidacaoError("A taxa de falha simulada deve estar entre 0 e 1.")
                self.__taxa = float(taxa_falha)

    def falhar_proximas(self, quantidade: int) -> None:
        if isinstance(quantidade, bool) or not isinstance(quantidade, int) or quantidade < 0:
            raise ValidacaoError("Quantidade de falhas inválida.")
        with self.__trava:
            self.__falhas_forcadas = quantidade

    def derrubar(self) -> None:
        with self.__trava:
            self.__fora_do_ar = True

    def restabelecer(self) -> None:
        with self.__trava:
            self.__fora_do_ar = False
            self.__falhas_forcadas = 0

    # ---- leitura ----
    @property
    def latencia_segundos(self) -> float:
        return self.__latencia

    @property
    def taxa_falha(self) -> float:
        return self.__taxa

    @property
    def fora_do_ar(self) -> bool:
        return self.__fora_do_ar

    @property
    def chamadas(self) -> int:
        """Quantas chamadas chegaram à integração (inclusive as que falharam)."""
        return self.__chamadas

    # ---- uso pelas integrações ----
    def aplicar(self, servico: str) -> None:
        """Chamado no início de cada operação simulada: espera a latência e, se for o caso, falha."""
        with self.__trava:
            self.__chamadas += 1
            latencia = self.__latencia
            if self.__fora_do_ar:
                motivo = "fora do ar"
            elif self.__falhas_forcadas > 0:
                self.__falhas_forcadas -= 1
                motivo = "falha programada"
            elif self.__taxa > 0 and self.__aleatorio.random() < self.__taxa:
                motivo = "falha aleatória"
            else:
                motivo = None
        if latencia > 0:
            self.__dormir(latencia)
        if motivo is not None:
            raise IntegracaoIndisponivelError("%s: %s" % (servico, motivo))
