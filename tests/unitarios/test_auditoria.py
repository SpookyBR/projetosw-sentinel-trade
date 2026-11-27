"""Domínio da auditoria: hash, sanitização e correlação (TC-RF10, TC-RNF03, TC-RNF15)."""
import json

import pytest

from sentinel.dominio.auditoria import (TAMANHO_MAX_DETALHE, calcular_hash, sanitizar_detalhe, validar_correlacao)
from sentinel.dominio.excecoes import ValidacaoError

CAMPOS = (None, "2026-11-10T12:00:00+00:00", 7, "LOGIN", "SUCESSO", "corr-1", "{}")


def test_hash_e_deterministico_e_tem_64_hex():
    h = calcular_hash(*CAMPOS)
    assert h == calcular_hash(*CAMPOS)
    assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)


@pytest.mark.parametrize("posicao, novo", [
    (0, "a" * 64), (1, "2026-11-10T12:00:01+00:00"), (2, 8), (2, None), (3, "MFA"),
    (4, "FALHA"), (5, "corr-2"), (6, None), (6, "{\"x\":1}"),
])
def test_mudar_qualquer_campo_muda_o_hash(posicao, novo):
    campos = list(CAMPOS)
    campos[posicao] = novo
    assert calcular_hash(*campos) != calcular_hash(*CAMPOS)


def test_campos_vizinhos_nao_se_confundem():
    """Mover texto de um campo para o seguinte não pode gerar o mesmo hash (por isso a lista JSON)."""
    a = calcular_hash(None, "t", 1, "LOGIN", "SUCESSO", "ab", "c")
    b = calcular_hash(None, "t", 1, "LOGIN", "SUCESSO", "a", "bc")
    assert a != b


def test_detalhe_dict_vira_json_ordenado():
    assert sanitizar_detalhe({"b": 1, "a": 2}) == '{"a": 2, "b": 1}'


@pytest.mark.parametrize("chave", ["senha", "SENHA_nova", "hash_senha", "segredo_mfa", "codigo", "Token", "token_sessao"])
def test_chaves_sensiveis_sao_mascaradas(chave):
    texto = sanitizar_detalhe({chave: "valor-secreto", "ok": "visivel"})
    assert "valor-secreto" not in texto and "visivel" in texto and "***" in texto


def test_mascara_vale_para_dados_aninhados():
    texto = sanitizar_detalhe({"externo": {"senha": "segredo-1"}, "lista": [{"token": "t-2"}]})
    assert "segredo-1" not in texto and "t-2" not in texto


def test_quebra_de_linha_em_texto_puro_nao_forja_linha_de_log():
    texto = sanitizar_detalhe("falha\n2026-11-10 LOGIN SUCESSO admin\r\x00fim")
    assert "\n" not in texto and "\r" not in texto and "\x00" not in texto


def test_quebra_de_linha_em_dict_e_escapada_pelo_json():
    texto = sanitizar_detalhe({"motivo": "a\nb"})
    assert "\n" not in texto and json.loads(texto) == {"motivo": "a\nb"}


def test_detalhe_longo_e_truncado():
    texto = sanitizar_detalhe("x" * 5000)
    assert len(texto) == TAMANHO_MAX_DETALHE and texto.endswith("...")


@pytest.mark.parametrize("invalido", [123, 1.5, ["lista"], object()])
def test_detalhe_de_tipo_inesperado_e_recusado(invalido):
    with pytest.raises(ValidacaoError):
        sanitizar_detalhe(invalido)


def test_detalhe_none_continua_none():
    assert sanitizar_detalhe(None) is None


@pytest.mark.parametrize("valido", ["abc123", "a-b_c", "A" * 64])
def test_correlacao_valida(valido):
    assert validar_correlacao(valido) == valido


@pytest.mark.parametrize("invalido", ["", "a b", "a\nb", "a;b", "A" * 65, None, 5, "x'--"])
def test_correlacao_invalida_e_recusada(invalido):
    with pytest.raises(ValidacaoError):
        validar_correlacao(invalido)
