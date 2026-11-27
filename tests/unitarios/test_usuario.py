"""Usuários, perfis, permissões e bloqueio de login (TC-RF03, TC-RN12, TC-RN15)."""
from datetime import datetime, timedelta

import pytest

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.usuario import (
    DURACAO_BLOQUEIO, MAX_TENTATIVAS, Administrador, AnalistaRisco, Auditor, Investidor, Perfil, Permissao,
    Usuario,
)

AGORA = datetime(2026, 11, 10, 12, 0, 0)


def investidor(**kw):
    base = dict(id_usuario=1, nome="Ana Souza", email="Ana@Orion.com", hash_senha="scrypt$x")
    base.update(kw)
    return Investidor(**base)


def analista(**kw):
    base = dict(id_usuario=4, nome="Rita Lima", email="rita@orion.com", hash_senha="scrypt$x")
    base.update(kw)
    return AnalistaRisco(**base)


# ---------- criação e validação ----------
def test_usuario_e_abstrato():
    with pytest.raises(TypeError):
        Usuario(1, "Ana", "a@b.com", "h")  # type: ignore[abstract]


def test_email_e_normalizado_para_minusculas():
    assert investidor().email == "ana@orion.com"


@pytest.mark.parametrize("email", ["", "semarroba", "a@b", "a b@c.com", "@c.com", None, 5])
def test_email_invalido_e_recusado(email):
    with pytest.raises(ValidacaoError):
        investidor(email=email)


@pytest.mark.parametrize("campo,valor", [("id_usuario", 0), ("id_usuario", True), ("nome", "  "), ("nome", "x" * 101), ("hash_senha", "")])
def test_campos_invalidos_sao_recusados(campo, valor):
    with pytest.raises(ValidacaoError):
        investidor(**{campo: valor})


def test_hash_da_senha_nao_aparece_no_repr():
    u = investidor(hash_senha="segredo-do-hash-123")
    assert "segredo-do-hash-123" not in repr(u)
    assert "ana@orion.com" in repr(u)


@pytest.mark.parametrize("atributo", ["id", "nome", "email", "hash_senha", "tentativas_falhas", "bloqueado_ate"])
def test_atributos_nao_podem_ser_alterados_de_fora(atributo):
    with pytest.raises(AttributeError):
        setattr(investidor(), atributo, "x")


# ---------- perfis e permissões (RN15) ----------
def test_perfis_corretos():
    assert investidor().perfil is Perfil.INVESTIDOR
    assert Administrador(2, "Beto", "b@orion.com", "h").perfil is Perfil.ADMINISTRADOR
    assert Auditor(3, "Cris", "c@orion.com", "h").perfil is Perfil.AUDITOR
    assert analista().perfil is Perfil.ANALISTA_RISCO


def test_tc_rn15_investidor_envia_e_cancela_ordens():
    u = investidor()
    for p in (Permissao.ENVIAR_ORDEM, Permissao.CANCELAR_ORDEM, Permissao.CONSULTAR_CARTEIRA):
        assert u.tem_permissao(p)


def test_tc_rn15_administrador_nao_envia_ordem_em_nome_do_investidor():
    adm = Administrador(2, "Beto", "b@orion.com", "h")
    assert adm.tem_permissao(Permissao.GERIR_INVESTIDORES)
    assert adm.tem_permissao(Permissao.GERIR_ATIVOS)
    assert adm.tem_permissao(Permissao.GERIR_LIMITES_RISCO)
    assert not adm.tem_permissao(Permissao.ENVIAR_ORDEM)
    with pytest.raises(AutorizacaoError):
        adm.exigir_permissao(Permissao.ENVIAR_ORDEM)


def test_tc_rn15_auditor_so_consulta_auditoria():
    aud = Auditor(3, "Cris", "c@orion.com", "h")
    assert aud.permissoes == frozenset({Permissao.CONSULTAR_AUDITORIA})
    for p in set(Permissao) - {Permissao.CONSULTAR_AUDITORIA}:
        assert not aud.tem_permissao(p)


def test_tc_rf03_investidor_nao_gere_nem_audita():
    u = investidor()
    for p in (Permissao.GERIR_INVESTIDORES, Permissao.GERIR_ATIVOS, Permissao.GERIR_LIMITES_RISCO,
              Permissao.ACOMPANHAR_ORDENS_RISCO, Permissao.CONSULTAR_AUDITORIA):
        with pytest.raises(AutorizacaoError):
            u.exigir_permissao(p)


def test_tc_rf18_analista_ajusta_limites_e_acompanha_ordens_de_risco():
    a = analista()
    assert a.permissoes == frozenset({Permissao.GERIR_LIMITES_RISCO, Permissao.ACOMPANHAR_ORDENS_RISCO})
    for p in (Permissao.GERIR_LIMITES_RISCO, Permissao.ACOMPANHAR_ORDENS_RISCO):
        a.exigir_permissao(p)


