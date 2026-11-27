"""Entradas abusivas: injeção de SQL, texto gigante e forja de log (TC-RNF01, pergunta DevSecOps do enunciado)."""
import pytest

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.excecoes import AutenticacaoError, ValidacaoError
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.auditoria_repositorio import AuditoriaRepositorio
from sentinel.repositorios.notificacao_repositorio import NotificacaoRepositorio
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.auth_service import AuthService
from tests.integracao._fabricas import AGORA, HASH_FALSO, Relogio, nova_ordem_compra, novo_usuario

INJECOES = ["' OR '1'='1", "x'; DROP TABLE usuarios; --", "\" OR \"\"=\"", "1; DELETE FROM ordens",
            "' UNION SELECT hash_senha FROM usuarios --", "ana@orion.example' --", "%", "_", "\\"]
TABELAS = {"usuarios", "mfa_segredos", "contas", "ativos", "posicoes", "limites_risco", "cotacoes", "ordens",
           "execucoes", "fila_ordens", "auditoria", "notificacoes", "estado_sistema", "reservas"}


def tabelas(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


@pytest.mark.parametrize("injecao", INJECOES)
def test_busca_de_usuario_por_email_malicioso_nao_acha_nem_quebra(conn, injecao):
    novo_usuario(conn)
    assert UsuarioRepositorio(conn).obter_por_email(injecao) is None
    assert tabelas(conn) == TABELAS


@pytest.mark.parametrize("injecao", INJECOES)
def test_login_com_injecao_no_email_ou_na_senha_e_recusado(conn, injecao):
    auth = AuthService(conn, relogio=Relogio())
    auth.criar_usuario_inicial("Ana", "ana@orion.example", "Senha-forte-123", "INVESTIDOR")
    for email, senha in [(injecao, "Senha-forte-123"), ("ana@orion.example", injecao)]:
        with pytest.raises(AutenticacaoError):
            auth.autenticar_senha(email, senha)
    assert tabelas(conn) == TABELAS
    assert conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 1


@pytest.mark.parametrize("injecao", INJECOES)
def test_ticker_malicioso_e_barrado_pela_allowlist(conn, injecao):
    with pytest.raises(ValidacaoError):
        AtivoRepositorio(conn).obter(injecao)
    assert tabelas(conn) == TABELAS


@pytest.mark.parametrize("injecao", INJECOES)
def test_texto_malicioso_e_gravado_como_dado_e_nao_executado(conn, injecao):
    """Nome, chave de idempotência e mensagem aceitam o texto, mas ele vira só dado."""
    ana = UsuarioRepositorio(conn).inserir(injecao[:100] or "x", "ana@orion.example", HASH_FALSO, "INVESTIDOR", AGORA)
    assert UsuarioRepositorio(conn).obter_por_id(ana.id).nome == injecao.strip()[:100]
    registro = OrdemRepositorio(conn).inserir(nova_ordem_compra(ana.id, chave=injecao[:64] or "k"), AGORA)
    assert registro.chave_idempotencia == injecao.strip()[:64]
    if injecao.strip():
        NotificacaoRepositorio(conn).inserir(ana.id, "ORDEM_EXECUTADA", injecao, AGORA)
        assert NotificacaoRepositorio(conn).listar_do_usuario(ana.id)[0].mensagem == injecao.strip()
    assert tabelas(conn) == TABELAS


@pytest.mark.parametrize("filtro", INJECOES)
def test_filtros_da_auditoria_sao_parametrizados(conn, filtro):
    AuditoriaService(conn, Relogio()).registrar("LOGIN", "SUCESSO", "c1")
    repo = AuditoriaRepositorio(conn)
    assert repo.listar(correlacao_id=filtro) == []
    assert repo.listar(acao=filtro) == []
    assert tabelas(conn) == TABELAS


def test_log_forjado_por_quebra_de_linha_no_detalhe_nao_funciona(conn):
    servico = AuditoriaService(conn, Relogio())
    r = servico.registrar("LOGIN", "FALHA", "c1", detalhe="tentativa\n2026-11-10T12:00:00 LOGIN SUCESSO admin")
    assert "\n" not in r.detalhe


@pytest.mark.parametrize("tamanho", [10_000, 1_000_000])
def test_detalhe_enorme_e_limitado(conn, tamanho):
    r = AuditoriaService(conn, Relogio()).registrar("LOGIN", "FALHA", "c1", detalhe="A" * tamanho)
    assert len(r.detalhe) <= 1000


def test_nome_e_mensagem_gigantes_sao_recusados(conn):
    with pytest.raises(ValidacaoError):
        UsuarioRepositorio(conn).inserir("N" * 10_000, "ana@orion.example", HASH_FALSO, "INVESTIDOR", AGORA)
    ana = novo_usuario(conn)
    with pytest.raises(ValidacaoError):
        NotificacaoRepositorio(conn).inserir(ana.id, "ORDEM_EXECUTADA", "M" * 100_000, AGORA)


@pytest.mark.parametrize("ticker", ["PETR4\x00", "PETR4\n", "ＰＥＴＲ４", "petr4; --", "PETR", "12345", " "])
def test_ticker_com_caracteres_estranhos_e_recusado(conn, ticker):
    with pytest.raises(ValidacaoError):
        AtivoRepositorio(conn).inserir(Ativo(ticker, "ACAO"))


def test_erro_de_login_nao_revela_detalhes_ao_usuario(conn):
    auth = AuthService(conn, relogio=Relogio())
    auth.criar_usuario_inicial("Ana", "ana@orion.example", "Senha-forte-123", "INVESTIDOR")
    with pytest.raises(AutenticacaoError) as info:
        auth.autenticar_senha("ana@orion.example", "Errada-123456")
    mensagem = info.value.mensagem_usuario
    assert "ana@" not in mensagem and "senha_incorreta" not in mensagem and "scrypt" not in mensagem
    assert mensagem == AutenticacaoError.mensagem_usuario  # sempre a mesma frase genérica
