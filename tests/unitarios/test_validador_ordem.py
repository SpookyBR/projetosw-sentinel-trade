"""Validação de ordens antes da transmissão (TC-RF07, TC-RN01 a TC-RN07, TC-RNF23, TC-RN15)."""
from datetime import datetime, timedelta

import pytest

from sentinel.dominio.ativo import Ativo
from sentinel.dominio.conta import Conta
from sentinel.dominio.cotacao import Cotacao
from sentinel.dominio.excecoes import AutorizacaoError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.ordem import OrdemCompra, OrdemVenda
from sentinel.dominio.posicao import Posicao
from sentinel.dominio.rejeicao import MotivoRejeicao as M
from sentinel.dominio.rejeicao import OrdemRejeitadaError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA, CalendarioPregao
from sentinel.servicos.risco_service import RiscoService
from sentinel.servicos.validador_ordem import ValidadorOrdem

AGORA = datetime(2026, 11, 18, 11, 0, 0, tzinfo=FUSO_BRASILIA)  # quarta-feira, pregão aberto
PRECO = 3500


def validador(**kw):
    return ValidadorOrdem(CalendarioPregao(), RiscoService(), **kw)


def compra(qtd=100, tipo="LIMITE", preco=PRECO, chave="k1", investidor=1):
    return OrdemCompra(investidor, "PETR4", qtd, tipo, chave, preco_centavos=preco if tipo == "LIMITE" else None)


def venda(qtd=50, tipo="MERCADO", preco=None, chave="k2"):
    return OrdemVenda(1, "PETR4", qtd, tipo, chave, preco_centavos=preco if tipo == "LIMITE" else None)


def contexto(**sobrescrever):
    ctx = dict(
        ativo=Ativo("PETR4", "ACAO"),
        conta=Conta(1, saldo_disponivel_centavos=1_000_000),
        posicao=Posicao(1, "PETR4", quantidade_disponivel=100, preco_medio_centavos=3000),
        limite=LimiteRisco(1, 1_000_000, 3_000_000),
        cotacao=Cotacao("PETR4", PRECO, AGORA - timedelta(seconds=2)),
        acumulado_dia_centavos=0,
        agora=AGORA,
    )
    ctx.update(sobrescrever)
    return ctx


def motivo(ordem, **sobrescrever):
    with pytest.raises(OrdemRejeitadaError) as info:
        validador().validar(ordem, **contexto(**sobrescrever))
    return info.value.motivo


# ---------- caminho feliz ----------
def test_tc_rf07_compra_a_limite_valida_devolve_valor_e_reserva():
    r = validador().validar(compra(100, preco=3500), **contexto())
    assert (r.valor_operacao_centavos, r.reserva, r.preco_referencia_centavos) == (350_000, 350_000, 3500)


def test_tc_rf07_compra_a_mercado_usa_a_cotacao():
    r = validador().validar(compra(100, tipo="MERCADO"), **contexto())
    assert (r.valor_operacao_centavos, r.reserva) == (350_000, 350_000)


def test_tc_rf07_venda_valida_reserva_a_quantidade():
    r = validador().validar(venda(50), **contexto())
    assert (r.valor_operacao_centavos, r.reserva) == (175_000, 50)


def test_validar_nao_altera_ordem_conta_nem_posicao():
    ordem, ctx = compra(), contexto()
    validador().validar(ordem, **ctx)
    assert ordem.status is StatusOrdem.CRIADA and ordem.historico == ()
    assert (ctx["conta"].saldo_disponivel_centavos, ctx["conta"].saldo_reservado_centavos) == (1_000_000, 0)
    assert (ctx["posicao"].quantidade_disponivel, ctx["posicao"].quantidade_reservada) == (100, 0)


# ---------- saldo e posição (RN01, RN02) ----------
def test_tc_rn01_saldo_insuficiente_rejeita_a_compra():
    assert motivo(compra(100), conta=Conta(1, saldo_disponivel_centavos=349_999)) is M.SALDO_INSUFICIENTE


def test_tc_rn01_saldo_exato_aceita_a_compra():
    validador().validar(compra(100), **contexto(conta=Conta(1, saldo_disponivel_centavos=350_000)))


