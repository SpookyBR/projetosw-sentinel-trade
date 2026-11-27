"""Tempo limite para chamadas externas (RNF09, RT06).

A chamada roda em uma thread auxiliar e quem chamou espera no máximo `timeout_segundos`. Passado o
limite, a espera é abandonada com TimeoutIntegracaoError e a aplicação segue: uma integração travada
não bloqueia o worker nem a interface.

Limitação do Python: uma thread não pode ser interrompida à força. A chamada abandonada termina sozinha
em segundo plano (thread daemon) e o resultado dela é descartado. Por isso as integrações precisam ser
idempotentes: a retentativa pode reenviar algo que a bolsa já recebeu (a bolsa simulada devolve a mesma
resposta, RN17).
"""
from __future__ import annotations

import threading
from typing import Callable, TypeVar

from sentinel.dominio.excecoes import TimeoutIntegracaoError, ValidacaoError

T = TypeVar("T")
TIMEOUT_PADRAO_SEGUNDOS = 3.0  # RNF09 (referência)


def validar_timeout(valor: object) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 0 < valor <= 300:
        raise ValidacaoError("O tempo limite deve ser um número entre 0 e 300 segundos.")
    return float(valor)


def executar_com_timeout(funcao: Callable[[], T], timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
                         nome: str = "integração") -> T:
    """Executa `funcao()` e devolve o resultado, ou levanta TimeoutIntegracaoError se demorar demais.

    Exceções levantadas pela função dentro do prazo são repassadas como estão.
    """
    limite = validar_timeout(timeout_segundos)
    resultado: list[T] = []
    erro: list[BaseException] = []

    def alvo() -> None:
        try:
            resultado.append(funcao())
        except BaseException as e:  # repassado para a thread de quem chamou
            erro.append(e)

    executor = threading.Thread(target=alvo, name="sentinel-chamada-%s" % nome, daemon=True)
    executor.start()
    executor.join(limite)
    if executor.is_alive():
        raise TimeoutIntegracaoError("%s excedeu o tempo limite de %.2fs" % (nome, limite))
    if erro:
        raise erro[0]
    return resultado[0]
