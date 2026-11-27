"""MFA por TOTP (TC-RF02, TC-RNF02). Usa os vetores de teste oficiais da RFC 6238."""
import base64

import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.seguranca.mfa import (
    codigo_totp, encontrar_passo_valido, gerar_segredo, uri_provisionamento, verificar_totp,
)

# RFC 6238, apêndice B (SHA-1): segredo ASCII "12345678901234567890"
SEGREDO_RFC = base64.b32encode(b"12345678901234567890").decode()
VETORES_8_DIGITOS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize("instante,esperado", VETORES_8_DIGITOS)
def test_tc_rnf02_vetores_oficiais_da_rfc_6238_com_8_digitos(instante, esperado):
    assert codigo_totp(SEGREDO_RFC, instante, digitos=8) == esperado


@pytest.mark.parametrize("instante,esperado", VETORES_8_DIGITOS)
def test_codigo_de_6_digitos_e_o_final_do_de_8(instante, esperado):
    assert codigo_totp(SEGREDO_RFC, instante) == esperado[-6:]


def test_codigo_correto_e_aceito():
    assert verificar_totp(SEGREDO_RFC, codigo_totp(SEGREDO_RFC, 1_000_000), instante=1_000_000)


def test_tc_rf02_codigo_incorreto_e_recusado():
    certo = codigo_totp(SEGREDO_RFC, 1_000_000)
    errado = str((int(certo) + 1) % 1_000_000).zfill(6)
    assert not verificar_totp(SEGREDO_RFC, errado, instante=1_000_000)


def test_tolera_um_passo_de_diferenca_de_relogio():
    codigo = codigo_totp(SEGREDO_RFC, 1_000_000)
    assert verificar_totp(SEGREDO_RFC, codigo, instante=1_000_000 + 30)
    assert verificar_totp(SEGREDO_RFC, codigo, instante=1_000_000 - 30)


def test_codigo_expirado_e_recusado():
    codigo = codigo_totp(SEGREDO_RFC, 1_000_000)
    assert not verificar_totp(SEGREDO_RFC, codigo, instante=1_000_000 + 90)


@pytest.mark.parametrize("codigo", ["", "12345", "1234567", "abcdef", "12 456", None, 123456, "１２３４５６", "-12345"])
def test_codigo_de_formato_invalido_e_recusado(codigo):
    assert not verificar_totp(SEGREDO_RFC, codigo, instante=1_000_000)


def test_passo_devolvido_permite_bloquear_reuso():
    codigo = codigo_totp(SEGREDO_RFC, 1_000_000)
    passo = encontrar_passo_valido(SEGREDO_RFC, codigo, instante=1_000_000)
    assert passo == 1_000_000 // 30


def test_segredo_gerado_e_aleatorio_e_decodificavel():
    a, b = gerar_segredo(), gerar_segredo()
    assert a != b and len(a) == 32
    assert verificar_totp(a, codigo_totp(a, 5_000_000), instante=5_000_000)


@pytest.mark.parametrize("segredo", ["", "!!!", None, 123, "AAAA"])
def test_segredo_invalido_levanta_validacao_error(segredo):
    with pytest.raises(ValidacaoError):
        codigo_totp(segredo, 1_000_000)


def test_uri_de_provisionamento_tem_os_campos_esperados():
    uri = uri_provisionamento(SEGREDO_RFC, "ana@orion.com")
    assert uri.startswith("otpauth://totp/SentinelTrade%3Aana%40orion.com?")
    assert "secret=" + SEGREDO_RFC in uri and "issuer=SentinelTrade" in uri