def test_tc_rn01_saldo_reservado_nao_conta_como_disponivel():
    conta = Conta(1, saldo_disponivel_centavos=100_000, saldo_reservado_centavos=900_000)
    assert motivo(compra(100), conta=conta) is M.SALDO_INSUFICIENTE


def test_tc_rn02_posicao_insuficiente_rejeita_a_venda():
    assert motivo(venda(51), posicao=Posicao(1, "PETR4", quantidade_disponivel=50)) is M.POSICAO_INSUFICIENTE


def test_tc_rn02_posicao_exata_aceita_a_venda():
    validador().validar(venda(50), **contexto(posicao=Posicao(1, "PETR4", quantidade_disponivel=50)))


def test_tc_rn02_quantidade_reservada_nao_pode_ser_vendida_de_novo():
    posicao = Posicao(1, "PETR4", quantidade_disponivel=10, quantidade_reservada=90)
    assert motivo(venda(50), posicao=posicao) is M.POSICAO_INSUFICIENTE


def test_tc_rn02_venda_a_descoberto_sem_posicao_e_rejeitada():
    assert motivo(venda(1), posicao=None) is M.POSICAO_INSUFICIENTE


def test_compra_nao_precisa_de_posicao():
    validador().validar(compra(), **contexto(posicao=None))


# ---------- limites de risco (RN03) ----------
def test_tc_rn03_limite_por_operacao_rejeita():
    assert motivo(compra(100), limite=LimiteRisco(1, 349_999, 3_000_000)) is M.LIMITE_EXCEDIDO


def test_tc_rn03_limite_diario_rejeita_com_acumulado():
    assert motivo(compra(100), acumulado_dia_centavos=2_700_000) is M.LIMITE_EXCEDIDO


# ---------- mercado e ativo (RN04, RN05) ----------
@pytest.mark.parametrize("agora", [
    datetime(2026, 11, 18, 9, 59, 59, tzinfo=FUSO_BRASILIA),
    datetime(2026, 11, 18, 17, 0, 0, tzinfo=FUSO_BRASILIA),
    datetime(2026, 11, 21, 12, 0, 0, tzinfo=FUSO_BRASILIA),  # sábado
])
def test_tc_rn04_mercado_fechado_rejeita(agora):
    cotacao = Cotacao("PETR4", PRECO, agora - timedelta(seconds=1))
    assert motivo(compra(), agora=agora, cotacao=cotacao) is M.MERCADO_FECHADO


def test_tc_rn05_ativo_desabilitado_rejeita():
    assert motivo(compra(), ativo=Ativo("PETR4", "ACAO", habilitado=False)) is M.ATIVO_INDISPONIVEL


# ---------- cotação e faixa de preço (RN06, RN07) ----------
def test_tc_rn07_cotacao_obsoleta_bloqueia_ordem_a_mercado():
    velha = Cotacao("PETR4", PRECO, AGORA - timedelta(seconds=11))
    assert motivo(compra(tipo="MERCADO"), cotacao=velha) is M.COTACAO_OBSOLETA


def test_tc_rn07_cotacao_com_exatamente_10_segundos_ainda_vale():
    limite_idade = Cotacao("PETR4", PRECO, AGORA - timedelta(seconds=10))
    validador().validar(compra(tipo="MERCADO"), **contexto(cotacao=limite_idade))


def test_tc_rn07_idade_maxima_e_configuravel():
    cotacao = Cotacao("PETR4", PRECO, AGORA - timedelta(seconds=20))
    validador(idade_maxima_cotacao=timedelta(seconds=30)).validar(compra(tipo="MERCADO"), **contexto(cotacao=cotacao))


def test_tc_rn06_ordem_a_limite_usa_a_ultima_cotacao_mesmo_antiga_como_referencia_de_faixa():
    velha = Cotacao("PETR4", PRECO, AGORA - timedelta(minutes=5))
    validador().validar(compra(preco=3500), **contexto(cotacao=velha))


@pytest.mark.parametrize("preco", [3850, 3150])
def test_tc_rn06_preco_exatamente_na_borda_da_faixa_e_aceito(preco):
    validador().validar(compra(100, preco=preco), **contexto())


