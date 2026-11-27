"""AuthService: senha, MFA, bloqueio, sessão e perfis (TC-RF01, TC-RF02, TC-RN12, TC-RN15, TC-RNF01)."""
import logging

import pytest

from sentinel.dominio.excecoes import AutenticacaoError, AutorizacaoError, ValidacaoError
from sentinel.dominio.integridade_auditoria import verificar_cadeia
from sentinel.dominio.usuario import Permissao
from sentinel.repositorios.auditoria_repositorio import AuditoriaRepositorio
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.seguranca.mfa import codigo_totp
from sentinel.servicos.auth_service import DURACAO_SESSAO, DURACAO_SESSAO_PENDENTE, AuthService
from tests.integracao._fabricas import Relogio

SENHA = "Senha-forte-123"


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def auth(conn, relogio):
    return AuthService(conn, relogio=relogio)


@pytest.fixture
def ana(auth):
    return auth.criar_usuario_inicial("Ana", "ana@orion.example", SENHA, "INVESTIDOR")


def codigo(cadastro, relogio):
    return codigo_totp(cadastro.segredo_mfa, relogio().timestamp())


def login_completo(auth, cadastro, relogio, senha=SENHA):
    pendente = auth.autenticar_senha(cadastro.usuario.email, senha)
    return auth.validar_mfa(pendente.token, codigo(cadastro, relogio))


def eventos(conn, acao=None):
    return [r for r in AuditoriaRepositorio(conn).listar(limite=500) if acao is None or r.acao == acao]


# ---------- cadastro ----------
def test_cadastro_de_investidor_cria_conta_segredo_e_guarda_so_o_hash(auth, conn, ana):
    assert ContaRepositorio(conn).obter(ana.usuario.id).saldo_disponivel_centavos == 0
    assert UsuarioRepositorio(conn).obter_segredo_mfa(ana.usuario.id) == ana.segredo_mfa
    assert ana.uri_provisionamento.startswith("otpauth://totp/")
    assert SENHA not in ana.usuario.hash_senha and ana.usuario.hash_senha.startswith("scrypt$")
    assert eventos(conn, "USUARIO_CRIADO")


@pytest.mark.parametrize("perfil", ["ADMINISTRADOR", "ANALISTA_RISCO", "AUDITOR"])
def test_perfis_que_nao_investem_nao_ganham_conta(auth, conn, perfil):
    cadastro = auth.criar_usuario_inicial("Fulano", "fulano@orion.example", SENHA, perfil)
    assert ContaRepositorio(conn).obter(cadastro.usuario.id) is None


@pytest.mark.parametrize("senha", ["curta1", "somente-letras-aqui", "1234567890123", "x" * 129 + "1"])
def test_senha_fraca_e_recusada_e_nada_e_criado(auth, conn, senha):
    with pytest.raises(ValidacaoError):
        auth.criar_usuario_inicial("Ana", "ana@orion.example", senha, "INVESTIDOR")
    assert conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 0


def test_cadastro_com_email_repetido_desfaz_tudo(auth, conn, ana):
    with pytest.raises(ValidacaoError):
        auth.criar_usuario_inicial("Outra", "ANA@orion.example", SENHA, "INVESTIDOR")
    assert conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM mfa_segredos").fetchone()[0] == 1


def test_tc_rn15_administrador_cadastra_usuario(auth, relogio):
    adm = auth.criar_usuario_inicial("Adm", "adm@orion.example", SENHA, "ADMINISTRADOR")
    novo = auth.cadastrar_usuario(adm.usuario, "Beto", "beto@orion.example", SENHA, "INVESTIDOR")
    assert novo.usuario.email == "beto@orion.example"


@pytest.mark.parametrize("perfil", ["INVESTIDOR", "AUDITOR", "ANALISTA_RISCO"])
def test_tc_rn15_outros_perfis_nao_cadastram_usuarios(auth, conn, perfil):
    intruso = auth.criar_usuario_inicial("X", "x@orion.example", SENHA, perfil)
    with pytest.raises(AutorizacaoError):
        auth.cadastrar_usuario(intruso.usuario, "Y", "y@orion.example", SENHA, "ADMINISTRADOR")
    assert UsuarioRepositorio(conn).obter_por_email("y@orion.example") is None
    assert eventos(conn, "ACESSO_NEGADO")


def test_cadastro_sem_solicitante_e_negado(auth):
    with pytest.raises(AutorizacaoError):
        auth.cadastrar_usuario(None, "Y", "y@orion.example", SENHA, "INVESTIDOR")


# ---------- login completo ----------
def test_tc_rf01_rf02_login_com_senha_e_mfa_da_acesso(auth, ana, relogio):
    sessao = login_completo(auth, ana, relogio)
    assert sessao.perfil.value == "INVESTIDOR" and sessao.expira_em == relogio() + DURACAO_SESSAO
    assert auth.obter_usuario(sessao.token).id == ana.usuario.id


