"""OrdemService.criar: idempotência, validação, reservas, auditoria e atomicidade
(TC-RF06, TC-RF07, TC-RF08, TC-RN01, TC-RN02, TC-RN08, TC-RN09, TC-RN13, TC-RN15, TC-RNF11, TC-RNF14, TC-RNF19)."""
from datetime import timedelta

import pytest

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.conta import Conta
from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import AutorizacaoError, SaldoInsuficienteError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.rejeicao import MotivoRejeicao as M
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor, Investidor
from sentinel.servicos.calendario_pregao import CalendarioPregao
from sentinel.servicos.ordem_service import ConflitoIdempotenciaError, OrdemService
from sentinel.servicos.risco_service import RiscoService
from sentinel.servicos.validador_ordem import ValidadorOrdem

from .fakes import (
    AGORA, AtivosFake, AuditoriaFake, Banco, ContasFake, CotacoesFake, LimitesFake, NotificadorFake, OrdensFake,
    PosicoesFake, RelogioFake, UnidadeDeTrabalhoFake,
)

ANA = Investidor(1, "Ana", "ana@orion.com", "h")
BETO = Investidor(2, "Beto", "beto@orion.com", "h")


class Cenario:
    def __init__(self, falhar_auditoria_na: int | None = None, relogio=None):
        self.b = Banco()
        self.b.ativos["PETR4"] = Ativo("PETR4", "ACAO")
        self.b.cotacoes["PETR4"] = Cotacao("PETR4", 3500, AGORA - timedelta(seconds=2))
        for uid in (1, 2):
            self.b.contas[uid] = Conta(uid, saldo_disponivel_centavos=1_000_000)
            self.b.posicoes[(uid, "PETR4")] = Posicao(uid, "PETR4", quantidade_disponivel=100, preco_medio_centavos=3000)
            self.b.limites[uid] = LimiteRisco(uid, 1_000_000, 3_000_000)
        self.uow = UnidadeDeTrabalhoFake(self.b)
        self.auditoria = AuditoriaFake(self.b, falhar_auditoria_na)
        self.servico = OrdemService(
            ordens=OrdensFake(self.b), contas=ContasFake(self.b), posicoes=PosicoesFake(self.b),
            limites=LimitesFake(self.b), ativos=AtivosFake(self.b), cotacoes=CotacoesFake(self.b),
            validador=ValidadorOrdem(CalendarioPregao(), RiscoService()), auditoria=self.auditoria,
            notificador=NotificadorFake(self.b), unidade_de_trabalho=self.uow, relogio=relogio or RelogioFake(),
            gerar_correlacao=iter("c%d" % i for i in range(1, 100)).__next__)

    def comprar(self, usuario=ANA, **kw):
        base = dict(lado="COMPRA", ticker="PETR4", quantidade=100, tipo="LIMITE", chave_idempotencia="k1",
                    preco_centavos=3500)
        base.update(kw)
        return self.servico.criar(usuario, **base)

    def vender(self, usuario=ANA, **kw):
        base = dict(lado="VENDA", ticker="PETR4", quantidade=50, tipo="MERCADO", chave_idempotencia="v1")
        base.update(kw)
        return self.servico.criar(usuario, **base)

    def acoes(self):
        return [a["acao"] for a in self.b.auditoria]


@pytest.fixture
def c():
    return Cenario()


# ---------- caminho feliz ----------
def test_tc_rf06_compra_valida_fica_validada_e_reserva_o_saldo(c):
    r = c.comprar()
    assert (r.status, r.duplicada, r.motivo, r.mensagem) == (S.VALIDADA, False, None, None)
    conta = c.b.contas[1]
    assert (conta.saldo_disponivel_centavos, conta.saldo_reservado_centavos) == (650_000, 350_000)  # RN09
    assert c.b.ordens[r.ordem_id].status is S.VALIDADA


