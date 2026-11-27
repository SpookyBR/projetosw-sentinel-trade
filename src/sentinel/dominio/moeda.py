"""Formatação de valores em centavos para exibição (sem float)."""
from __future__ import annotations

from sentinel.dominio.excecoes import ValidacaoError


def formatar_reais(centavos: int) -> str:
    """1234567 -> 'R$ 12.345,67'. Negativos recebem o sinal na frente."""
    if isinstance(centavos, bool) or not isinstance(centavos, int):
        raise ValidacaoError("Valor monetário inválido.")
    sinal = "-" if centavos < 0 else ""
    reais, resto = divmod(abs(centavos), 100)
    inteiro = "{:,}".format(reais).replace(",", ".")
    return "%sR$ %s,%02d" % (sinal, inteiro, resto)
