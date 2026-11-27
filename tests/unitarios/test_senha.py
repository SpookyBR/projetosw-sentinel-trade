"""Senha: hash com sal, verificação e política (TC-RNF01, TC-RF02)."""
import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.seguranca.senha import gerar_hash, validar_politica_senha, verificar_senha

SENHA = "Orion-Capital-2026"


def test_tc_rnf01_hash_nao_contem_a_senha():
    h = gerar_hash(SENHA)
    assert SENHA not in h
    assert h.startswith("scrypt$")


def test_tc_rnf01_mesma_senha_gera_hashes_diferentes_por_causa_do_sal():
    assert gerar_hash(SENHA) != gerar_hash(SENHA)


def test_senha_correta_confere():
    assert verificar_senha(SENHA, gerar_hash(SENHA))


@pytest.mark.parametrize("tentativa", ["orion-capital-2026", SENHA + " ", "", "outra-senha-123"])
def test_senha_incorreta_nao_confere(tentativa):
    assert not verificar_senha(tentativa, gerar_hash(SENHA))


@pytest.mark.parametrize("armazenado", [
    "", "texto-qualquer", "scrypt$", "md5$1$1$1$AAAA$AAAA", "scrypt$x$8$1$AAAA$AAAA",
    "scrypt$16384$8$1$!!!$!!!", "scrypt$3$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA", None, 123,
])
def test_hash_malformado_devolve_false_sem_excecao(armazenado):
    assert verificar_senha(SENHA, armazenado) is False


@pytest.mark.parametrize("senha", [None, 123, b"bytes"])
def test_senha_de_tipo_errado_devolve_false(senha):
    assert verificar_senha(senha, gerar_hash(SENHA)) is False


def test_senha_com_acentos_e_emoji_funciona():
    senha = "Sênha-ção-🔒-2026"
    assert verificar_senha(senha, gerar_hash(senha))


@pytest.mark.parametrize("senha", ["curta1", "somenteletrasaqui", "1234567890123", "x" * 129 + "1", None, 12345678901])
def test_politica_recusa_senha_fraca_ou_invalida(senha):
    with pytest.raises(ValidacaoError):
        validar_politica_senha(senha)


def test_politica_aceita_senha_adequada():
    validar_politica_senha(SENHA)


def test_gerar_hash_recusa_senha_vazia():
    with pytest.raises(ValidacaoError):
        gerar_hash("")