def test_tc_rf06_venda_valida_reserva_a_quantidade(c):
    r = c.vender()
    assert r.status is S.VALIDADA
    pos = c.b.posicoes[(1, "PETR4")]
    assert (pos.quantidade_disponivel, pos.quantidade_reservada) == (50, 50)
    assert c.b.contas[1].saldo_reservado_centavos == 0


def test_tc_rn09_compra_a_mercado_reserva_pela_cotacao(c):
    r = c.comprar(tipo="MERCADO", preco_centavos=None, chave_idempotencia="m1", quantidade=10)
    assert r.status is S.VALIDADA and c.b.contas[1].saldo_reservado_centavos == 35_000


def test_lado_invalido_e_recusado(c):
    with pytest.raises(ValidacaoError):
        c.comprar(lado="troca")


# ---------- auditoria, correlação e notificação ----------
def test_tc_rn13_cada_etapa_e_auditada_com_o_mesmo_id_de_correlacao(c):
    r = c.comprar()
    assert c.acoes() == ["ORDEM_CRIADA", "ORDEM_VALIDADA"]
    assert {a["correlacao_id"] for a in c.b.auditoria} == {r.correlacao_id}  # RNF19
    assert all(a["usuario_id"] == 1 for a in c.b.auditoria)


def test_auditoria_nao_registra_a_chave_de_idempotencia(c):
    c.comprar(chave_idempotencia="segredo-da-chave")
    assert all("segredo-da-chave" not in a["detalhe"] for a in c.b.auditoria)


def test_ordem_validada_ainda_nao_gera_notificacao(c):
    c.comprar()
    assert c.b.notificacoes == []


# ---------- idempotência (RN08) ----------
def test_tc_rf08_reenvio_com_a_mesma_chave_devolve_a_ordem_original(c):
    primeira = c.comprar()
    segunda = c.comprar()
    assert segunda.duplicada is True
    assert (segunda.ordem_id, segunda.status) == (primeira.ordem_id, primeira.status)
    assert len(c.b.ordens) == 1


def test_tc_rn08_reenvio_nao_reserva_de_novo(c):
    c.comprar()
    c.comprar()
    c.comprar()
    assert c.b.contas[1].saldo_reservado_centavos == 350_000


def test_tc_rn08_reenvio_e_auditado_como_ignorado(c):
    c.comprar()
    c.comprar()
    assert c.acoes() == ["ORDEM_CRIADA", "ORDEM_VALIDADA", "ORDEM_CRIAR"]
    assert c.b.auditoria[-1]["resultado"] == "REENVIO_IGNORADO"


def test_tc_rn08_reenvio_de_ordem_rejeitada_devolve_a_rejeitada_sem_nova_notificacao(c):
    c.b.contas[1] = Conta(1, saldo_disponivel_centavos=10)
    primeira = c.comprar()
    segunda = c.comprar()
    assert primeira.status is S.REJEITADA and segunda.duplicada and segunda.status is S.REJEITADA
    assert len(c.b.notificacoes) == 1


def test_tc_rn08_mesma_chave_com_conteudo_diferente_e_conflito_e_nada_muda(c):
    c.comprar()
    with pytest.raises(ConflitoIdempotenciaError):
        c.comprar(quantidade=1)
    assert len(c.b.ordens) == 1
    assert c.b.contas[1].saldo_reservado_centavos == 350_000
    assert c.b.auditoria[-1]["resultado"] == "CONFLITO_IDEMPOTENCIA"  # a tentativa fica auditada


def test_tc_rn08_chave_vale_por_investidor(c):
    a = c.comprar(usuario=ANA)
    b = c.comprar(usuario=BETO)
    assert not b.duplicada and a.ordem_id != b.ordem_id
    assert c.b.contas[2].saldo_reservado_centavos == 350_000


# ---------- rejeições por regra de negócio ----------
def _rejeitada(c, r, motivo):
    assert (r.status, r.motivo, r.duplicada) == (S.REJEITADA, motivo, False)
    assert c.b.ordens[r.ordem_id].status is S.REJEITADA
    assert c.b.auditoria[-1]["acao"] == "ORDEM_REJEITADA" and c.b.auditoria[-1]["resultado"] == motivo.value
    assert len(c.b.notificacoes) == 1 and c.b.notificacoes[0][:2] == (1, "ORDEM_REJEITADA")  # RN13