@pytest.mark.parametrize("preco", [3851, 3149, 7000, 1])
def test_tc_rn06_preco_fora_da_faixa_e_rejeitado(preco):
    assert motivo(compra(100, preco=preco)) is M.PRECO_FORA_DA_FAIXA


def test_tc_rn06_faixa_e_configuravel():
    validador(faixa_preco_percentual=20).validar(compra(100, preco=4100), **contexto())


def test_cotacao_com_horario_no_futuro_e_invalida():
    futura = Cotacao("PETR4", PRECO, AGORA + timedelta(seconds=5))
    with pytest.raises(ValidacaoError):
        validador().validar(compra(), **contexto(cotacao=futura))


# ---------- precedência: a primeira regra violada decide ----------
def test_mercado_fechado_vem_antes_de_saldo():
    agora = datetime(2026, 11, 18, 20, 0, tzinfo=FUSO_BRASILIA)
    cotacao = Cotacao("PETR4", PRECO, agora)
    assert motivo(compra(), agora=agora, cotacao=cotacao, conta=Conta(1)) is M.MERCADO_FECHADO


def test_limite_vem_antes_de_saldo():
    assert motivo(compra(100), conta=Conta(1), limite=LimiteRisco(1, 100, 200)) is M.LIMITE_EXCEDIDO


# ---------- segurança e consistência (RN15, RNF05, RN16) ----------
def test_tc_rn15_conta_de_outro_investidor_e_recusada():
    with pytest.raises(AutorizacaoError):
        validador().validar(compra(), **contexto(conta=Conta(2, saldo_disponivel_centavos=1_000_000)))


def test_tc_rn15_limite_ou_posicao_de_outro_investidor_e_recusado():
    with pytest.raises(AutorizacaoError):
        validador().validar(compra(), **contexto(limite=LimiteRisco(2, 1_000_000, 3_000_000)))
    with pytest.raises(AutorizacaoError):
        validador().validar(venda(), **contexto(posicao=Posicao(2, "PETR4", 100)))


@pytest.mark.parametrize("campo,valor", [
    ("ativo", Ativo("VALE3", "ACAO")),
    ("cotacao", Cotacao("VALE3", PRECO, AGORA)),
    ("posicao", Posicao(1, "VALE3", 100)),
])
def test_dados_de_outro_ativo_sao_recusados(campo, valor):
    with pytest.raises(ValidacaoError):
        validador().validar(venda(), **contexto(**{campo: valor}))


@pytest.mark.parametrize("estado", [StatusOrdem.VALIDADA, StatusOrdem.REJEITADA])
def test_tc_rn16_so_valida_ordem_no_estado_criada(estado):
    ordem = compra()
    if estado is StatusOrdem.REJEITADA:
        ordem.transicionar(StatusOrdem.REJEITADA)
    else:
        ordem.transicionar(StatusOrdem.VALIDADA)
    with pytest.raises(TransicaoInvalidaError):
        validador().validar(ordem, **contexto())


def test_tc_rnf05_mensagem_ao_usuario_nao_vaza_numeros_da_regra():
    with pytest.raises(OrdemRejeitadaError) as info:
        validador().validar(compra(100), **contexto(conta=Conta(1, saldo_disponivel_centavos=123)))
    assert "123" not in info.value.mensagem_usuario and "350000" not in info.value.mensagem_usuario
    assert "necessario=350000" in info.value.detalhe and "disponivel=123" in info.value.detalhe


@pytest.mark.parametrize("m", list(M))
def test_todo_motivo_tem_mensagem_propria_para_o_usuario(m):
    assert OrdemRejeitadaError(m).mensagem_usuario


@pytest.mark.parametrize("kw", [
    dict(idade_maxima_cotacao=timedelta(0)), dict(idade_maxima_cotacao=timedelta(seconds=-1)),
    dict(faixa_preco_percentual=0), dict(faixa_preco_percentual=-5), dict(faixa_preco_percentual=2.5),
    dict(faixa_preco_percentual=True),
])
def test_configuracao_invalida_do_validador_e_recusada(kw):
    with pytest.raises(ValidacaoError):
        validador(**kw)
