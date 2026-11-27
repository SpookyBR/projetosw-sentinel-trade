"""Script database/criar_banco.py: banco do zero e usuários de demonstração (TC-RNF07, TC-RNF01)."""
import importlib.util
import sys
from pathlib import Path

import pytest

from sentinel.dominio.excecoes import AutenticacaoError
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.seguranca.mfa import codigo_totp
from sentinel.seguranca.senha import validar_politica_senha
from sentinel.servicos.auth_service import AuthService
from tests.integracao._fabricas import Relogio

_CAMINHO = Path(__file__).resolve().parents[2] / "database" / "criar_banco.py"
_spec = importlib.util.spec_from_file_location("criar_banco", _CAMINHO)
criar_banco = importlib.util.module_from_spec(_spec)
sys.modules["criar_banco"] = criar_banco  # o @dataclass do script precisa achar o módulo aqui
_spec.loader.exec_module(criar_banco)


def test_senhas_geradas_cumprem_a_politica_e_variam():
    senhas = {criar_banco.gerar_senha() for _ in range(30)}
    assert len(senhas) == 30
    for senha in senhas:
        validar_politica_senha(senha)


def test_demo_cria_os_quatro_perfis_com_carteira_para_o_investidor(conn):
    criados, existentes = criar_banco.popular_demonstracao(conn, Relogio())
    assert existentes == [] and {c.perfil for c in criados} == {"INVESTIDOR", "ADMINISTRADOR", "ANALISTA_RISCO", "AUDITOR"}
    investidor = UsuarioRepositorio(conn).obter_por_email("investidor.demo@orion.example")
    assert ContaRepositorio(conn).obter(investidor.id).saldo_disponivel_centavos == criar_banco.SALDO_INICIAL_CENTAVOS
    assert LimiteRiscoRepositorio(conn).obter(investidor.id).max_por_operacao_centavos == criar_banco.LIMITE_POR_OPERACAO_CENTAVOS
    assert PosicaoRepositorio(conn).obter(investidor.id, "PETR4").quantidade_disponivel == 1000
    assert CotacaoRepositorio(conn).ultima("PETR4").preco_centavos == 3550


def test_credenciais_geradas_permitem_login_com_mfa(conn):
    relogio = Relogio()
    criados, _ = criar_banco.popular_demonstracao(conn, relogio)
    auth = AuthService(conn, relogio=relogio)
    for credencial in criados:
        pendente = auth.autenticar_senha(credencial.email, credencial.senha)
        sessao = auth.validar_mfa(pendente.token, codigo_totp(credencial.segredo_mfa, relogio().timestamp()))
        assert sessao.perfil.value == credencial.perfil
        relogio.avancar(seconds=60)


def test_rodar_de_novo_nao_duplica_nem_recria_senhas(conn):
    criar_banco.popular_demonstracao(conn, Relogio())
    criados, existentes = criar_banco.popular_demonstracao(conn, Relogio())
    assert criados == [] and len(existentes) == 4
    assert conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM contas").fetchone()[0] == 1


def test_senha_nao_aparece_no_repr_da_credencial_nem_no_banco(conn):
    criados, _ = criar_banco.popular_demonstracao(conn, Relogio())
    for c in criados:
        assert c.senha not in repr(c) and c.segredo_mfa not in repr(c)
        guardado = conn.execute("SELECT hash_senha FROM usuarios WHERE email = ?", (c.email,)).fetchone()[0]
        assert c.senha not in guardado


def test_credenciais_erradas_nao_entram_no_demo(conn):
    criar_banco.popular_demonstracao(conn, Relogio())
    with pytest.raises(AutenticacaoError):
        AuthService(conn, relogio=Relogio()).autenticar_senha("admin.demo@orion.example", "senha-de-chute-1")


def test_main_cria_o_arquivo_do_banco_e_e_idempotente(tmp_path):
    destino = tmp_path / "pasta" / "sentinel.db"
    assert criar_banco.main(["--caminho", str(destino), "--demo"]) == 0
    assert destino.exists()
    assert criar_banco.main(["--caminho", str(destino), "--demo"]) == 0  # idempotente
    from sentinel.infra.banco import conectar
    c = conectar(destino)
    assert c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 4
    assert c.execute("SELECT COUNT(*) FROM ativos").fetchone()[0] == 5
    c.close()
