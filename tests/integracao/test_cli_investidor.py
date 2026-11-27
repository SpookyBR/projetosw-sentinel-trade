"""CLI do Investidor: carteira, cotações, envio, acompanhamento, histórico, cancelamento e notificações
(TC-RF04, TC-RF05, TC-RF06, TC-RF10, TC-RF11, TC-RF12, TC-RF13, TC-RN15, TC-RF17)."""
import pytest

from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.infra.configuracao import Configuracao
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio

from ._cli import Sessao

SAIR = ["0", "0"]  # encerrar sessão e sair


@pytest.fixture
def s():
    sessao = Sessao()
    yield sessao
    sessao.app.encerrar()


def rodar(s, comandos):
    entradas, segredos = s.login("investidor")
    return s.rodar(entradas + comandos + SAIR, segredos)


def ordem(s, oid):
    return OrdemRepositorio(s.app.conn).obter(oid)


def test_menu_do_investidor_so_tem_operacoes_do_investidor(s):
    tela = rodar(s, [])
    for item in ("Saldo e carteira", "Cotações", "Enviar ordem de compra", "Enviar ordem de venda",
                 "Minhas ordens (histórico)", "Acompanhar uma ordem", "Cancelar uma ordem", "Notificações"):
        assert item in tela
    assert "Ativos" not in tela and "Limites" not in tela and "auditoria" not in tela.lower()


def test_tc_rf05_saldo_e_carteira(s):
    tela = rodar(s, ["1"])
    assert "Saldo disponível: R$ 10.000,00" in tela
    assert "PETR4" in tela and "R$ 30,00" in tela          # preço médio
    assert "Valor estimado das posições: R$ 3.500,00" in tela  # 100 × R$ 35,00


def test_tc_rf04_cotacoes_com_preco_variacao_e_horario(s):
    tela = rodar(s, ["2"])
    assert "PETR4" in tela and "VALE3" in tela and "Variação" in tela and "/2026" in tela


def test_tc_rf06_compra_a_limite_vai_para_a_fila_e_executa(s):
    tela = rodar(s, ["3", "petr4", "10", "L", "35,00", "s"])
    assert "Ordem 1 registrada: Validada (aguardando transmissão)." in tela
    s.app.processar_fila()
    assert ordem(s, 1).status is S.EXECUTADA
    s.tela.clear()
    s.relogio.avancar(seconds=30)  # novo login: outro código TOTP (o mesmo código não vale duas vezes)
    tela = rodar(s, ["6", "1", "8"])
    assert "Status: Executada — executado 10 de 10" in tela and "execução: 10 a R$ 35,00" in tela
    assert "Ordem 1 executada" in tela  # notificação (RN13)


def test_compra_a_mercado(s):
    tela = rodar(s, ["3", "PETR4", "5", "M", "s"])
    assert "Ordem 1 registrada" in tela
    s.app.processar_fila()
    assert ordem(s, 1).status is S.EXECUTADA


def test_venda_a_limite(s):
    tela = rodar(s, ["4", "PETR4", "20", "L", "35,50", "s"])
    assert "Ordem 1 registrada" in tela and ordem(s, 1).lado.value == "VENDA"


def test_ordem_rejeitada_mostra_o_motivo_seguro(s):
    tela = rodar(s, ["4", "PETR4", "150", "L", "35,00", "s"])  # só há 100 na carteira
    assert "Ordem 1 REJEITADA: Quantidade insuficiente do ativo na carteira." in tela


def test_desistir_na_confirmacao_nao_cria_ordem(s):
    tela = rodar(s, ["3", "PETR4", "10", "L", "35,00", "n"])
    assert "Ordem não enviada." in tela and ordem(s, 1) is None


@pytest.mark.parametrize("comandos,mensagem", [
    (["3", "PETR"], "Código de ativo inválido"),
    (["3", "'; DROP TABLE ordens;--"], "Código de ativo inválido"),
    (["3", "PETR4", "0"], "Informe um número inteiro entre 1 e 10000"),
    (["3", "PETR4", "10001"], "Informe um número inteiro entre 1 e 10000"),
    (["3", "PETR4", "1.5"], "Informe um número inteiro"),
    (["3", "PETR4", "10", "X"], "Opção inválida"),
    (["3", "PETR4", "10", "L", "-3"], "Valor inválido"),
    (["3", "XXXX3"], "Ativo indisponível para negociação."),
])
def test_tc_rnf04_entrada_invalida_e_recusada_na_borda(s, comandos, mensagem):
    tela = rodar(s, comandos)
    assert mensagem in tela and ordem(s, 1) is None


