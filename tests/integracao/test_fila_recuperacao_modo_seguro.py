"""Fila de ordens, recuperação ao reiniciar e modo de indisponibilidade segura (TC-RNF12, TC-RNF13, TC-RF17, TC-RN14,
TC-RN17, TC-RN18, TC-RNF14, TC-RNF17, TC-RNF21). Worker, bolsa simulada e SQLite reais."""
import time

import pytest

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.usuario import Administrador, AnalistaRisco
from sentinel.infra.adaptadores import AuditoriaOrdens, CotacoesSQLite, OrdensSQLite, RelogioFuncao
from sentinel.infra.banco import carregar_seed, conectar, criar_schema, transacao
from sentinel.infra.recuperacao import recuperar_fila
from sentinel.infra.retentativa import PoliticaRetentativa
from sentinel.infra.worker_fila import Desfecho, WorkerEmSegundoPlano, WorkerFila
from sentinel.integracoes._simulacao import ComportamentoSimulado
from sentinel.integracoes.bolsa_gateway import BolsaGatewaySimulada
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.estado_sistema_repositorio import EstadoSistemaRepositorio
from sentinel.repositorios.execucao_repositorio import ExecucaoRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.calendario_pregao import CalendarioPregao
from sentinel.servicos.execucao_ordem_service import ExecucaoOrdemService
from sentinel.servicos.modo_seguro_service import ModoOperacao, ModoSeguroService, SistemaIndisponivelError
from sentinel.servicos.ordem_service import OrdemService
from sentinel.servicos.risco_service import RiscoService
from sentinel.servicos.validador_ordem import ValidadorOrdem

from ._ambiente import QTD_PETR4, SALDO, Ambiente, NotificacoesGravadas
from ._fabricas import Relogio


def carteira(a):
    c, p = a.conta(), a.posicao()
    return (c.saldo_disponivel_centavos, c.saldo_reservado_centavos, p.quantidade_disponivel, p.quantidade_reservada)


def execucoes(a, oid):
    return len(ExecucaoRepositorio(a.conn).listar_da_ordem(oid))


# =====================================================================================  fila
def test_tc_rnf12_ordem_enfileirada_com_worker_parado_e_processada_quando_ele_volta(conn):
    a = Ambiente(conn)
    oid = a.comprar().ordem_id
    assert a.ordem(oid).status is S.VALIDADA and a.bolsa.ordens_recebidas == 0  # nada foi transmitido ainda
    [r] = a.worker.processar_pendentes()
    assert (r.desfecho, r.status_ordem) == (Desfecho.PROCESSADO, S.EXECUTADA)
    assert a.fila() == {"PENDENTE": 0, "PROCESSANDO": 0, "CONCLUIDA": 1}
    assert a.acoes_auditadas()[-2:] == ["ORDEM_ENVIADA", "ORDEM_EXECUTADA"]


def test_tc_rf10_cancelamento_pela_fila_libera_a_reserva_e_notifica(conn):
    a = Ambiente(conn, politica_bolsa="SEM_EXECUCAO")
    oid = a.comprar().ordem_id
    a.worker.processar_pendentes()
    assert a.ordem(oid).status is S.ENVIADA
    a.execucao.solicitar_cancelamento(a.investidor, oid)
    [r] = a.worker.processar_pendentes()
    assert (r.tipo.value, r.status_ordem) == ("CANCELAMENTO", S.CANCELADA)
    assert carteira(a) == (SALDO, 0, QTD_PETR4, 0)
    assert a.notificador.tipos() == ["ORDEM_CANCELADA"]


def test_tc_rn10_parcial_cancela_so_o_restante(conn):
    a = Ambiente(conn, politica_bolsa="PARCIAL")
    oid = a.comprar(quantidade=10).ordem_id
    a.worker.processar_pendentes()
    assert (a.ordem(oid).status, a.ordem(oid).quantidade_executada) == (S.PARCIALMENTE_EXECUTADA, 5)
    a.execucao.solicitar_cancelamento(a.investidor, oid)
    a.worker.processar_pendentes()
    o = a.ordem(oid)
    assert (o.status, o.quantidade_executada) == (S.CANCELADA, 5)
    assert carteira(a) == (SALDO - 5 * 3500, 0, QTD_PETR4 + 5, 0)


