"""Segundo fator de autenticação: TOTP (RFC 6238, HMAC-SHA1), compatível com apps autenticadores.

A verificação devolve o passo de tempo aceito, para o serviço de autenticação poder
recusar o reuso do mesmo código (anti-replay) guardando o último passo usado.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from sentinel.dominio.excecoes import ValidacaoError

PASSO_SEGUNDOS = 30
DIGITOS = 6
_TAM_SEGREDO_BYTES = 20
_MIN_SEGREDO_BYTES = 10


def gerar_segredo() -> str:
    """Segredo aleatório em base32 (32 caracteres). Guardar apenas no banco, nunca no repositório."""
    return base64.b32encode(secrets.token_bytes(_TAM_SEGREDO_BYTES)).decode("ascii")


def _decodificar(segredo: object) -> bytes:
    try:
        limpo = segredo.replace(" ", "").upper()  # type: ignore[union-attr]
        limpo += "=" * (-len(limpo) % 8)
        chave = base64.b32decode(limpo)
    except (ValueError, TypeError, AttributeError):
        raise ValidacaoError("Segredo de MFA inválido.") from None
    if len(chave) < _MIN_SEGREDO_BYTES:
        raise ValidacaoError("Segredo de MFA inválido.")
    return chave


def _hotp(chave: bytes, contador: int, digitos: int) -> str:
    resumo = hmac.new(chave, struct.pack(">Q", contador), hashlib.sha1).digest()
    deslocamento = resumo[-1] & 0x0F
    numero = struct.unpack(">I", resumo[deslocamento:deslocamento + 4])[0] & 0x7FFFFFFF
    return str(numero % (10 ** digitos)).zfill(digitos)


def codigo_totp(segredo: str, instante: float, passo: int = PASSO_SEGUNDOS, digitos: int = DIGITOS) -> str:
    """Código TOTP para um instante (segundos desde 1970)."""
    if instante < 0 or passo <= 0 or not 6 <= digitos <= 8:
        raise ValidacaoError("Parâmetros de MFA inválidos.")
    return _hotp(_decodificar(segredo), int(instante // passo), digitos)


def encontrar_passo_valido(
    segredo: str,
    codigo: object,
    instante: float | None = None,
    janela: int = 1,
    passo: int = PASSO_SEGUNDOS,
    digitos: int = DIGITOS,
) -> int | None:
    """Passo de tempo cujo código confere (tolerando `janela` passos de relógio), ou None."""
    if not isinstance(codigo, str) or len(codigo) != digitos or not (codigo.isascii() and codigo.isdigit()):
        return None
    chave = _decodificar(segredo)
    atual = int((time.time() if instante is None else instante) // passo)
    achado = None
    for contador in range(atual - janela, atual + janela + 1):  # percorre todos: tempo constante
        if contador >= 0 and hmac.compare_digest(_hotp(chave, contador, digitos), codigo):
            achado = contador
    return achado


def verificar_totp(segredo: str, codigo: object, instante: float | None = None, janela: int = 1) -> bool:
    return encontrar_passo_valido(segredo, codigo, instante, janela) is not None


def uri_provisionamento(segredo: str, conta: str, emissor: str = "SentinelTrade") -> str:
    """URI otpauth:// para gerar o QR code lido por apps autenticadores."""
    rotulo = quote("%s:%s" % (emissor, conta), safe="")
    return "otpauth://totp/%s?secret=%s&issuer=%s&algorithm=SHA1&digits=%d&period=%d" % (
        rotulo, segredo, quote(emissor, safe=""), DIGITOS, PASSO_SEGUNDOS)