@pytest.mark.parametrize("permissao", [
    Permissao.ENVIAR_ORDEM, Permissao.CANCELAR_ORDEM, Permissao.CONSULTAR_CARTEIRA, Permissao.GERIR_ATIVOS,
    Permissao.GERIR_INVESTIDORES, Permissao.CONSULTAR_AUDITORIA,
])
def test_tc_rn15_analista_nao_tem_permissoes_alheias_ao_risco(permissao):
    a = analista()
    assert not a.tem_permissao(permissao)
    with pytest.raises(AutorizacaoError):
        a.exigir_permissao(permissao)


def test_tc_rn19_gestao_de_limites_so_para_administrador_e_analista():
    com_limites = {u.perfil for u in (investidor(), Administrador(2, "B", "b@orion.com", "h"), analista(),
                                      Auditor(4, "D", "d@orion.com", "h"))
                   if u.tem_permissao(Permissao.GERIR_LIMITES_RISCO)}
    assert com_limites == {Perfil.ADMINISTRADOR, Perfil.ANALISTA_RISCO}


def test_erro_de_autorizacao_nao_vaza_detalhe_ao_usuario():
    with pytest.raises(AutorizacaoError) as info:
        investidor().exigir_permissao(Permissao.CONSULTAR_AUDITORIA)
    assert "AUDITORIA" not in info.value.mensagem_usuario
    assert "AUDITORIA" in info.value.detalhe


def test_toda_permissao_pertence_a_algum_perfil():
    todas = set()
    for u in (investidor(), Administrador(2, "B", "b@orion.com", "h"), analista(),
              Auditor(3, "C", "c@orion.com", "h")):
        todas |= u.permissoes
    assert todas == set(Permissao)


# ---------- bloqueio por tentativas (RN12) ----------
def test_tc_rn12_bloqueia_na_quinta_falha():
    u = investidor()
    for _ in range(MAX_TENTATIVAS - 1):
        u.registrar_falha_login(AGORA)
        assert not u.esta_bloqueado(AGORA)
    u.registrar_falha_login(AGORA)
    assert u.esta_bloqueado(AGORA)
    assert u.bloqueado_ate == AGORA + DURACAO_BLOQUEIO


def test_tc_rn12_bloqueio_expira():
    u = investidor()
    for _ in range(MAX_TENTATIVAS):
        u.registrar_falha_login(AGORA)
    assert u.esta_bloqueado(AGORA + DURACAO_BLOQUEIO - timedelta(seconds=1))
    assert not u.esta_bloqueado(AGORA + DURACAO_BLOQUEIO)


def test_tc_rn12_falhas_durante_o_bloqueio_nao_o_prolongam():
    u = investidor()
    for _ in range(MAX_TENTATIVAS):
        u.registrar_falha_login(AGORA)
    fim = u.bloqueado_ate
    u.registrar_falha_login(AGORA + timedelta(minutes=5))
    assert u.bloqueado_ate == fim


def test_apos_expirar_o_contador_recomeca_do_zero():
    u = investidor()
    for _ in range(MAX_TENTATIVAS):
        u.registrar_falha_login(AGORA)
    depois = AGORA + DURACAO_BLOQUEIO + timedelta(seconds=1)
    for _ in range(MAX_TENTATIVAS - 1):
        u.registrar_falha_login(depois)
    assert not u.esta_bloqueado(depois)
    u.registrar_falha_login(depois)
    assert u.esta_bloqueado(depois)


def test_sucesso_zera_o_contador():
    u = investidor()
    for _ in range(MAX_TENTATIVAS - 1):
        u.registrar_falha_login(AGORA)
    u.registrar_sucesso_login(AGORA)
    assert u.tentativas_falhas == 0
    for _ in range(MAX_TENTATIVAS - 1):
        u.registrar_falha_login(AGORA)
    assert not u.esta_bloqueado(AGORA)


def test_tc_rn12_login_com_sucesso_em_conta_bloqueada_e_recusado():
    u = investidor()
    for _ in range(MAX_TENTATIVAS):
        u.registrar_falha_login(AGORA)
    with pytest.raises(AutorizacaoError):
        u.registrar_sucesso_login(AGORA)


def test_estado_de_bloqueio_pode_ser_restaurado_do_banco():
    u = investidor(tentativas_falhas=3, bloqueado_ate=AGORA + timedelta(minutes=1))
    assert u.tentativas_falhas == 3 and u.esta_bloqueado(AGORA)


@pytest.mark.parametrize("tentativas", [-1, True, 1.5])
def test_tentativas_restauradas_invalidas_sao_recusadas(tentativas):
    with pytest.raises(ValidacaoError):
        investidor(tentativas_falhas=tentativas)