def test_rejeicao_pela_bolsa_libera_a_reserva(conn):
    a = Ambiente(conn, politica_bolsa="REJEITAR")
    oid = a.vender().ordem_id
    [r] = a.worker.processar_pendentes()
    assert r.status_ordem is S.REJEITADA and carteira(a) == (SALDO, 0, QTD_PETR4, 0)


def test_cancelamentos_tem_prioridade_na_fila(conn):
    a = Ambiente(conn, politica_bolsa="SEM_EXECUCAO")
    primeira = a.comprar(chave_idempotencia="p1", quantidade=10).ordem_id
    a.worker.processar_pendentes()
    segunda = a.comprar(chave_idempotencia="p2", quantidade=10).ordem_id  # envio pendente
    a.execucao.solicitar_cancelamento(a.investidor, primeira)            # cancelamento pedido depois
    tipos = [(r.tipo.value, r.ordem_id) for r in a.worker.processar_pendentes()]
    assert tipos == [("CANCELAMENTO", primeira), ("ENVIO", segunda)]


def test_item_de_ordem_ja_finalizada_e_so_concluido(conn):
    a = Ambiente(conn)
    oid = a.comprar().ordem_id
    a.worker.processar_pendentes()
    with transacao(conn):  # um item repetido para a mesma ordem (ex.: reenfileirado por engano)
        conn.execute("UPDATE fila_ordens SET estado = 'PENDENTE' WHERE ordem_id = ?", (oid,))
    [r] = a.worker.processar_pendentes()
    assert r.desfecho is Desfecho.JA_FINALIZADA and execucoes(a, oid) == 1


def test_worker_em_segundo_plano_processa_com_conexao_propria(tmp_path):
    caminho = tmp_path / "sentinel.db"
    conn = conectar(caminho)
    criar_schema(conn)
    carregar_seed(conn)
    a = Ambiente(conn)
    bolsa = BolsaGatewaySimulada()

    def fabrica():
        c = conectar(caminho)
        auditoria = AuditoriaService(c, a.relogio)
        execucao = ExecucaoOrdemService(c, auditoria, NotificacoesGravadas(), a.relogio)
        worker = WorkerFila(c, bolsa, execucao, relogio=a.relogio)
        return (lambda: len(worker.processar_pendentes())), c.close

    fundo = WorkerEmSegundoPlano(fabrica, intervalo_segundos=0.05)
    fundo.iniciar()
    try:
        oid = a.comprar().ordem_id
        limite = time.monotonic() + 5
        while a.ordem(oid).status is not S.EXECUTADA and time.monotonic() < limite:
            time.sleep(0.05)
    finally:
        fundo.parar()
    assert a.ordem(oid).status is S.EXECUTADA and not fundo.ativo
    conn.close()


def test_tc_rnf21_dois_workers_em_paralelo_nao_processam_a_mesma_ordem_duas_vezes(tmp_path):
    caminho = tmp_path / "sentinel.db"
    conn = conectar(caminho)
    criar_schema(conn)
    carregar_seed(conn)
    a = Ambiente(conn)
    ids = [a.comprar(chave_idempotencia="k%d" % i, quantidade=10).ordem_id for i in range(8)]
    bolsa = BolsaGatewaySimulada(ComportamentoSimulado(latencia_segundos=0.01))

    def fabrica():
        c = conectar(caminho)
        execucao = ExecucaoOrdemService(c, AuditoriaService(c, a.relogio), NotificacoesGravadas(), a.relogio)
        worker = WorkerFila(c, bolsa, execucao, relogio=a.relogio)
        return (lambda: len(worker.processar_pendentes())), c.close

    fundos = [WorkerEmSegundoPlano(fabrica, intervalo_segundos=0.02) for _ in range(2)]
    for f in fundos:
        f.iniciar()
    try:
        limite = time.monotonic() + 10
        while any(a.ordem(i).status is not S.EXECUTADA for i in ids) and time.monotonic() < limite:
            time.sleep(0.05)
    finally:
        for f in fundos:
            f.parar()
    assert all(a.ordem(i).status is S.EXECUTADA for i in ids)
    assert all(execucoes(a, i) == 1 for i in ids)
    assert carteira(a)[:2] == (SALDO - 8 * 35_000, 0)
    conn.close()


