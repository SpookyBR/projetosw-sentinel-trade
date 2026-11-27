"""Auditoria imutável no banco e verificação da cadeia (TC-RN11, TC-RNF15, TC-RNF16)."""
import sqlite3

import pytest

from sentinel.dominio.excecoes import AutorizacaoError
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.verificador_auditoria import VerificadorAuditoria
from tests.integracao._fabricas import Relogio, novo_usuario


@pytest.fixture
def auditoria(conn):
    servico = AuditoriaService(conn, Relogio())
    for i in range(5):
        servico.registrar("LOGIN", "SUCESSO", "c%d" % i, usuario_id=i + 1, detalhe={"i": i})
    return servico


@pytest.fixture
def auditor(conn):
    return novo_usuario(conn, email="auditor@orion.example", perfil="AUDITOR", nome="Aud")


def test_tc_rnf15_update_na_auditoria_e_bloqueado_pelo_banco(auditoria, conn):
    with pytest.raises(sqlite3.DatabaseError, match="imutável"):
        conn.execute("UPDATE auditoria SET resultado = 'FALHA' WHERE id = 1")


def test_tc_rnf15_delete_na_auditoria_e_bloqueado_pelo_banco(auditoria, conn):
    with pytest.raises(sqlite3.DatabaseError, match="imutável"):
        conn.execute("DELETE FROM auditoria WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0] == 5


def test_tc_rnf16_cadeia_intacta_e_verificada(auditoria, conn, auditor):
    r = VerificadorAuditoria(conn, Relogio()).verificar(auditor)
    assert r.integra and r.total_verificados == 5


def test_tc_rnf16_adulteracao_por_quem_remove_o_gatilho_e_detectada(auditoria, conn, auditor):
    """Simula um invasor com acesso direto ao arquivo do banco: tira o gatilho e altera um registro."""
    conn.execute("DROP TRIGGER auditoria_sem_update")
    conn.execute("UPDATE auditoria SET resultado = 'SUCESSO', usuario_id = 99 WHERE id = 3")
    r = VerificadorAuditoria(conn, Relogio()).verificar(auditor)
    assert not r.integra and r.primeiro_registro_invalido == 3 and r.motivo == "conteúdo alterado"


def test_tc_rnf16_remocao_no_meio_da_cadeia_e_detectada(auditoria, conn, auditor):
    conn.execute("DROP TRIGGER auditoria_sem_delete")
    conn.execute("DELETE FROM auditoria WHERE id = 2")
    r = VerificadorAuditoria(conn, Relogio()).verificar(auditor)
    assert not r.integra and r.primeiro_registro_invalido == 3 and r.motivo == "encadeamento quebrado"


def test_resultado_da_verificacao_fica_na_propria_auditoria(auditoria, conn, auditor):
    conn.execute("DROP TRIGGER auditoria_sem_update")
    conn.execute("UPDATE auditoria SET acao = 'LOGOUT' WHERE id = 4")
    VerificadorAuditoria(conn, Relogio()).verificar(auditor)
    ultimo = conn.execute("SELECT acao, resultado, detalhe FROM auditoria ORDER BY id DESC LIMIT 1").fetchone()
    assert ultimo["acao"] == "CONSULTA_AUDITORIA" and ultimo["resultado"] == "FALHA" and '"integra": false' in ultimo["detalhe"]


@pytest.mark.parametrize("perfil", ["INVESTIDOR", "ADMINISTRADOR"])
def test_so_o_auditor_pode_verificar(auditoria, conn, perfil):
    intruso = novo_usuario(conn, email="x@orion.example", perfil=perfil)
    with pytest.raises(AutorizacaoError):
        VerificadorAuditoria(conn, Relogio()).verificar(intruso)
    with pytest.raises(AutorizacaoError):
        VerificadorAuditoria(conn, Relogio()).verificar(None)