def test_tc_rn01_saldo_insuficiente_rejeita_sem_reservar(c):
    c.b.contas[1] = Conta(1, saldo_disponivel_centavos=349_999)
    r = c.comprar()
    _rejeitada(c, r, M.SALDO_INSUFICIENTE)
    assert c.b.contas[1].saldo_reservado_centavos == 0 and c.b.contas[1].saldo_disponivel_centavos == 349_999


def test_tc_rn02_posicao_insuficiente_rejeita_sem_reservar(c):
    r = c.vender(quantidade=101)
    _rejeitada(c, r, M.POSICAO_INSUFICIENTE)
    assert c.b.posicoes[(1, "PETR4")].quantidade_reservada == 0


def test_tc_rn02_venda_a_descoberto_sem_posicao_e_rejeitada(c):
    del c.b.posicoes[(1, "PETR4")]
    _rejeitada(c, c.vender(), M.POSICAO_INSUFICIENTE)


def test_tc_rn03_limite_excedido_rejeita(c):
    c.b.limites[1] = LimiteRisco(1, 100_000, 300_000)
    _rejeitada(c, c.comprar(), M.LIMITE_EXCEDIDO)


def test_tc_rn04_mercado_fechado_rejeita():
    c = Cenario(relogio=RelogioFake(AGORA.replace(hour=20)))
    c.b.cotacoes["PETR4"] = Cotacao("PETR4", 3500, AGORA.replace(hour=20))
    _rejeitada(c, c.comprar(), M.MERCADO_FECHADO)


def test_tc_rn05_ativo_inexistente_ou_desabilitado_rejeita(c):
    c.b.ativos["PETR4"] = Ativo("PETR4", "ACAO", habilitado=False)
    _rejeitada(c, c.comprar(), M.ATIVO_INDISPONIVEL)


def test_ativo_inexistente_no_cadastro_rejeita(c):
    del c.b.ativos["PETR4"]
    _rejeitada(c, c.comprar(), M.ATIVO_INDISPONIVEL)


def test_tc_rn07_sem_cotacao_rejeita(c):
    del c.b.cotacoes["PETR4"]
    _rejeitada(c, c.comprar(), M.COTACAO_OBSOLETA)


def test_investidor_sem_limite_definido_e_rejeitado_por_seguranca(c):
    del c.b.limites[1]
    _rejeitada(c, c.comprar(), M.LIMITE_EXCEDIDO)


def test_investidor_sem_conta_e_rejeitado(c):
    del c.b.contas[1]
    _rejeitada(c, c.comprar(), M.SALDO_INSUFICIENTE)


def test_tc_rn03_limite_diario_considera_as_ordens_anteriores_do_dia(c):
    c.b.limites[1] = LimiteRisco(1, 500_000, 500_000)
    primeira = c.comprar(chave_idempotencia="a")
    c.b.valores[primeira.ordem_id] = 350_000  # o repositório real soma as ordens do dia
    segunda = c.comprar(chave_idempotencia="b")
    assert primeira.status is S.VALIDADA and segunda.motivo is M.LIMITE_EXCEDIDO


def test_ordem_rejeitada_nao_conta_no_limite_diario(c):
    c.b.limites[1] = LimiteRisco(1, 500_000, 500_000)
    c.b.contas[1] = Conta(1, saldo_disponivel_centavos=10)
    rejeitada = c.comprar(chave_idempotencia="a")
    c.b.valores[rejeitada.ordem_id] = 350_000
    c.b.contas[1] = Conta(1, saldo_disponivel_centavos=1_000_000)
    assert c.comprar(chave_idempotencia="b").status is S.VALIDADA