# =====================================================================================  recuperação
def test_tc_rnf13_item_que_ficou_processando_volta_e_e_processado_uma_vez(conn):
    a = Ambiente(conn)
    oid = a.comprar().ordem_id
    with transacao(conn):  # o worker reservou o item e o processo "caiu"
        FilaRepositorio(conn).reservar_proximo(a.relogio())
    assert a.worker.processar_pendentes() == []  # sem recuperação, ninguém pega o item
    rel = recuperar_fila(conn, a.auditoria, a.relogio)
    assert (rel.itens_devolvidos, rel.pendentes) == (1, 1)
    a.worker.processar_pendentes()
    assert a.ordem(oid).status is S.EXECUTADA and execucoes(a, oid) == 1
    assert "FILA_RECUPERADA" in a.acoes_auditadas()


def test_tc_rn17_queda_depois_da_bolsa_executar_nao_executa_de_novo(conn):
    a = Ambiente(conn)
    oid = a.comprar().ordem_id
    with transacao(conn):
        FilaRepositorio(conn).reservar_proximo(a.relogio())
    a.bolsa.enviar_ordem(a.execucao.ordem_para_bolsa(a.ordem(oid)))  # a bolsa executou; o processo caiu antes de gravar
    assert a.ordem(oid).status is S.VALIDADA

    novo_worker = WorkerFila(conn, a.bolsa, ExecucaoOrdemService(conn, a.auditoria, a.notificador, a.relogio),
                             relogio=a.relogio)  # "reinício"
    recuperar_fila(conn, a.auditoria, a.relogio)
    novo_worker.processar_pendentes()
    assert a.ordem(oid).status is S.EXECUTADA
    assert a.bolsa.ordens_recebidas == 1 and execucoes(a, oid) == 1
    assert carteira(a) == (SALDO - 350_000, 0, QTD_PETR4 + 100, 0)


def test_reinicio_com_banco_em_arquivo_nao_perde_ordens(tmp_path):
    caminho = tmp_path / "sentinel.db"
    conn = conectar(caminho)
    criar_schema(conn)
    carregar_seed(conn)
    a = Ambiente(conn)
    ids = [a.comprar(chave_idempotencia="r%d" % i, quantidade=10).ordem_id for i in range(3)]
    with transacao(conn):
        FilaRepositorio(conn).reservar_proximo(a.relogio())  # uma em andamento no momento da queda
    conn.close()

    novo = conectar(caminho)  # processo novo
    relogio = Relogio(a.relogio())
    auditoria = AuditoriaService(novo, relogio)
    rel = recuperar_fila(novo, auditoria, relogio)
    assert (rel.itens_devolvidos, rel.pendentes) == (1, 3)
    worker = WorkerFila(novo, BolsaGatewaySimulada(), ExecucaoOrdemService(novo, auditoria, NotificacoesGravadas(), relogio),
                        relogio=relogio)
    assert len(worker.processar_pendentes()) == 3
    estados = {r["status"] for r in novo.execute("SELECT status FROM ordens WHERE id IN (?, ?, ?)", ids)}
    assert estados == {"EXECUTADA"}
    novo.close()


def test_ordem_validada_fora_da_fila_e_reenfileirada(conn):
    a = Ambiente(conn)
    oid = a.comprar().ordem_id
    conn.execute("DELETE FROM fila_ordens WHERE ordem_id = ?", (oid,))
    rel = recuperar_fila(conn, a.auditoria, a.relogio)
    assert rel.ordens_reenfileiradas == (oid,)
    a.worker.processar_pendentes()
    assert a.ordem(oid).status is S.EXECUTADA


