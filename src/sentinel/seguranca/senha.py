"""Hash e verificação de senha.

Usa scrypt (biblioteca padrão) com sal aleatório por senha. O hash guardado é uma
string autodescritiva: scrypt$N$r$p$sal$hash. A senha nunca é guardada nem registrada em log.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from sentinel.dominio.excecoes import ValidacaoError

_PREFIXO = "scrypt"
_N, _R, _P, _TAM_HASH = 2**14, 8, 1, 32
_TAM_SAL = 16
_MINIMO, _MAXIMO = 10, 128  # o máximo evita abuso de processamento com senhas gigantes


def validar_politica_senha(senha: object) -> None:
    """Política mínima de senha. Levanta ValidacaoError com mensagem segura para o usuário."""
    if not isinstance(senha, str):
        raise ValidacaoError("Senha inválida.")
    if len(senha) < _MINIMO:
        raise ValidacaoError("A senha deve ter pelo menos %d caracteres." % _MINIMO)
    if len(senha) > _MAXIMO:
        raise ValidacaoError("A senha deve ter no máximo %d caracteres." % _MAXIMO)
    if not any(c.isalpha() for c in senha) or not any(c.isdigit() for c in senha):
        raise ValidacaoError("A senha deve conter letras e números.")


def _derivar(senha: str, sal: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(senha.encode("utf-8"), salt=sal, n=n, r=r, p=p, dklen=_TAM_HASH)


def _b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode("ascii")


def gerar_hash(senha: str) -> str:
    """Gera o hash de uma senha (sem aplicar a política; use validar_politica_senha antes)."""
    if not isinstance(senha, str) or not senha:
        raise ValidacaoError("Senha inválida.")
    sal = secrets.token_bytes(_TAM_SAL)
    return "$".join([_PREFIXO, str(_N), str(_R), str(_P), _b64(sal), _b64(_derivar(senha, sal, _N, _R, _P))])


def verificar_senha(senha: object, hash_armazenado: object) -> bool:
    """True se a senha confere. Qualquer entrada malformada devolve False, nunca uma exceção."""
    if not isinstance(senha, str) or not isinstance(hash_armazenado, str):
        return False
    try:
        prefixo, n, r, p, sal_b64, hash_b64 = hash_armazenado.split("$")
        if prefixo != _PREFIXO:
            return False
        sal = base64.b64decode(sal_b64, validate=True)
        esperado = base64.b64decode(hash_b64, validate=True)
        calculado = _derivar(senha, sal, int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(calculado, esperado)