def test_mensagem_ao_usuario_e_fixa_e_nao_vaza_numeros(c):
    c.b.contas[1] = Conta(1, saldo_disponivel_centavos=123)
    r = c.comprar()
    assert r.mensagem == "Saldo insuficiente para esta operação."
    assert "123" not in c.b.notificacoes[0][2] and "350000" not in c.b.notificacoes[0][2]
    assert "disponivel=123" in c.b.auditoria[-1]["detalhe"]


def test_reserva_que_falha_depois_da_validacao_vira_rejeicao_e_nao_deixa_reserva(c, monkeypatch):
    def falha(self, valor):
        raise SaldoInsuficienteError("mudou no meio")
    monkeypatch.setattr(Conta, "reservar", falha)
    r = c.comprar()
    assert (r.status, r.motivo) == (S.REJEITADA, M.SALDO_INSUFICIENTE)
    assert c.b.contas[1].saldo_reservado_centavos == 0


# ---------- permissão e dados inválidos ----------
@pytest.mark.parametrize("usuario", [
    Administrador(5, "Adm", "adm@orion.com", "h"), AnalistaRisco(6, "Rita", "r@orion.com", "h"),
    Auditor(7, "Cris", "c@orion.com", "h"),
])
def test_tc_rn15_so_investidor_envia_ordem(c, usuario):
    with pytest.raises(AutorizacaoError):
        c.comprar(usuario=usuario)
    assert c.b.ordens == {} and c.b.notificacoes == []
    assert [(a["acao"], a["resultado"], a["usuario_id"]) for a in c.b.auditoria] == [("ORDEM_CRIAR", "NEGADO", usuario.id)]


@pytest.mark.parametrize("campo,valor", [
    ("ticker", "XX1"), ("quantidade", 0), ("quantidade", 10_001), ("quantidade", 1.5), ("tipo", "STOP"),
    ("chave_idempotencia", ""), ("chave_idempotencia", "k" * 65), ("preco_centavos", None), ("preco_centavos", -5),
])
def test_tc_rnf23_dados_invalidos_nao_criam_ordem_e_ficam_auditados(c, campo, valor):
    with pytest.raises(ValidacaoError):
        c.comprar(**{campo: valor})
    assert c.b.ordens == {} and c.b.contas[1].saldo_reservado_centavos == 0
    assert [(a["acao"], a["resultado"]) for a in c.b.auditoria] == [("ORDEM_CRIAR", "DADOS_INVALIDOS")]


def test_ordem_a_mercado_com_preco_e_invalida(c):
    with pytest.raises(ValidacaoError):
        c.comprar(tipo="MERCADO", preco_centavos=3500)


# ---------- atomicidade (RNF14) ----------
def test_tc_rnf14_falha_na_auditoria_desfaz_ordem_e_reserva():
    c = Cenario(falhar_auditoria_na=2)  # cai ao registrar ORDEM_VALIDADA, depois de reservar
    with pytest.raises(RuntimeError):
        c.comprar()
    assert c.b.ordens == {} and c.b.auditoria == []
    assert (c.b.contas[1].saldo_disponivel_centavos, c.b.contas[1].saldo_reservado_centavos) == (1_000_000, 0)
    assert c.uow.desfeitas == 1


def test_tc_rnf14_falha_na_primeira_auditoria_nao_grava_a_ordem():
    c = Cenario(falhar_auditoria_na=1)
    with pytest.raises(RuntimeError):
        c.comprar()
    assert c.b.ordens == {}


def test_tc_rnf14_apos_falha_o_mesmo_pedido_pode_ser_refeito_sem_duplicar():
    c = Cenario(falhar_auditoria_na=2)
    with pytest.raises(RuntimeError):
        c.comprar()
    c.auditoria.falhar_na_chamada = None
    r = c.comprar()
    assert (r.status, r.duplicada, len(c.b.ordens)) == (S.VALIDADA, False, 1)
    assert c.b.contas[1].saldo_reservado_centavos == 350_000


def test_uma_transacao_confirmada_por_chamada(c):
    c.comprar()
    assert (c.uow.confirmadas, c.uow.desfeitas) == (1, 0)