def test_ordem_validada_sem_reserva_registrada(conn):
    a = Ambiente(conn)
    sem_fila = OrdemService(  # versão anterior: valida e reserva, mas não registra a reserva da ordem nem enfileira
        ordens=OrdensSQLite(conn), contas=ContaRepositorio(conn), posicoes=PosicaoRepositorio(conn),
        limites=LimiteRiscoRepositorio(conn), ativos=AtivoRepositorio(conn), cotacoes=CotacoesSQLite(conn),
        validador=ValidadorOrdem(CalendarioPregao(), RiscoService()), auditoria=AuditoriaOrdens(a.auditoria),
        notificador=a.notificador, unidade_de_trabalho=lambda: transacao(conn), relogio=RelogioFuncao(a.relogio))
    limite = sem_fila.criar(a.investidor, lado="COMPRA", ticker="PETR4", quantidade=10, tipo="LIMITE",
                            chave_idempotencia="L", preco_centavos=3500).ordem_id
    mercado = sem_fila.criar(a.investidor, lado="COMPRA", ticker="PETR4", quantidade=10, tipo="MERCADO",
                             chave_idempotencia="M").ordem_id
    rel = recuperar_fila(conn, a.auditoria, a.relogio)
    assert rel.reservas_reconstituidas == (limite,) and rel.ordens_reenfileiradas == (limite,)
    assert rel.ordens_sem_reserva == (mercado,)  # preço de referência desconhecido: análise manual
    resultado = conn.execute("SELECT resultado FROM auditoria WHERE acao = 'FILA_RECUPERADA'").fetchone()[0]
    assert resultado == "FALHA"
    a.worker.processar_pendentes()
    assert a.ordem(limite).status is S.EXECUTADA and a.ordem(mercado).status is S.VALIDADA


# =====================================================================================  modo seguro
def test_tc_rf17_bolsa_fora_ativa_o_modo_seguro_sem_alterar_a_carteira(conn):
    comp = ComportamentoSimulado()
    a = Ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(3, 0))
    oid = a.comprar().ordem_id
    antes = carteira(a)
    comp.derrubar()
    [r] = a.worker.processar_pendentes()
    assert r.desfecho is Desfecho.REAGENDADO and a.modo.modo_atual() is ModoOperacao.SEGURO
    assert a.ordem(oid).status is S.VALIDADA and carteira(a) == antes  # RN18
    assert "MODO_SEGURO" in a.acoes_auditadas()
    assert a.notificador.tipos() == ["FALHA_CORRETORA"]


def test_tc_rn14_enfileirar_aceita_a_ordem_com_aviso_e_nao_transmite_ate_voltar(conn):
    comp = ComportamentoSimulado()
    a = Ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0))
    a.comprar(chave_idempotencia="antes")
    comp.derrubar()
    a.worker.processar_pendentes()                       # entra em modo seguro
    r = a.enviar(chave_idempotencia="durante", quantidade=10)
    assert r.criacao.status is S.VALIDADA and r.aviso is not None
    assert "MODO_SEGURO" in a.notificador.tipos()
    chamadas = comp.chamadas
    assert a.worker.processar_pendentes() == []          # nada é transmitido em modo seguro
    a.relogio.avancar(seconds=1)
    a.worker.processar_pendentes()
    assert comp.chamadas == chamadas                     # verificação de saúde respeita o intervalo
    comp.restabelecer()
    a.relogio.avancar(seconds=5)
    resultados = a.worker.processar_pendentes()          # verificação de saúde passa: volta ao normal
    assert a.modo.modo_atual() is ModoOperacao.NORMAL
    assert sorted(r.status_ordem for r in resultados) == [S.EXECUTADA, S.EXECUTADA]
    assert a.bolsa.ordens_recebidas == 2                 # reprocessadas sem duplicidade