def test_tc_rf02_so_a_senha_nao_da_acesso(auth, ana):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    with pytest.raises(AutenticacaoError):
        auth.obter_usuario(pendente.token)
    with pytest.raises(AutenticacaoError):
        auth.autorizar(pendente.token, Permissao.CONSULTAR_CARTEIRA)


def test_login_nao_diferencia_maiusculas_no_email(auth, ana, relogio):
    pendente = auth.autenticar_senha("  ANA@Orion.Example ", SENHA)
    assert auth.validar_mfa(pendente.token, codigo(ana, relogio)).usuario_id == ana.usuario.id


def test_login_completo_e_auditado_sem_segredos(auth, conn, ana, relogio):
    login_completo(auth, ana, relogio)
    texto = " ".join(str(r) for r in eventos(conn))
    assert SENHA not in texto and ana.segredo_mfa not in texto and codigo(ana, relogio) not in texto
    assert [r.acao for r in reversed(eventos(conn))][-2:] == ["LOGIN", "MFA"]


# ---------- falhas de senha ----------
def test_tc_rf01_senha_errada_e_usuario_inexistente_dao_a_mesma_resposta(auth, ana):
    erros = []
    for email, senha in [("ana@orion.example", "Errada-123456"), ("nao@existe.example", SENHA), (None, SENHA),
                         ("ana@orion.example", None), ("", ""), ("a" * 400 + "@x.example", SENHA)]:
        with pytest.raises(AutenticacaoError) as info:
            auth.autenticar_senha(email, senha)
        erros.append((info.value.mensagem_usuario, info.value.codigo))
    assert len(set(erros)) == 1


def test_email_digitado_nao_vai_para_a_auditoria(auth, conn, ana):
    with pytest.raises(AutenticacaoError):
        auth.autenticar_senha("alguem.estranho@x.example", SENHA)
    assert "estranho" not in " ".join(str(r) for r in eventos(conn))


def test_senha_gigante_e_recusada_sem_ser_processada(auth, ana):
    with pytest.raises(AutenticacaoError):
        auth.autenticar_senha("ana@orion.example", "A1" * 5_000_000)


# ---------- falhas de MFA ----------
@pytest.mark.parametrize("errado", ["000000", "12345", "abcdef", "1234567", "", None, 123456, "١٢٣٤٥٦"])
def test_tc_rf02_codigo_incorreto_e_recusado(auth, ana, errado):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, errado)


def test_codigo_de_outro_usuario_nao_vale(auth, ana, relogio):
    beto = auth.criar_usuario_inicial("Beto", "beto@orion.example", SENHA, "INVESTIDOR")
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, codigo(beto, relogio))


def test_errar_o_mfa_invalida_a_sessao_pendente(auth, ana, relogio):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, "000000")
    with pytest.raises(AutenticacaoError):  # mesmo com o código certo: é preciso refazer a senha
        auth.validar_mfa(pendente.token, codigo(ana, relogio))


def test_sessao_pendente_so_vale_uma_vez(auth, ana, relogio):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    auth.validar_mfa(pendente.token, codigo(ana, relogio))
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, codigo(ana, relogio))


def test_tc_rf02_anti_replay_mesmo_codigo_nao_vale_duas_vezes(auth, ana, relogio):
    login_completo(auth, ana, relogio)
    with pytest.raises(AutenticacaoError):
        login_completo(auth, ana, relogio)  # mesmo instante, mesmo código
    relogio.avancar(seconds=60)
    assert login_completo(auth, ana, relogio).token  # código novo funciona


@pytest.mark.parametrize("token", [None, "", "inventado", 123, "x" * 500, b"bytes"])
def test_mfa_com_token_invalido_e_recusado(auth, ana, token):
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(token, "123456")


def test_token_de_sessao_completa_nao_serve_como_pendente(auth, ana, relogio):
    sessao = login_completo(auth, ana, relogio)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(sessao.token, "123456")


def test_usuario_sem_segredo_de_mfa_nao_entra(auth, conn, ana):
    conn.execute("DELETE FROM mfa_segredos")
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, "123456")


# ---------- bloqueio (RN12) ----------
def test_tc_rn12_cinco_senhas_erradas_bloqueiam_a_conta(auth, conn, ana, relogio):
    for _ in range(5):
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha("ana@orion.example", "Errada-123456")
    with pytest.raises(AutenticacaoError):  # agora nem a senha certa entra
        auth.autenticar_senha("ana@orion.example", SENHA)
    assert eventos(conn, "BLOQUEIO_CONTA")
    assert UsuarioRepositorio(conn).obter_por_email("ana@orion.example").esta_bloqueado(relogio())


def test_tc_rn12_bloqueio_termina_depois_de_15_minutos(auth, ana, relogio):
    for _ in range(5):
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha("ana@orion.example", "Errada-123456")
    relogio.avancar(minutes=14)
    with pytest.raises(AutenticacaoError):
        auth.autenticar_senha("ana@orion.example", SENHA)
    relogio.avancar(minutes=2)
    assert login_completo(auth, ana, relogio).token


