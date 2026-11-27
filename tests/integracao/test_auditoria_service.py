"""AuditoriaService: registro encadeado e consulta restrita (TC-RF15, TC-RN11, TC-RN15)."""
import pytest

from sentinel.dominio.auditoria import AcaoAuditoria, calcular_hash
from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.infra.banco import transacao
from sentinel.servicos.auditoria_service import AuditoriaService
from tests.integracao._fabricas import Relogio, novo_usuario


@pytest.fixture
def auditoria(conn):
    return AuditoriaService(conn, Relogio())


def test_primeiro_registro_nao_tem_hash_anterior(auditoria):
    r = auditoria.registrar("LOGIN", "SUCESSO", "c1", usuario_id=None)
    assert r.hash_anterior is None and r.id == 1
    assert r.hash_registro == calcular_hash(None, r.ocorrido_em, None, "LOGIN", "SUCESSO", "c1", None)


def test_registros_formam_uma_cadeia(auditoria):
    a = auditoria.registrar("LOGIN", "SUCESSO", "c1")
    b = auditoria.registrar("MFA", "SUCESSO", "c1")
    c = auditoria.registrar("ORDEM_CRIADA", "SUCESSO", "c2", usuario_id=3, detalhe={"ordem": 9})
    assert b.hash_anterior == a.hash_registro and c.hash_anterior == b.hash_registro


def test_enums_e_textos_equivalentes_dao_o_mesmo_registro(auditoria):
    r = auditoria.registrar(AcaoAuditoria.LOGIN, "SUCESSO", "c1")
    assert r.acao == "LOGIN"


def test_correlacao_e_gerada_quando_nao_informada(auditoria):
    a = auditoria.registrar("LOGIN", "SUCESSO")
    b = auditoria.registrar("LOGIN", "SUCESSO")
    assert a.correlacao_id and a.correlacao_id != b.correlacao_id


@pytest.mark.parametrize("acao, resultado, correlacao, usuario", [
    ("INVENTADA", "SUCESSO", None, None), ("LOGIN", "TALVEZ", None, None),
    ("LOGIN", "SUCESSO", "id com espaço", None), ("LOGIN", "SUCESSO", None, 0), ("LOGIN", "SUCESSO", None, "7"),
])
def test_entradas_invalidas_sao_recusadas_e_nada_e_gravado(auditoria, conn, acao, resultado, correlacao, usuario):
    with pytest.raises(ValidacaoError):
        auditoria.registrar(acao, resultado, correlacao, usuario)
    assert conn.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0] == 0


def test_segredos_no_detalhe_nao_sao_gravados(auditoria, conn):
    auditoria.registrar("LOGIN", "FALHA", "c1", detalhe={"senha": "Abc12345678", "motivo": "x"})
    gravado = conn.execute("SELECT detalhe FROM auditoria").fetchone()[0]
    assert "Abc12345678" not in gravado and "x" in gravado


def test_registrar_fora_de_transacao_confirma_sozinho(auditoria, conn):
    auditoria.registrar("LOGIN", "SUCESSO", "c1")
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0] == 1


def test_registrar_participa_da_transacao_do_chamador(auditoria, conn):
    """Se o chamador desfaz, o registro some junto (por isso o aviso na docstring do serviço)."""
    with pytest.raises(RuntimeError):
        with transacao(conn):
            auditoria.registrar("LOGIN", "SUCESSO", "c1")
            raise RuntimeError("falha de negócio")
    assert conn.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0] == 0


def test_cadeia_continua_depois_de_um_rollback(auditoria, conn):
    a = auditoria.registrar("LOGIN", "SUCESSO", "c1")
    with pytest.raises(RuntimeError):
        with transacao(conn):
            auditoria.registrar("MFA", "SUCESSO", "c1")
            raise RuntimeError()
    b = auditoria.registrar("LOGOUT", "SUCESSO", "c1")
    assert b.hash_anterior == a.hash_registro


# ---------- consulta ----------
def _auditor(conn):
    return novo_usuario(conn, email="auditor@orion.example", perfil="AUDITOR", nome="Aud")


def test_tc_rn15_auditor_consulta_e_filtra(auditoria, conn):
    auditor = _auditor(conn)
    auditoria.registrar("LOGIN", "SUCESSO", "c1", usuario_id=5)
    auditoria.registrar("ORDEM_CRIADA", "SUCESSO", "c2", usuario_id=5)
    auditoria.registrar("ORDEM_CRIADA", "SUCESSO", "c3", usuario_id=6)
    assert len(auditoria.consultar(auditor, acao="ORDEM_CRIADA")) == 2
    assert [r.correlacao_id for r in auditoria.consultar(auditor, correlacao_id="c3")] == ["c3"]
    assert {r.usuario_id for r in auditoria.consultar(auditor, usuario_id=5, acao=AcaoAuditoria.LOGIN)} == {5}


def test_consulta_vem_do_mais_recente_e_respeita_o_limite(auditoria, conn):
    auditor = _auditor(conn)
    for i in range(5):
        auditoria.registrar("LOGIN", "SUCESSO", "c%d" % i)
    ultimos = auditoria.consultar(auditor, limite=2, acao="LOGIN")
    assert [r.correlacao_id for r in ultimos] == ["c4", "c3"]


def test_a_propria_consulta_e_auditada(auditoria, conn):
    auditor = _auditor(conn)
    auditoria.consultar(auditor)
    registros = auditoria.consultar(auditor, acao="CONSULTA_AUDITORIA")
    assert registros and registros[-1].usuario_id == auditor.id


@pytest.mark.parametrize("perfil", ["INVESTIDOR", "ADMINISTRADOR"])
def test_tc_rn15_outros_perfis_nao_consultam_e_a_tentativa_fica_registrada(auditoria, conn, perfil):
    intruso = novo_usuario(conn, email="x@orion.example", perfil=perfil)
    with pytest.raises(AutorizacaoError):
        auditoria.consultar(intruso)
    negado = _auditoria_do_auditor(auditoria, conn, "ACESSO_NEGADO")
    assert negado and negado[0].usuario_id == intruso.id and negado[0].resultado == "NEGADO"


def _auditoria_do_auditor(auditoria, conn, acao):
    auditor = _auditor(conn)
    return auditoria.consultar(auditor, acao=acao)


def test_consulta_sem_solicitante_e_negada(auditoria):
    with pytest.raises(AutorizacaoError):
        auditoria.consultar(None)


@pytest.mark.parametrize("filtro", [{"correlacao_id": "a b"}, {"acao": "NAO_EXISTE"}, {"usuario_id": -1}])
def test_filtros_invalidos_sao_recusados(auditoria, conn, filtro):
    with pytest.raises(ValidacaoError):
        auditoria.consultar(_auditor(conn), **filtro)