def test_tc_rn14_recusar_nao_cria_ordem_nem_reserva(conn):
    comp = ComportamentoSimulado()
    a = Ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0), politica_modo_seguro="RECUSAR")
    a.modo.ativar("teste")
    antes = carteira(a)
    with pytest.raises(SistemaIndisponivelError) as erro:
        a.enviar()
    assert "Nenhum valor foi reservado" in erro.value.mensagem_usuario
    assert conn.execute("SELECT COUNT(*) FROM ordens").fetchone()[0] == 0 and carteira(a) == antes
    assert a.acoes_auditadas()[-1] == "MODO_SEGURO"


def test_recusar_rejeita_ordem_pendente_quando_a_bolsa_cai_e_devolve_a_reserva(conn):
    comp = ComportamentoSimulado()
    a = Ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0), politica_modo_seguro="RECUSAR")
    oid = a.comprar().ordem_id
    comp.derrubar()
    [r] = a.worker.processar_pendentes()
    assert (r.desfecho, r.status_ordem) == (Desfecho.RECUSADO, S.REJEITADA)
    assert carteira(a) == (SALDO, 0, QTD_PETR4, 0)
    assert a.notificador.tipos() == ["FALHA_CORRETORA"]
    assert a.fila()["PENDENTE"] == 0


def test_cancelamento_pedido_em_modo_seguro_e_reprocessado_primeiro(conn):
    comp = ComportamentoSimulado()
    a = Ambiente(conn, comportamento=comp, politica=PoliticaRetentativa(2, 0), politica_bolsa="SEM_EXECUCAO")
    aberta = a.comprar(chave_idempotencia="aberta", quantidade=10).ordem_id
    a.worker.processar_pendentes()                                    # ENVIADA
    comp.derrubar()
    nova = a.comprar(chave_idempotencia="nova", quantidade=10).ordem_id
    a.worker.processar_pendentes()                                    # falha: modo seguro
    a.execucao.solicitar_cancelamento(a.investidor, aberta)           # pedido durante a indisponibilidade
    comp.restabelecer()
    a.relogio.avancar(seconds=10)
    ordem = [(r.tipo.value, r.ordem_id) for r in a.worker.processar_pendentes()]
    assert ordem == [("CANCELAMENTO", aberta), ("ENVIO", nova)]
    assert a.ordem(aberta).status is S.CANCELADA


def test_modo_seguro_fica_gravado_e_vale_depois_de_reiniciar(conn):
    a = Ambiente(conn)
    a.modo.ativar("teste")
    outro = ModoSeguroService(conn, AuditoriaService(conn, a.relogio))
    assert outro.em_modo_seguro()
    assert a.modo.ativar("de novo") is False  # já estava: não audita de novo
    assert a.acoes_auditadas().count("MODO_SEGURO") == 1


def test_administrador_liga_e_desliga_o_modo_seguro(conn):
    a = Ambiente(conn)
    admin = Administrador(a.investidor.id, "Adm", "adm@orion.example", "h")  # id existente, só para a auditoria
    assert a.modo.definir_pelo_administrador(admin, ativar=True)
    assert a.modo.em_modo_seguro()
    assert a.modo.definir_pelo_administrador(admin, ativar=False)
    linhas = conn.execute("SELECT usuario_id, detalhe FROM auditoria WHERE acao = 'MODO_SEGURO'").fetchall()
    assert len(linhas) == 2 and all(l["usuario_id"] == admin.id and '"manual"' in l["detalhe"] for l in linhas)


@pytest.mark.parametrize("perfil", ["investidor", "analista"])
def test_tc_rn19_so_o_administrador_altera_o_modo(conn, perfil):
    a = Ambiente(conn)
    usuario = a.investidor if perfil == "investidor" else AnalistaRisco(a.investidor.id, "An", "an@orion.example", "h")
    with pytest.raises(AutorizacaoError):
        a.modo.definir_pelo_administrador(usuario, ativar=True)
    assert not a.modo.em_modo_seguro() and a.acoes_auditadas()[-1] == "ACESSO_NEGADO"


def test_estado_do_sistema_recusa_modo_invalido(conn):
    with pytest.raises(ValidacaoError):
        EstadoSistemaRepositorio(conn).definir("DESLIGADO", Relogio()())
    assert EstadoSistemaRepositorio(conn).obter().modo == "NORMAL"
