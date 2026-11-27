"""Gestão de ativos e limites e acompanhamento de risco (TC-RF14, TC-RF18, TC-RN03, TC-RN15, TC-RN19)."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.status_ordem import StatusOrdem as S
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor
from sentinel.integracoes.bolsa_gateway import RespostaBolsa, StatusBolsa
from sentinel.servicos.administracao_service import AdministracaoService

from ._ambiente import Ambiente
from ._fabricas import novo_usuario


class Cenario:
    def __init__(self, conn):
        self.a = Ambiente(conn)
        self.cadastrados = []
        self.servico = AdministracaoService(conn, self.a.auditoria, self.a.modo, self.a.relogio,
                                            ao_cadastrar_ativo=lambda t, p: self.cadastrados.append((t, p)))
        self.admin = novo_usuario(conn, email="adm@orion.example", perfil="ADMINISTRADOR", nome="Adm")
        self.analista = novo_usuario(conn, email="risco@orion.example", perfil="ANALISTA_RISCO", nome="Risco")
        self.auditor = novo_usuario(conn, email="aud@orion.example", perfil="AUDITOR", nome="Aud")

    def auditoria(self, acao):
        return [dict(r) for r in self.a.conn.execute(
            "SELECT usuario_id, resultado, detalhe FROM auditoria WHERE acao = ? ORDER BY id", (acao,))]


@pytest.fixture
def c(conn):
    return Cenario(conn)


# ---------- ativos ----------
def test_tc_rf14_admin_cadastra_ativo_com_cotacao_inicial(c):
    ativo = c.servico.cadastrar_ativo(c.admin, "wege3", "ACAO", 4200)
    assert (ativo.ticker, ativo.habilitado) == ("WEGE3", True)
    assert c.cadastrados == [("WEGE3", 4200)]
    assert c.a.conn.execute("SELECT preco_centavos FROM cotacoes WHERE ticker = 'WEGE3'").fetchone()[0] == 4200
    [reg] = c.auditoria("ATIVO_ALTERADO")
    assert reg["usuario_id"] == c.admin.id and '"WEGE3"' in reg["detalhe"]


def test_ativo_duplicado_ou_invalido_e_recusado_sem_auditar_sucesso(c):
    with pytest.raises(ValidacaoError):
        c.servico.cadastrar_ativo(c.admin, "PETR4", "ACAO", 100)
    with pytest.raises(ValidacaoError):
        c.servico.cadastrar_ativo(c.admin, "WEGE3", "CRIPTO", 100)
    assert c.auditoria("ATIVO_ALTERADO") == []


def test_desabilitar_ativo_bloqueia_novas_ordens(c):
    c.servico.alterar_habilitacao(c.admin, "PETR4", False)
    r = c.a.comprar()
    assert (r.status, r.motivo.value) == (S.REJEITADA, "ATIVO_INDISPONIVEL")
    [reg] = c.auditoria("ATIVO_ALTERADO")
    assert '"antes": true' in reg["detalhe"] and '"depois": false' in reg["detalhe"]


# ---------- limites ----------
@pytest.mark.parametrize("perfil", ["admin", "analista"])
def test_tc_rf18_admin_e_analista_ajustam_limite_com_auditoria(c, perfil):
    usuario = getattr(c, perfil)
    inv = c.a.investidor.id
    c.servico.definir_limite(usuario, inv, 100_000, 200_000)
    limite = c.servico.consultar_limite(usuario, inv)
    assert (limite.max_por_operacao_centavos, limite.max_diario_centavos) == (100_000, 200_000)
    [reg] = c.auditoria("LIMITE_ALTERADO")
    assert reg["usuario_id"] == usuario.id
    assert '"antes": [1000000, 3000000]' in reg["detalhe"] and '"depois": [100000, 200000]' in reg["detalhe"]
    r = c.a.comprar()  # R$ 3.500 > novo limite por operação de R$ 1.000
    assert r.motivo.value == "LIMITE_EXCEDIDO"


def test_limite_invalido_ou_de_quem_nao_e_investidor_e_recusado(c):
    with pytest.raises(ValidacaoError):
        c.servico.definir_limite(c.admin, c.a.investidor.id, 200_000, 100_000)  # diário menor que por operação
    with pytest.raises(ValidacaoError):
        c.servico.definir_limite(c.admin, c.admin.id, 100, 100)
    with pytest.raises(ValidacaoError):
        c.servico.definir_limite(c.admin, 9999, 100, 100)
    assert c.auditoria("LIMITE_ALTERADO") == []


# ---------- permissões (RN15, RN19) ----------
@pytest.mark.parametrize("perfil,operacao", [
    ("investidor", lambda s, u: s.definir_limite(u, u.id, 1, 1)),
    ("auditor", lambda s, u: s.definir_limite(u, 1, 1, 1)),
    ("analista", lambda s, u: s.cadastrar_ativo(u, "WEGE3", "ACAO", 100)),
    ("analista", lambda s, u: s.alterar_habilitacao(u, "PETR4", False)),
    ("investidor", lambda s, u: s.listar_ativos(u)),
    ("admin", lambda s, u: s.ordens_rejeitadas(u)),
    ("investidor", lambda s, u: s.ordens_rejeitadas(u)),
    ("investidor", lambda s, u: s.listar_investidores(u)),
    ("auditor", lambda s, u: s.painel(u)),
])
def test_tc_rn19_perfil_sem_permissao_e_negado_e_auditado(c, perfil, operacao):
    usuario = c.a.investidor if perfil == "investidor" else getattr(c, perfil)
    with pytest.raises(AutorizacaoError):
        operacao(c.servico, usuario)
    [reg] = c.auditoria("ACESSO_NEGADO")
    assert reg["usuario_id"] == usuario.id and reg["resultado"] == "NEGADO"


def test_lista_de_investidores_nao_expoe_dados_de_login(c):
    lista = c.servico.listar_investidores(c.analista)
    assert [i.email for i in lista] == ["ana@orion.example"]
    assert not hasattr(lista[0], "hash_senha")


# ---------- acompanhamento de risco (UC16) ----------
def test_tc_rf18_analista_lista_rejeitadas_com_o_motivo(c):
    c.a.comprar(chave_idempotencia="limite", quantidade=1000)                  # limite por operação
    c.a.vender(chave_idempotencia="posicao", quantidade=150)                   # posição insuficiente
    oid = c.a.comprar(chave_idempotencia="corretora").ordem_id                 # validada...
    c.a.execucao.aplicar_resposta(oid, RespostaBolsa(oid, StatusBolsa.REJEITADA, 0, None, "B1"))  # ...e recusada
    c.a.comprar(chave_idempotencia="ok", quantidade=1)                         # válida: não aparece
    lista = c.servico.ordens_rejeitadas(c.analista)
    assert [(r.ordem.id, r.motivo) for r in lista] == [
        (3, "CORRETORA"), (2, "POSICAO_INSUFICIENTE"), (1, "LIMITE_EXCEDIDO")]
    assert lista[1].descricao == "Quantidade insuficiente do ativo na carteira."


def test_painel_mostra_modo_e_fila(c):
    c.a.comprar()
    c.a.modo.ativar("teste")
    p = c.servico.painel(c.analista)
    assert (p.modo, p.politica, p.fila["PENDENTE"]) == ("SEGURO", "ENFILEIRAR", 1)
    assert c.servico.painel(c.admin).modo == "SEGURO"