def test_tc_rf10_cancelamento_pela_cli(s):
    s.app.simulacao.bolsa.configurar(politica="SEM_EXECUCAO")
    rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
    s.app.processar_fila()
    assert ordem(s, 1).status is S.ENVIADA
    s.relogio.avancar(seconds=30)  # novo login: outro código TOTP (anti-replay)
    tela = rodar(s, ["7", "1", "s"])
    assert "Pedido de cancelamento da ordem 1 registrado" in tela
    s.app.processar_fila()
    assert ordem(s, 1).status is S.CANCELADA
    s.relogio.avancar(seconds=30)
    tela = rodar(s, ["7", "1", "s", "8", "1"])
    assert "A ordem 1 já está cancelada." in tela and "Ordem 1 cancelada" in tela
    assert "Saldo reservado em ordens: R$ 0,00" in tela


def test_tc_rn10_cancelar_ordem_executada_e_recusado(s):
    rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
    s.app.processar_fila()
    s.relogio.avancar(seconds=30)
    tela = rodar(s, ["7", "1", "s"])
    assert "Esta operação não é permitida para o estado atual da ordem." in tela


def test_tc_rf12_historico_com_filtros(s):
    rodar(s, ["3", "PETR4", "10", "L", "35,00", "s", "4", "PETR4", "150", "L", "35,00", "s",
              "3", "VALE3", "1", "L", "61,00", "s"])

    def historico(*filtros):
        s.tela.clear()
        s.relogio.avancar(seconds=30)
        tela = rodar(s, ["5", *filtros])
        return [l for l in tela.splitlines() if " COMPRA " in l or " VENDA " in l]

    [linha] = historico("REJEITADA", "", "", "")
    assert "VENDA" in linha and "Rejeitada" in linha
    [linha] = historico("", "VALE3", "18/11/2026", "18/11/2026")
    assert "VALE3" in linha and "18/11/2026" in linha
    assert len(historico("", "", "", "")) == 3
    assert historico("", "", "19/11/2026", "") == []
    s.tela.clear()
    s.relogio.avancar(seconds=30)
    assert "Data inválida" in rodar(s, ["5", "", "", "31/02/2026"])


def test_tc_rn15_investidor_nao_ve_ordem_de_outro(s):
    rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
    beto = s.app.auth.criar_usuario_inicial("Beto", "beto@orion.example", "Senha-de-teste-123", "INVESTIDOR")
    s.preparar_investidor(beto.usuario.id)
    from sentinel.seguranca.mfa import codigo_totp
    s.tela.clear()
    tela = s.rodar(["1", "beto@orion.example", "6", "1", "7", "1", "s"] + SAIR,
                   ["Senha-de-teste-123", codigo_totp(beto.segredo_mfa, s.relogio().timestamp())])
    assert tela.count("Você não tem permissão para realizar esta operação.") == 2
    assert "Ordem 1:" not in tela
    assert ordem(s, 1).status is S.VALIDADA


def test_tc_rf17_modo_seguro_avisa_ao_enviar(s):
    s.app.modo_seguro.ativar("teste")
    tela = rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
    assert "Aviso: A corretora está indisponível no momento." in tela
    assert ordem(s, 1).status is S.VALIDADA


def test_modo_seguro_recusar_informa_que_nada_foi_reservado():
    s = Sessao(Configuracao(semente_simulacao=1, politica_modo_seguro="RECUSAR"))
    try:
        s.app.modo_seguro.ativar("teste")
        tela = rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
        assert "Nenhum valor foi reservado" in tela and ordem(s, 1) is None
    finally:
        s.app.encerrar()


def test_provedor_de_cotacoes_fora_usa_a_ultima_conhecida(s):
    s.app.simulacao.provedor_cotacoes.comportamento.derrubar()
    s.app.cotacoes._dormir = lambda segundos: None
    tela = rodar(s, ["2"])
    assert "provedor indisponível: última cotação conhecida" in tela


def test_tc_rn04_fora_do_pregao_a_ordem_e_rejeitada_e_a_chave_de_demonstracao_e_explicita():
    from datetime import timedelta
    s = Sessao()
    try:
        s.relogio.avancar(days=3)  # sábado
        tela = rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
        assert "REJEITADA: Mercado fechado." in tela
    finally:
        s.app.encerrar()
    s = Sessao(Configuracao(semente_simulacao=1, demo_mercado_sempre_aberto=True))
    try:
        s.relogio.avancar(days=3)
        assert "Ordem 1 registrada" in rodar(s, ["3", "PETR4", "10", "L", "35,00", "s"])
    finally:
        s.app.encerrar()
