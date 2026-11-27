"""O banco aceita o perfil Analista de Risco e continua recusando perfis desconhecidos (TC-RF03, TC-RF18)."""
import sqlite3

import pytest

AGORA = "2026-11-15T12:00:00+00:00"


def inserir(conn, perfil, email):
    return conn.execute(
        "INSERT INTO usuarios (nome, email, hash_senha, perfil, criado_em) VALUES (?, ?, ?, ?, ?)",
        ("Rita", email, "scrypt$x", perfil, AGORA))


def test_banco_aceita_perfil_analista_de_risco(conn):
    inserir(conn, "ANALISTA_RISCO", "rita@orion.com")
    perfil = conn.execute("SELECT perfil FROM usuarios WHERE email = ?", ("rita@orion.com",)).fetchone()[0]
    assert perfil == "ANALISTA_RISCO"


@pytest.mark.parametrize("perfil", ["INVESTIDOR", "ADMINISTRADOR", "AUDITOR"])
def test_banco_continua_aceitando_os_perfis_anteriores(conn, perfil):
    inserir(conn, perfil, "%s@orion.com" % perfil.lower())


@pytest.mark.parametrize("perfil", ["ANALISTA", "SUPERUSUARIO", ""])
def test_banco_recusa_perfil_desconhecido(conn, perfil):
    with pytest.raises(sqlite3.IntegrityError):
        inserir(conn, perfil, "x@orion.com")