def test_quatro_erros_nao_bloqueiam_e_o_sucesso_zera_a_contagem(auth, conn, ana, relogio):
    for _ in range(4):
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha("ana@orion.example", "Errada-123456")
    login_completo(auth, ana, relogio)
    assert UsuarioRepositorio(conn).obter_por_email("ana@orion.example").tentativas_falhas == 0


def test_tc_rn12_erros_de_mfa_tambem_contam_para_o_bloqueio(auth, ana, relogio):
    for _ in range(5):
        pendente = auth.autenticar_senha("ana@orion.example", SENHA)
        with pytest.raises(AutenticacaoError):
            auth.validar_mfa(pendente.token, "000000")
    with pytest.raises(AutenticacaoError):
        auth.autenticar_senha("ana@orion.example", SENHA)


def test_conta_bloqueada_depois_da_senha_nao_conclui_o_mfa(auth, conn, ana, relogio):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    usuario = UsuarioRepositorio(conn).obter_por_email("ana@orion.example")
    for _ in range(5):
        usuario.registrar_falha_login(relogio())
    UsuarioRepositorio(conn).salvar_estado_login(usuario)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, codigo(ana, relogio))


# ---------- sessão ----------
def test_sessao_completa_expira(auth, ana, relogio):
    sessao = login_completo(auth, ana, relogio)
    relogio.avancar(minutes=29)
    assert auth.obter_usuario(sessao.token)
    relogio.avancar(minutes=2)
    with pytest.raises(AutenticacaoError):
        auth.obter_usuario(sessao.token)


def test_sessao_pendente_expira(auth, ana, relogio):
    pendente = auth.autenticar_senha("ana@orion.example", SENHA)
    relogio.avancar(seconds=int(DURACAO_SESSAO_PENDENTE.total_seconds()) + 1)
    with pytest.raises(AutenticacaoError):
        auth.validar_mfa(pendente.token, codigo(ana, relogio))


def test_logout_encerra_a_sessao_e_e_idempotente(auth, conn, ana, relogio):
    sessao = login_completo(auth, ana, relogio)
    auth.encerrar_sessao(sessao.token)
    auth.encerrar_sessao(sessao.token)
    auth.encerrar_sessao(None)
    auth.encerrar_sessao("desconhecido")
    with pytest.raises(AutenticacaoError):
        auth.obter_usuario(sessao.token)
    assert len(eventos(conn, "LOGOUT")) == 1


@pytest.mark.parametrize("token", [None, "", "inventado", 5, "x" * 500])
def test_token_de_sessao_invalido_e_recusado(auth, ana, token):
    with pytest.raises(AutenticacaoError):
        auth.obter_usuario(token)


def test_duas_sessoes_do_mesmo_usuario_sao_independentes(auth, ana, relogio):
    s1 = login_completo(auth, ana, relogio)
    relogio.avancar(seconds=60)
    s2 = login_completo(auth, ana, relogio)
    auth.encerrar_sessao(s1.token)
    assert auth.obter_usuario(s2.token).id == ana.usuario.id


# ---------- autorização por perfil ----------
def test_tc_rn15_autorizar_permite_o_investidor_e_barra_o_administrador(auth, conn, ana, relogio):
    sessao_ana = login_completo(auth, ana, relogio)
    assert auth.autorizar(sessao_ana.token, Permissao.ENVIAR_ORDEM).id == ana.usuario.id
    adm = auth.criar_usuario_inicial("Adm", "adm@orion.example", SENHA, "ADMINISTRADOR")
    sessao_adm = login_completo(auth, adm, relogio)
    with pytest.raises(AutorizacaoError):
        auth.autorizar(sessao_adm.token, Permissao.ENVIAR_ORDEM)
    negado = eventos(conn, "ACESSO_NEGADO")
    assert negado and negado[0].usuario_id == adm.usuario.id


def test_autorizar_sem_sessao_e_erro_de_autenticacao(auth):
    with pytest.raises(AutenticacaoError):
        auth.autorizar("inventado", Permissao.ENVIAR_ORDEM)


# ---------- log e trilha ----------
def test_logs_nao_contem_senha_nem_email(auth, ana):
    registros = []

    class Coletor(logging.Handler):
        def emit(self, record):
            registros.append(record.getMessage())

    log = logging.getLogger("sentinel.auth")
    coletor = Coletor()
    log.addHandler(coletor)
    log.setLevel(logging.DEBUG)
    try:
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha("ana@orion.example", "Errada-Secreta-9")
    finally:
        log.removeHandler(coletor)
    texto = " ".join(registros)
    assert registros and "Errada-Secreta-9" not in texto and "ana@orion" not in texto


def test_trilha_de_auditoria_continua_integra_depois_de_tudo(auth, conn, ana, relogio):
    login_completo(auth, ana, relogio)
    for _ in range(5):
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha("ana@orion.example", "Errada-123456")
    resultado = verificar_cadeia(AuditoriaRepositorio(conn).percorrer())
    assert resultado.integra and resultado.total_verificados >= 8
