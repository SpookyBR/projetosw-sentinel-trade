"""Autenticador simulado para a demonstração: mostra o código TOTP atual de um segredo de MFA.

Faz o papel do app autenticador do celular (Google Authenticator, Aegis etc.). O segredo é lido sem eco e não
é gravado em lugar nenhum. Uso: `python -m sentinel.interface.autenticador_simulado`.
"""
from __future__ import annotations

import getpass
import time

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.seguranca.mfa import PASSO_SEGUNDOS, codigo_totp


def main() -> int:
    segredo = getpass.getpass("Segredo de MFA (base32, mostrado na criação do usuário): ").strip().replace(" ", "")
    agora = time.time()
    try:
        codigo = codigo_totp(segredo, agora)
    except ValidacaoError as erro:
        print(erro.mensagem_usuario)
        return 1
    restante = PASSO_SEGUNDOS - int(agora) % PASSO_SEGUNDOS
    print("Código atual: %s (válido por mais %d s)" % (codigo, restante))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
