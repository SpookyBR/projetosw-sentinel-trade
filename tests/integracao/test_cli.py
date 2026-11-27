"""CLI: menu inicial, login com senha e MFA, menu por perfil, saída segura (TC-RF02, TC-RF03, TC-RNF02, TC-RNF05)."""
import pytest

from sentinel.dominio.usuario import Permissao
from sentinel.interface.cli import AVISO_SIMULADO, CLI, Opcao

from ._cli import SENHA, Sessao


@pytest.fixture
def s():
    sessao = Sessao()
    yield sessao
    sessao.app.encerrar()


def test_menu_inicial_mostra_o_aviso_e_sai(s):
    tela = s.rodar(["0"], [])
    assert AVISO_SIMULADO in tela and "Até logo." in tela


@pytest.mark.parametrize("apelido,titulo", [("investidor", "Menu do Investidor"), ("admin", "Menu do Administrador"),
                                            ("analista", "Menu do Analista de Risco"), ("auditor", "Menu do Auditor")])
def test_tc_rf02_login_com_senha_e_mfa_abre_o_menu_do_perfil(s, apelido, titulo):
    entradas, segredos = s.login(apelido)
    tela = s.rodar(entradas + ["0", "0"], segredos)
    assert "Bem-vindo(a)" in tela and titulo in tela and "0 - Encerrar sessão" in tela
    acoes = [r["acao"] for r in s.app.conn.execute("SELECT acao FROM auditoria WHERE usuario_id = ?", (s.id(apelido),))]
    assert {"LOGIN", "MFA", "LOGOUT"} <= set(acoes)


def test_senha_errada_mostra_mensagem_unica(s):
    entradas, _ = s.login("investidor")
    tela = s.rodar(entradas + ["0"], ["senha-errada"])
    assert "Credenciais inválidas ou acesso temporariamente bloqueado." in tela
    assert "Senha aceita" not in tela


def test_email_inexistente_tem_a_mesma_mensagem(s):
    tela = s.rodar(["1", "ninguem@orion.example", "0"], ["x"])
    assert "Credenciais inválidas ou acesso temporariamente bloqueado." in tela


@pytest.mark.parametrize("codigo", ["000000", "", "abc"])
def test_tc_rnf02_codigo_mfa_errado_ou_ausente_nega_o_acesso(s, codigo):
    entradas, _ = s.login("investidor")
    tela = s.rodar(entradas + ["0"], [SENHA, codigo if codigo != s.codigo("investidor") else "111111"])
    assert "Credenciais inválidas" in tela and "Bem-vindo" not in tela


def test_tc_rn12_bloqueio_apos_cinco_tentativas(s):
    entradas, segredos = [], []
    for _ in range(5):
        entradas += ["1", "investidor@orion.example"]
        segredos += ["errada"]
    e, sg = s.login("investidor")
    tela = s.rodar(entradas + e[:2] + ["0"], segredos + [SENHA])  # senha certa depois do bloqueio
    assert "Bem-vindo" not in tela
    assert "BLOQUEIO_CONTA" in [r[0] for r in s.app.conn.execute("SELECT acao FROM auditoria")]


def test_senha_e_codigo_nunca_aparecem_na_tela(s):
    entradas, segredos = s.login("investidor")
    tela = s.rodar(entradas + ["0", "0"], segredos)
    assert SENHA not in tela and segredos[1] not in tela


def test_opcao_invalida_nao_quebra_o_menu(s):
    entradas, segredos = s.login("auditor")
    tela = s.rodar(["9", "x"] + entradas + ["42", "abc", "0", "0"], segredos)
    assert tela.count("Opção inválida.") == 4


def test_sessao_expirada_volta_ao_inicio(s):
    entradas, segredos = s.login("investidor")
    cli = s.cli(entradas + ["1", "0"], segredos)

    def depois_de_31_minutos():
        s.relogio.avancar(minutes=31)
        cli._autorizar(Permissao.CONSULTAR_CARTEIRA)

    cli._opcoes_investidor = lambda: [Opcao("Comando qualquer", depois_de_31_minutos)]
    cli.executar()
    assert "Sua sessão expirou. Entre novamente." in s.tela


def test_tc_rnf05_erro_inesperado_mostra_codigo_sem_detalhe_tecnico(s, caplog):
    entradas, segredos = s.login("investidor")
    cli = s.cli(entradas + ["1", "0", "0"], segredos)

    def explode():
        raise RuntimeError("SELECT * FROM usuarios -- detalhe interno")

    cli._opcoes_investidor = lambda: [Opcao("Explodir", explode)]
    cli.executar()
    tela = "\n".join(s.tela)
    assert "Código para o suporte:" in tela
    assert "SELECT" not in tela and "Traceback" not in tela and "RuntimeError" not in tela
    assert "detalhe interno" in caplog.text  # o detalhe vai só para o log


def test_fim_da_entrada_encerra_sem_erro(s):
    def sem_entrada(rotulo):
        raise EOFError
    tela = []
    CLI(s.app, entrada=sem_entrada, saida=tela.append, ler_segredo=sem_entrada).executar()
    assert "Até logo." in tela


def test_leitura_de_valores_na_borda(s):
    from sentinel.interface.cli import EntradaInvalida
    valores = iter(["35,50", "35.5", "10", "0,00", "1.234,56", "-1", "abc"])
    cli = CLI(s.app, entrada=lambda r: next(valores))
    assert [cli._ler_centavos("v") for _ in range(3)] == [3550, 3550, 1000]
    for _ in range(4):
        with pytest.raises(EntradaInvalida):
            cli._ler_centavos("v")
