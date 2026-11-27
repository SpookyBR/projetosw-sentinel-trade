"""Retentativa controlada com espera crescente (RNF10, RT06).

Só falhas transitórias (IntegracaoIndisponivelError, inclusive timeout) são repetidas. Erro de dado
(ValidacaoError) ou de regra de negócio sobe na hora: repetir não mudaria o resultado.
Esgotado o limite, levanta RetentativasEsgotadasError; quem chamou decide o que fazer (por exemplo,
o worker da fila ativa o modo de indisponibilidade segura, RN14).

`chamar_integracao` junta as duas proteções: cada tentativa tem o seu tempo limite (RNF09).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from sentinel.dominio.excecoes import IntegracaoIndisponivelError, RetentativasEsgotadasError, ValidacaoError
from sentinel.infra.timeout import TIMEOUT_PADRAO_SEGUNDOS, executar_com_timeout

T = TypeVar("T")
_log = logging.getLogger("sentinel.retentativa")


def _numero(valor: object, nome: str, minimo: float, maximo: float) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not minimo <= valor <= maximo:
        raise ValidacaoError("%s fora do intervalo permitido." % nome)
    return float(valor)


@dataclass(frozen=True)
class PoliticaRetentativa:
    """No máximo `max_tentativas` chamadas (a primeira conta). Entre elas, espera inicial × fator^(n-1),
    limitada a `espera_maxima_segundos`. Padrão (referência): 3 tentativas, esperas de 0,2 s e 0,4 s."""

    max_tentativas: int = 3
    espera_inicial_segundos: float = 0.2
    fator: float = 2.0
    espera_maxima_segundos: float = 5.0

    def __post_init__(self) -> None:
        if isinstance(self.max_tentativas, bool) or not isinstance(self.max_tentativas, int) \
                or not 1 <= self.max_tentativas <= 10:
            raise ValidacaoError("O número de tentativas deve ser um inteiro entre 1 e 10.")
        _numero(self.espera_inicial_segundos, "Espera inicial", 0, 60)
        _numero(self.fator, "Fator de crescimento da espera", 1, 10)
        _numero(self.espera_maxima_segundos, "Espera máxima", 0, 600)

    def espera_apos_falha(self, numero_da_falha: int) -> float:
        """Espera depois da n-ésima falha (n começa em 1). Cresce geometricamente até o máximo."""
        if isinstance(numero_da_falha, bool) or not isinstance(numero_da_falha, int) or numero_da_falha < 1:
            raise ValidacaoError("Número da falha inválido.")
        espera = self.espera_inicial_segundos * (self.fator ** (numero_da_falha - 1))
        return min(espera, self.espera_maxima_segundos)

    def esperas(self) -> list[float]:
        """Todas as esperas entre tentativas, na ordem (uma a menos que o número de tentativas)."""
        return [self.espera_apos_falha(n) for n in range(1, self.max_tentativas)]


def executar_com_retentativa(
    funcao: Callable[[], T],
    politica: PoliticaRetentativa = PoliticaRetentativa(),
    *,
    nome: str = "integração",
    dormir: Callable[[float], None] = time.sleep,
    ao_falhar: Callable[[int, IntegracaoIndisponivelError], None] | None = None,
) -> T:
    """Chama `funcao()` até dar certo ou acabarem as tentativas. `ao_falhar(tentativa, erro)` é opcional."""
    ultimo: IntegracaoIndisponivelError | None = None
    for tentativa in range(1, politica.max_tentativas + 1):
        try:
            return funcao()
        except IntegracaoIndisponivelError as erro:
            ultimo = erro
            if ao_falhar is not None:
                ao_falhar(tentativa, erro)
            if tentativa == politica.max_tentativas:
                break
            espera = politica.espera_apos_falha(tentativa)
            _log.warning("falha transitoria em %s tentativa=%d/%d nova_tentativa_em=%.2fs codigo=%s",
                         nome, tentativa, politica.max_tentativas, espera, erro.codigo)
            dormir(espera)
    raise RetentativasEsgotadasError(
        "%s: %d tentativas sem sucesso (último erro: %s)" % (nome, politica.max_tentativas, ultimo.codigo if ultimo else "-"),
        tentativas=politica.max_tentativas)


def chamar_integracao(
    funcao: Callable[[], T],
    *,
    politica: PoliticaRetentativa = PoliticaRetentativa(),
    timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
    nome: str = "integração",
    dormir: Callable[[float], None] = time.sleep,
) -> T:
    """Chamada externa protegida: tempo limite em cada tentativa e retentativa com espera crescente."""
    return executar_com_retentativa(
        lambda: executar_com_timeout(funcao, timeout_segundos, nome), politica, nome=nome, dormir=dormir)
