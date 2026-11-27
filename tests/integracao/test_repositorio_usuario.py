"""UsuarioRepositorio: cadastro, busca, bloqueio de login e segredo de MFA (TC-RF01, TC-RF02, TC-RN12, TC-RNF01)."""
from datetime import timedelta

import pytest

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor, Investidor
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from tests.integracao._fabricas import AGORA, novo_usuario


def test_tc_rf01_inserir_e_obter_por_id_e_por_email(conn):
    criado = novo_usuario(conn, email="Ana@Orion.Example")
    repo = UsuarioRepositorio(conn)
    assert isinstance(criado, Investidor) and criado.email == "ana@orion.example"
    assert repo.obter_por_id(criado.id).email == "ana@orion.example"
    assert repo.obter_por_email("ANA@orion.example").id == criado.id  # sem diferenciar maiúsculas


@pytest.mark.parametrize("perfil, classe", [("INVESTIDOR", Investidor), ("ADMINISTRADOR", Administrador), ("ANALISTA_RISCO", AnalistaRisco), ("AUDITOR", Auditor)])
def test_perfil_gravado_volta_como_a_classe_certa(conn, perfil, classe):
    usuario = novo_usuario(conn, perfil=perfil)
    assert type(UsuarioRepositorio(conn).obter_por_id(usuario.id)) is classe


def test_email_duplicado_e_recusado_com_mensagem_segura(conn):
    novo_usuario(conn, email="ana@orion.example")
    with pytest.raises(ValidacaoError, match="já cadastrado"):
        novo_usuario(conn, email="ANA@orion.example")


@pytest.mark.parametrize("perfil", ["ROOT", "", None, "investidor"])
def test_perfil_invalido_e_recusado(conn, perfil):
    with pytest.raises(ValidacaoError):
        novo_usuario(conn, perfil=perfil)


@pytest.mark.parametrize("email", ["sem-arroba", "", "a@b", "x" * 300 + "@orion.example"])
def test_email_invalido_e_recusado_antes_do_banco(conn, email):
    with pytest.raises(ValidacaoError):
        novo_usuario(conn, email=email)


def test_busca_inexistente_ou_de_tipo_errado_devolve_none(conn):
    repo = UsuarioRepositorio(conn)
    assert repo.obter_por_id(999) is None
    assert repo.obter_por_email("ninguem@orion.example") is None
    assert repo.obter_por_email(None) is None
    assert repo.obter_por_email(123) is None


def test_tc_rn12_estado_de_bloqueio_e_gravado_e_lido(conn):
    repo = UsuarioRepositorio(conn)
    usuario = novo_usuario(conn)
    for _ in range(5):
        usuario.registrar_falha_login(AGORA)
    repo.salvar_estado_login(usuario)
    lido = repo.obter_por_id(usuario.id)
    assert lido.esta_bloqueado(AGORA)
    assert lido.bloqueado_ate == AGORA + timedelta(minutes=15)
    assert not lido.esta_bloqueado(AGORA + timedelta(minutes=16))


def test_tentativas_parciais_sao_gravadas(conn):
    repo = UsuarioRepositorio(conn)
    usuario = novo_usuario(conn)
    usuario.registrar_falha_login(AGORA)
    usuario.registrar_falha_login(AGORA)
    repo.salvar_estado_login(usuario)
    assert repo.obter_por_id(usuario.id).tentativas_falhas == 2


def test_hash_da_senha_nao_aparece_na_representacao_do_usuario(conn):
    assert "scrypt" not in repr(novo_usuario(conn))


def test_tc_rf02_segredo_mfa_e_gravado_e_lido(conn):
    repo = UsuarioRepositorio(conn)
    usuario = novo_usuario(conn)
    assert repo.obter_segredo_mfa(usuario.id) is None
    repo.salvar_segredo_mfa(usuario.id, "JBSWY3DPEHPK3PXP")
    assert repo.obter_segredo_mfa(usuario.id) == "JBSWY3DPEHPK3PXP"


def test_trocar_o_segredo_zera_o_anti_replay(conn):
    repo = UsuarioRepositorio(conn)
    usuario = novo_usuario(conn)
    repo.salvar_segredo_mfa(usuario.id, "JBSWY3DPEHPK3PXP")
    assert repo.registrar_passo_mfa(usuario.id, 100)
    repo.salvar_segredo_mfa(usuario.id, "GEZDGNBVGY3TQOJQ")
    assert repo.registrar_passo_mfa(usuario.id, 100)


def test_anti_replay_so_aceita_passo_maior_que_o_ultimo(conn):
    repo = UsuarioRepositorio(conn)
    usuario = novo_usuario(conn)
    repo.salvar_segredo_mfa(usuario.id, "JBSWY3DPEHPK3PXP")
    assert repo.registrar_passo_mfa(usuario.id, 100) is True
    assert repo.registrar_passo_mfa(usuario.id, 100) is False  # mesmo código de novo
    assert repo.registrar_passo_mfa(usuario.id, 99) is False   # passo antigo
    assert repo.registrar_passo_mfa(usuario.id, 101) is True


def test_segredo_invalido_e_recusado(conn):
    usuario = novo_usuario(conn)
    with pytest.raises(ValidacaoError):
        UsuarioRepositorio(conn).salvar_segredo_mfa(usuario.id, "   ")
