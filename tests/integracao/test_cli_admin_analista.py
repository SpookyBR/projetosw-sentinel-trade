"""CLI do Administrador, do Analista de Risco e do Auditor (TC-RF03, TC-RF14, TC-RF16, TC-RF18, TC-RN19)."""
import pytest

from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio

from ._cli import SENHA, Sessao

SAIR = ["0", "0"]


@pytest.fixture
def s():
    sessao = Sessao()
    yield sessao
    sessao.app.encerrar()


def rodar(s, apelido, comandos, segredos_extra=()):
    entradas, segredos = s.login(apelido)
    return s.rodar(entradas + comandos + SAIR, segredos + list(segredos_extra))


def test_tc_rf03_menu_de_cada_perfil_mostra_so_as_suas_operacoes(s):
    admin = rodar(s, "admin", [])
    assert "Cadastrar ativo" in admin and "Definir limite de risco" in admin and "Enviar ordem" not in admin
    assert "Ordens rejeitadas" not in admin and "auditoria" not in admin.lower().split("menu do administrador")[1]
    s.tela.clear()
    analista = rodar(s, "analista", [])
    assert "Ajustar limite de risco" in analista and "Ordens rejeitadas (com motivo)" in analista
    assert "Cadastrar ativo" not in analista and "Cadastrar usuário" not in analista and "Enviar ordem" not in analista
    s.tela.clear()
    auditor = rodar(s, "auditor", [])
    assert "Consultar trilha de auditoria" in auditor and "limite" not in auditor.lower()


def test_admin_cadastra_investidor_e_ve_o_segredo_uma_vez(s):
    tela = rodar(s, "admin", ["1", "Carla", "carla@orion.example", "I"], ["Senha-da-Carla-1"])
    assert "Usuário 5 cadastrado (Investidor)." in tela and "Segredo:" in tela and "otpauth://" in tela
    assert "Senha-da-Carla-1" not in tela
    s.tela.clear()
    s.relogio.avancar(seconds=30)  # novo login: outro código TOTP
    assert "carla@orion.example" in rodar(s, "admin", ["2"])


def test_admin_cadastra_e_desabilita_ativo(s):
    tela = rodar(s, "admin", ["4", "WEGE3", "ACAO", "42,00", "5", "PETR4", "D", "3"])
    assert "Ativo WEGE3 cadastrado e habilitado." in tela and "Ativo PETR4 agora está desabilitado." in tela
    assert "PETR4   ACAO  DESABILITADO" in tela
    assert AtivoRepositorio(s.app.conn).obter("PETR4").habilitado is False
    assert "WEGE3" in s.app.simulacao.provedor_cotacoes.tickers_cobertos()


def test_admin_define_e_consulta_limite(s):
    inv = str(s.id("investidor"))
    tela = rodar(s, "admin", ["7", inv, "500,00", "2000,00", "s", "6", inv])
    assert "Limite do investidor %s atualizado." % inv in tela
    assert "Por operação: R$ 500,00 | Diário: R$ 2.000,00" in tela


def test_limite_diario_menor_que_por_operacao_e_recusado_com_mensagem(s):
    inv = str(s.id("investidor"))
    tela = rodar(s, "admin", ["7", inv, "500,00", "100,00", "s"])
    assert "O limite diário não pode ser menor que o limite por operação." in tela
    assert LimiteRiscoRepositorio(s.app.conn).obter(int(inv)).max_por_operacao_centavos == 1_000_000


def test_admin_liga_e_desliga_o_modo_seguro(s):
    tela = rodar(s, "admin", ["8", "A", "8", "D"])
    assert "Modo atual: NORMAL" in tela and "Modo atual: SEGURO" in tela and tela.count("Modo alterado.") == 2


def test_admin_controla_a_simulacao_da_bolsa(s):
    rodar(s, "admin", ["9", "F"])
    assert s.app.simulacao.bolsa.comportamento.fora_do_ar
    s.relogio.avancar(seconds=30)
    rodar(s, "admin", ["9", "R", "9", "P", "PARCIAL"])
    assert not s.app.simulacao.bolsa.comportamento.fora_do_ar and s.app.simulacao.bolsa.politica.value == "PARCIAL"


def test_analista_ajusta_limite_e_ve_ordens_rejeitadas(s):
    inv = str(s.id("investidor"))
    rodar(s, "investidor", ["4", "PETR4", "150", "L", "35,00", "s"])  # rejeitada: posição insuficiente
    s.relogio.avancar(seconds=30)
    tela = rodar(s, "analista", ["3", inv, "100,00", "1000,00", "s", "4", "5"])
    assert "Limite do investidor %s atualizado." % inv in tela
    assert "Quantidade insuficiente do ativo na carteira." in tela
    assert "Modo: NORMAL (política: ENFILEIRAR)" in tela


def test_auditor_consulta_e_verifica_a_trilha(s):
    tela = rodar(s, "auditor", ["1", "", "2"])
    assert "LOGIN" in tela and "MFA" in tela
    assert "Trilha íntegra:" in tela


def test_auditor_detecta_adulteracao(s):
    s.app.conn.execute("DROP TRIGGER auditoria_sem_update")  # um atacante com acesso direto ao arquivo do banco
    s.app.conn.execute("UPDATE auditoria SET detalhe = 'adulterado' WHERE id = 1")
    tela = rodar(s, "auditor", ["2"])
    assert "ATENÇÃO: trilha adulterada a partir do registro 1" in tela


def test_correlacao_invalida_na_consulta_e_recusada(s):
    tela = rodar(s, "auditor", ["1", "x' OR '1'='1"])
    assert "Identificador de correlação inválido." in tela
