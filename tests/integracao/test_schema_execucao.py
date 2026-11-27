"""Schema de execuções: preço de reserva por ordem e id externo único por ordem (TC-RN09, TC-RN17)."""
import sqlite3

import pytest


def _colunas(conn, tabela):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % tabela)}


def _ordem(conn, chave="k1", preco_reserva=None):
    conn.execute("INSERT OR IGNORE INTO usuarios (id, nome, email, hash_senha, perfil, criado_em)"
                 " VALUES (1, 'Ana', 'ana@orion.com', 'h', 'INVESTIDOR', 't')")
    uid = 1
    tk = conn.execute("SELECT ticker FROM ativos LIMIT 1").fetchone()[0]
    cur = conn.execute(
        "INSERT INTO ordens (investidor_id, ticker, lado, tipo, quantidade, preco_centavos, preco_reserva_centavos,"
        " status, chave_idempotencia, criada_em, atualizada_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (uid, tk, "COMPRA", "LIMITE", 10, 100, preco_reserva, "ENVIADA", chave, "t", "t"))
    return cur.lastrowid


def test_colunas_novas_existem(conn):
    assert "preco_reserva_centavos" in _colunas(conn, "ordens")
    assert "id_externo" in _colunas(conn, "execucoes")


def test_preco_de_reserva_zero_ou_negativo_e_recusado(conn):
    for ruim in (0, -1):
        with pytest.raises(sqlite3.IntegrityError):
            _ordem(conn, chave="r%d" % ruim, preco_reserva=ruim)


def test_preco_de_reserva_pode_ser_nulo_ou_positivo(conn):
    _ordem(conn, "a", None)
    _ordem(conn, "b", 100)


def _exec(conn, oid, ext):
    conn.execute("INSERT INTO execucoes (ordem_id, quantidade, preco_centavos, executada_em, id_externo)"
                 " VALUES (?,?,?,?,?)", (oid, 1, 100, "t", ext))


def test_mesmo_id_externo_na_mesma_ordem_e_recusado(conn):
    oid = _ordem(conn)
    _exec(conn, oid, "e1")
    with pytest.raises(sqlite3.IntegrityError):
        _exec(conn, oid, "e1")


def test_mesmo_id_externo_em_ordens_diferentes_e_aceito(conn):
    _exec(conn, _ordem(conn, "a"), "e1")
    _exec(conn, _ordem(conn, "b"), "e1")
