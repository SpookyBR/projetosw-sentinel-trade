"""Transmissão, execução, rejeição pela corretora e cancelamento, com liberação de reserva
(TC-RF09, TC-RF10, TC-RF11, TC-RF13, TC-RN09, TC-RN10, TC-RN13, TC-RN14, TC-RN15, TC-RN16, TC-RN17, TC-RN18, TC-RNF14)."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor
from sentinel.servicos.execucao_service import ExecucaoService

from .fakes import (
    ContasFake, CorretoraFake, NotificadorFake, OrdensFake, PosicoesFake, RelogioFake,
)
from .test_ordem_service import ANA, BETO, Cenario


class Mundo(Cenario):
    """Cenário do OrdemService mais o ExecucaoService, compartilhando banco, transação e auditoria."""

    def __init__(self, falhar_auditoria_na=None):
        super().__init__(falhar_auditoria_na=falhar_auditoria_na)
        self.corretora = CorretoraFake()
        self.exec = ExecucaoService(
            ordens=OrdensFake(self.b), contas=ContasFake(self.b), posicoes=PosicoesFake(self.b),
            corretora=self.corretora, auditoria=self.auditoria, notificador=NotificadorFake(self.b),
            unidade_de_trabalho=self.uow, relogio=RelogioFake(),
            gerar_correlacao=iter("x%d" % i for i in range(1, 500)).__next__)
        self._n = 0

    def _chave(self):
        self._n += 1
        return "chave-%d" % self._n

    def compra_validada(self, usuario=ANA, **kw):
        kw.setdefault("chave_idempotencia", self._chave())
        return self.comprar(usuario=usuario, **kw).ordem_id

    def compra_enviada(self, usuario=ANA, **kw):
        oid = self.compra_validada(usuario, **kw)
        self.exec.transmitir(oid)
        return oid

    def venda_enviada(self, usuario=ANA, **kw):
        kw.setdefault("chave_idempotencia", self._chave())
        oid = self.vender(usuario=usuario, **kw).ordem_id
        self.exec.transmitir(oid)
        return oid

    def executar(self, oid, quantidade, preco=3500, id_externo=None):
        return self.exec.processar_execucao(
            oid, id_externo=id_externo or "e%d" % (len(self.b.execucoes) + 1), quantidade=quantidade, preco_centavos=preco)

    def conta(self, uid=1):
        c = self.b.contas[uid]
        return c.saldo_disponivel_centavos, c.saldo_reservado_centavos

    def posicao(self, uid=1):
        p = self.b.posicoes[(uid, "PETR4")]
        return p.quantidade_disponivel, p.quantidade_reservada, p.preco_medio_centavos

    def status(self, oid):
        return self.b.ordens[oid].status

    def resultados(self, acao):
        return [a["resultado"] for a in self.b.auditoria if a["acao"] == acao]


@pytest.fixture
def m():
    return Mundo()


# ====================================================================== transmitir
def test_tc_rf09_transmitir_leva_a_ordem_a_enviada_e_mantem_a_reserva(m):
    oid = m.compra_validada()
    r = m.exec.transmitir(oid)
    assert (r.status, r.enviada, r.ja_enviada) == (S.ENVIADA, True, False)
    assert m.status(oid) is S.ENVIADA and m.corretora.enviadas == [oid]
    assert m.conta() == (650_000, 350_000)
    assert m.resultados("ORDEM_ENVIADA") == ["OK"]


def test_tc_rn17_transmitir_de_novo_nao_reenvia_a_corretora(m):
    oid = m.compra_enviada()
    r = m.exec.transmitir(oid)
    assert (r.ja_enviada, r.enviada, r.status) == (True, False, S.ENVIADA)
    assert m.corretora.enviadas == [oid]
    assert m.resultados("ORDEM_TRANSMITIR") == ["REENVIO_IGNORADO"]


def test_transmitir_ordem_rejeitada_e_recusado_e_nada_e_enviado(m):
    m.b.contas[1] = type(m.b.contas[1])(1, saldo_disponivel_centavos=1)
    oid = m.comprar().ordem_id
    assert m.status(oid) is S.REJEITADA
    with pytest.raises(TransicaoInvalidaError):
        m.exec.transmitir(oid)
    assert m.corretora.enviadas == []
    assert m.resultados("ORDEM_TRANSMITIR") == ["RECUSADA_ESTADO_REJEITADA"]


def test_transmitir_ordem_inexistente_e_erro_de_validacao(m):
    for ruim in (999, "1", None, True):
        with pytest.raises(ValidacaoError):
            m.exec.transmitir(ruim)


def test_tc_rn18_corretora_indisponivel_preserva_a_ordem_e_a_reserva(m):
    oid = m.compra_validada()
    m.corretora.indisponivel = True
    r = m.exec.transmitir(oid)
    assert (r.enviada, r.status) == (False, S.VALIDADA) and r.mensagem
    assert m.status(oid) is S.VALIDADA and m.conta() == (650_000, 350_000)
    assert m.resultados("ORDEM_TRANSMITIR") == ["FALHA_CORRETORA"]


def test_tc_rn18_apos_a_volta_da_corretora_a_transmissao_funciona(m):
    oid = m.compra_validada()
    m.corretora.indisponivel = True
    m.exec.transmitir(oid)
    m.corretora.indisponivel = False
    assert m.exec.transmitir(oid).status is S.ENVIADA


def test_nao_ha_transacao_aberta_enquanto_a_corretora_e_chamada(m):
    oid = m.compra_validada()
    vistas = []
    m.corretora.ao_enviar = lambda: vistas.append(m.uow.ativa)
    m.exec.transmitir(oid)
    assert vistas == [False]


def test_se_o_estado_mudou_durante_o_envio_vale_o_mais_recente_sem_regravar(m):
    from dataclasses import replace
    oid = m.compra_validada()
    m.corretora.ao_enviar = lambda: m.b.ordens.__setitem__(oid, replace(m.b.ordens[oid], status=S.ENVIADA))
    r = m.exec.transmitir(oid)
    assert r.status is S.ENVIADA and r.enviada
    assert m.resultados("ORDEM_ENVIADA") == []


# ====================================================================== execução
def test_tc_rf09_execucao_total_de_compra_consome_a_reserva_e_credita_a_posicao(m):
    oid = m.compra_enviada()
    r = m.executar(oid, 100, 3500)
    assert (r.status, r.aplicada, r.duplicada, r.motivo_ignorada) == (S.EXECUTADA, True, False, None)
    assert m.status(oid) is S.EXECUTADA
    assert m.conta() == (650_000, 0)  # o dinheiro da reserva saiu da conta
    assert m.posicao() == (200, 0, 3250)  # tinha 100 a 3000; comprou 100 a 3500
    assert m.resultados("ORDEM_EXECUTADA") == ["TOTAL"]


def test_tc_rn09_execucao_a_preco_melhor_devolve_a_diferenca_ao_saldo(m):
    oid = m.compra_enviada()
    m.executar(oid, 100, 3400)
    assert m.conta() == (660_000, 0)  # reservou 350_000, gastou 340_000


def test_tc_rf11_execucao_parcial_mantem_o_restante_reservado(m):
    oid = m.compra_enviada()
    r = m.executar(oid, 40, 3500)
    assert r.status is S.PARCIALMENTE_EXECUTADA
    assert m.conta() == (650_000, 210_000)
    assert m.posicao()[0] == 140
    assert "parcialmente" in m.b.notificacoes[-1][2]


def test_varias_parciais_ate_completar(m):
    oid = m.compra_enviada()
    estados = [m.executar(oid, q, 3500).status for q in (30, 30, 40)]
    assert estados == [S.PARCIALMENTE_EXECUTADA, S.PARCIALMENTE_EXECUTADA, S.EXECUTADA]
    assert m.conta() == (650_000, 0) and m.posicao()[0] == 200
    assert len(m.b.execucoes) == 3
    assert m.b.ordens[oid].quantidade_executada == 100


def test_tc_rf09_execucao_de_venda_consome_a_quantidade_reservada_e_credita_o_saldo(m):
    oid = m.venda_enviada()  # 50 a mercado
    assert m.posicao() == (50, 50, 3000)
    r = m.executar(oid, 50, 3600)
    assert r.status is S.EXECUTADA
    assert m.posicao()[:2] == (50, 0)
    assert m.conta() == (1_000_000 + 180_000, 0)


def test_compra_a_mercado_reserva_pela_cotacao_e_aceita_ate_esse_preco(m):
    oid = m.compra_enviada(tipo="MERCADO", preco_centavos=None, quantidade=10)
    assert m.conta() == (965_000, 35_000)
    assert m.executar(oid, 10, 3500).aplicada


def test_compra_a_mercado_acima_do_preco_reservado_e_ignorada(m):
    oid = m.compra_enviada(tipo="MERCADO", preco_centavos=None, quantidade=10)
    r = m.executar(oid, 10, 3501)
    assert (r.aplicada, r.motivo_ignorada) == (False, "PRECO_ACIMA_DO_RESERVADO")
    assert m.conta() == (965_000, 35_000) and m.status(oid) is S.ENVIADA


def test_compra_a_limite_acima_do_limite_e_ignorada(m):
    oid = m.compra_enviada()
    assert m.executar(oid, 100, 3501).motivo_ignorada == "PRECO_ACIMA_DO_RESERVADO"


def test_venda_a_limite_abaixo_do_limite_e_ignorada(m):
    oid = m.venda_enviada(tipo="LIMITE", preco_centavos=3500, quantidade=10)
    r = m.executar(oid, 10, 3499)
    assert (r.aplicada, r.motivo_ignorada) == (False, "PRECO_ABAIXO_DO_LIMITE")
    assert m.posicao()[:2] == (90, 10)
    assert m.executar(oid, 10, 3500).aplicada


def test_tc_rn17_execucao_repetida_com_o_mesmo_id_nao_e_aplicada_duas_vezes(m):
    oid = m.compra_enviada()
    primeira = m.executar(oid, 40, 3500, id_externo="abc")
    segunda = m.executar(oid, 40, 3500, id_externo="abc")
    assert primeira.aplicada and (segunda.aplicada, segunda.duplicada) == (False, True)
    assert m.conta() == (650_000, 210_000) and m.posicao()[0] == 140
    assert len(m.b.execucoes) == 1
    assert m.resultados("EXECUCAO_RECEBIDA") == ["DUPLICADA_IGNORADA"]


def test_tc_rn17_execucao_total_repetida_depois_de_executada_e_ignorada(m):
    oid = m.compra_enviada()
    m.executar(oid, 100, 3500, id_externo="z")
    r = m.executar(oid, 100, 3500, id_externo="z")
    assert r.duplicada and m.posicao()[0] == 200


def test_quantidade_acima_do_restante_e_ignorada(m):
    oid = m.compra_enviada()
    m.executar(oid, 90, 3500)
    r = m.executar(oid, 11, 3500)
    assert r.motivo_ignorada == "QUANTIDADE_ACIMA_DO_RESTANTE" and m.status(oid) is S.PARCIALMENTE_EXECUTADA


@pytest.mark.parametrize("preparar,estado", [
    (lambda m: m.compra_validada(), "VALIDADA"),
    (lambda m: _executada(m), "EXECUTADA"),
    (lambda m: _cancelada(m), "CANCELADA"),
])
def test_tc_rn16_execucao_em_estado_que_nao_aceita_e_ignorada_sem_mexer_na_carteira(m, preparar, estado):
    oid = preparar(m)
    antes = (m.conta(), m.posicao())
    r = m.executar(oid, 1, 3500)
    assert (r.aplicada, r.motivo_ignorada, r.status.value) == (False, "ESTADO_" + estado, estado)
    assert (m.conta(), m.posicao()) == antes


def _executada(m):
    oid = m.compra_enviada()
    m.executar(oid, 100, 3500)
    return oid


def _cancelada(m):
    oid = m.compra_enviada()
    m.exec.cancelar(ANA, oid)
    return oid


@pytest.mark.parametrize("kw", [dict(quantidade=0), dict(quantidade=-1), dict(quantidade=1.5), dict(quantidade=True),
                                dict(preco_centavos=0), dict(preco_centavos=-5), dict(id_externo=""), dict(id_externo="x" * 65)])
def test_dados_invalidos_da_corretora_sao_recusados(m, kw):
    oid = m.compra_enviada()
    args = dict(id_externo="e1", quantidade=10, preco_centavos=3500)
    args.update(kw)
    with pytest.raises(ValidacaoError):
        m.exec.processar_execucao(oid, **args)
    assert m.b.execucoes == []


def test_execucao_de_ordem_inexistente_e_erro(m):
    with pytest.raises(ValidacaoError):
        m.executar(999, 1)


def test_tc_rn13_cada_execucao_gera_auditoria_e_notificacao_ao_investidor(m):
    oid = m.compra_enviada()
    m.executar(oid, 100, 3500)
    assert m.b.notificacoes[-1][:2] == (1, "ORDEM_EXECUTADA")
    assert "R$ 35,00" in m.b.notificacoes[-1][2]
    assert m.b.auditoria[-1]["acao"] == "ORDEM_EXECUTADA"


def test_tc_rnf14_falha_na_auditoria_desfaz_a_execucao_inteira(m):
    oid = m.compra_enviada()
    antes = (m.conta(), m.posicao(), m.b.ordens[oid])
    m.auditoria.falhar_na_chamada = m.auditoria.chamadas + 1
    with pytest.raises(RuntimeError):
        m.executar(oid, 100, 3500)
    assert (m.conta(), m.posicao(), m.b.ordens[oid]) == antes and m.b.execucoes == []


# ====================================================================== rejeição pela corretora
def test_tc_rn09_rejeicao_da_corretora_libera_toda_a_reserva_da_compra(m):
    oid = m.compra_enviada()
    r = m.exec.processar_rejeicao(oid, motivo="instrumento suspenso")
    assert (r.status, r.aplicada) == (S.REJEITADA, True)
    assert m.conta() == (1_000_000, 0) and m.status(oid) is S.REJEITADA
    assert m.b.notificacoes[-1][:2] == (1, "ORDEM_REJEITADA")


def test_rejeicao_da_corretora_libera_a_quantidade_reservada_da_venda(m):
    oid = m.venda_enviada()
    m.exec.processar_rejeicao(oid)
    assert m.posicao()[:2] == (100, 0)


def test_texto_externo_da_rejeicao_vai_so_para_o_log(m):
    oid = m.compra_enviada()
    m.exec.processar_rejeicao(oid, motivo="<script>alert(1)</script>")
    assert "<script>" not in m.b.notificacoes[-1][2]
    assert "<script>" in m.b.auditoria[-1]["detalhe"]


def test_texto_externo_muito_longo_e_truncado_no_log(m):
    oid = m.compra_enviada()
    m.exec.processar_rejeicao(oid, motivo="x" * 5000)
    assert len(m.b.auditoria[-1]["detalhe"]) < 300


def test_tc_rn17_rejeicao_repetida_nao_libera_a_reserva_duas_vezes(m):
    oid = m.compra_enviada()
    m.exec.processar_rejeicao(oid)
    r = m.exec.processar_rejeicao(oid)
    assert (r.duplicada, r.aplicada) == (True, False)
    assert m.conta() == (1_000_000, 0)
    assert len([n for n in m.b.notificacoes if n[1] == "ORDEM_REJEITADA"]) == 1


def test_tc_rn16_rejeicao_de_ordem_parcialmente_executada_e_ignorada(m):
    oid = m.compra_enviada()
    m.executar(oid, 40, 3500)
    r = m.exec.processar_rejeicao(oid)
    assert (r.aplicada, r.motivo_ignorada) == (False, "ESTADO_PARCIALMENTE_EXECUTADA")
    assert m.conta() == (650_000, 210_000)


def test_tc_rn16_rejeicao_de_ordem_executada_ou_cancelada_e_ignorada(m):
    for oid in (_executada(m), _cancelada(m)):
        assert m.exec.processar_rejeicao(oid).aplicada is False


# ====================================================================== cancelamento
def test_tc_rf10_cancelar_ordem_enviada_libera_a_reserva_e_notifica(m):
    oid = m.compra_enviada()
    r = m.exec.cancelar(ANA, oid)
    assert (r.status, r.cancelada, r.ja_cancelada, r.pendente) == (S.CANCELADA, True, False, False)
    assert m.status(oid) is S.CANCELADA and m.conta() == (1_000_000, 0)
    assert m.corretora.canceladas == [oid]
    assert m.b.notificacoes[-1][:2] == (1, "ORDEM_CANCELADA")
    assert m.resultados("ORDEM_CANCELADA") == ["OK"]


def test_tc_rn10_cancelar_parcial_libera_so_o_restante_e_preserva_o_executado(m):
    oid = m.compra_enviada()
    m.executar(oid, 40, 3500)
    r = m.exec.cancelar(ANA, oid)
    assert r.status is S.CANCELADA
    assert m.conta() == (1_000_000 - 140_000, 0)  # 40 ações compradas continuam pagas
    assert m.posicao()[0] == 140


def test_cancelar_venda_devolve_a_quantidade_ao_disponivel(m):
    oid = m.venda_enviada()
    m.exec.cancelar(ANA, oid)
    assert m.posicao()[:2] == (100, 0)


def test_cancelar_venda_parcial_libera_so_o_restante(m):
    oid = m.venda_enviada()  # 50
    m.executar(oid, 20, 3600)
    m.exec.cancelar(ANA, oid)
    assert m.posicao()[:2] == (80, 0)
    assert m.conta()[0] == 1_000_000 + 72_000


def test_tc_rf10_cancelar_de_novo_nao_tem_efeito_novo(m):
    oid = m.compra_enviada()
    m.exec.cancelar(ANA, oid)
    r = m.exec.cancelar(ANA, oid)
    assert (r.ja_cancelada, r.cancelada) == (True, False)
    assert m.corretora.canceladas == [oid] and m.conta() == (1_000_000, 0)
    assert m.resultados("ORDEM_CANCELAR") == ["REENVIO_IGNORADO"]


def test_tc_rn10_ordem_validada_pode_ser_cancelada_sem_chamar_a_corretora(m):
    oid = m.compra_validada()
    r = m.exec.cancelar(ANA, oid)
    assert (r.status, r.cancelada) == (S.CANCELADA, True)
    assert m.corretora.canceladas == [] and m.conta() == (1_000_000, 0)
    assert m.resultados("ORDEM_CANCELADA") == ["OK"]


def test_tc_rn18_corretora_fora_do_ar_nao_trava_a_reserva_da_ordem_validada(m):
    oid = m.compra_validada()
    m.corretora.indisponivel = True
    assert m.exec.transmitir(oid).status is S.VALIDADA          # ficou parada, com saldo reservado
    assert m.exec.cancelar(ANA, oid).cancelada                  # e mesmo assim dá para cancelar
    assert m.conta() == (1_000_000, 0)


def test_cancelar_venda_validada_devolve_a_quantidade(m):
    oid = m.vender(chave_idempotencia="vv").ordem_id
    assert m.posicao()[:2] == (50, 50)
    m.exec.cancelar(ANA, oid)
    assert m.posicao()[:2] == (100, 0)


def test_corrida_cancelamento_durante_a_transmissao_avisa_a_corretora(m):
    oid = m.compra_validada()
    m.corretora.ao_enviar = lambda: m.exec.cancelar(ANA, oid)
    r = m.exec.transmitir(oid)
    assert r.status is S.CANCELADA and r.enviada
    assert m.corretora.canceladas == [oid]                      # a corretora recebeu a ordem e depois o cancelamento
    assert m.conta() == (1_000_000, 0) and m.status(oid) is S.CANCELADA
    assert m.resultados("ORDEM_TRANSMITIR") == ["ENVIADA_APOS_CANCELAMENTO"]


@pytest.mark.parametrize("preparar,estado", [(_executada, "EXECUTADA")])
def test_tc_rn16_ordem_em_estado_final_nao_pode_ser_cancelada(m, preparar, estado):
    oid = preparar(m)
    with pytest.raises(TransicaoInvalidaError):
        m.exec.cancelar(ANA, oid)
    assert m.resultados("ORDEM_CANCELAR") == ["RECUSADA_ESTADO_" + estado] and m.corretora.canceladas == []


def test_tc_rn16_ordem_rejeitada_nao_pode_ser_cancelada(m):
    oid = m.compra_enviada()
    m.exec.processar_rejeicao(oid)
    with pytest.raises(TransicaoInvalidaError):
        m.exec.cancelar(ANA, oid)


def test_tc_rn15_ordem_de_outro_investidor_nao_pode_ser_cancelada(m):
    oid = m.compra_enviada(usuario=ANA)
    with pytest.raises(AutorizacaoError):
        m.exec.cancelar(BETO, oid)
    assert m.status(oid) is S.ENVIADA and m.conta() == (650_000, 350_000) and m.corretora.canceladas == []
    assert m.resultados("ORDEM_CANCELAR") == ["NEGADO"]


@pytest.mark.parametrize("ruim", [999, 0, -1, "1", None, True])
def test_ordem_inexistente_responde_igual_a_ordem_alheia(m, ruim):
    with pytest.raises(AutorizacaoError):
        m.exec.cancelar(ANA, ruim)


@pytest.mark.parametrize("usuario", [
    Administrador(5, "Adm", "adm@orion.com", "h"), AnalistaRisco(6, "Rita", "r@orion.com", "h"),
    Auditor(7, "Cris", "c@orion.com", "h"),
])
def test_tc_rn15_so_investidor_cancela_ordem(m, usuario):
    oid = m.compra_enviada()
    with pytest.raises(AutorizacaoError):
        m.exec.cancelar(usuario, oid)
    assert m.status(oid) is S.ENVIADA


def test_tc_rn14_corretora_indisponivel_deixa_o_cancelamento_pendente_e_a_ordem_intacta(m):
    oid = m.compra_enviada()
    m.corretora.indisponivel = True
    r = m.exec.cancelar(ANA, oid)
    assert (r.pendente, r.cancelada, r.status) == (True, False, S.ENVIADA) and r.mensagem
    assert m.status(oid) is S.ENVIADA and m.conta() == (650_000, 350_000)
    assert m.resultados("ORDEM_CANCELAR") == ["FALHA_CORRETORA"]
    m.corretora.indisponivel = False
    assert m.exec.cancelar(ANA, oid).cancelada


def test_tc_rn17_corretora_diz_que_a_ordem_ja_foi_executada_cancelamento_recusado(m):
    oid = m.compra_enviada()
    m.corretora.ordem_finalizada = True
    with pytest.raises(TransicaoInvalidaError):
        m.exec.cancelar(ANA, oid)
    assert m.status(oid) is S.ENVIADA and m.conta() == (650_000, 350_000)
    assert m.resultados("ORDEM_CANCELAR") == ["RECUSADA_PELA_CORRETORA"]
    assert m.executar(oid, 100, 3500).status is S.EXECUTADA  # a execução que a corretora tem chega depois


def test_corrida_execucao_total_durante_o_cancelamento_vence_a_execucao(m):
    oid = m.compra_enviada()
    m.corretora.ao_cancelar = lambda: m.executar(oid, 100, 3500)
    with pytest.raises(TransicaoInvalidaError):
        m.exec.cancelar(ANA, oid)
    assert m.status(oid) is S.EXECUTADA and m.conta() == (650_000, 0)
    assert m.resultados("ORDEM_CANCELAR") == ["RECUSADA_ESTADO_EXECUTADA"]


def test_corrida_execucao_parcial_durante_o_cancelamento_libera_so_o_que_sobrou(m):
    oid = m.compra_enviada()
    m.corretora.ao_cancelar = lambda: m.executar(oid, 40, 3500)
    r = m.exec.cancelar(ANA, oid)
    assert r.status is S.CANCELADA
    assert m.conta() == (1_000_000 - 140_000, 0) and m.posicao()[0] == 140


def test_nao_ha_transacao_aberta_enquanto_a_corretora_cancela(m):
    oid = m.compra_enviada()
    vistas = []
    m.corretora.ao_cancelar = lambda: vistas.append(m.uow.ativa)
    m.exec.cancelar(ANA, oid)
    assert vistas == [False]


def test_tc_rnf14_falha_na_auditoria_desfaz_o_cancelamento(m):
    oid = m.compra_enviada()
    antes = (m.conta(), m.b.ordens[oid])
    m.auditoria.falhar_na_chamada = m.auditoria.chamadas + 1
    with pytest.raises(RuntimeError):
        m.exec.cancelar(ANA, oid)
    assert (m.conta(), m.b.ordens[oid]) == antes


def test_reserva_inconsistente_falha_alto_e_nao_altera_nada(m):
    from dataclasses import replace
    oid = m.compra_enviada()
    m.b.ordens[oid] = replace(m.b.ordens[oid], preco_reserva_centavos=None)
    antes = m.conta()
    with pytest.raises(ValidacaoError):
        m.exec.cancelar(ANA, oid)
    assert m.conta() == antes and m.status(oid) is S.ENVIADA


def test_tc_rn15_permissao_e_checada_mesmo_com_o_mesmo_id_da_ordem(m):
    oid = m.compra_enviada()
    intruso = Auditor(1, "Cris", "c@orion.com", "h")  # mesmo id do dono, perfil sem permissão
    with pytest.raises(AutorizacaoError):
        m.exec.cancelar(intruso, oid)
    assert m.status(oid) is S.ENVIADA and m.resultados("ORDEM_CANCELAR") == ["NEGADO"]
