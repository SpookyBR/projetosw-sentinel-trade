"""Esquema SQL, restrições, auditoria imutável e transações (TC-RF08, TC-RN01, TC-RN08, TC-RN11, TC-RNF14, TC-RNF15)."""
import sqlite3

import pytest

from sentinel.infra.banco import carregar_seed, conectar, criar_schema, transacao

AGORA = "2026-11-10T12:00:00+00:00"


def novo_usuario(conn, email="ana@orion.com", perfil="INVESTIDOR"):
    cur = conn.execute(
        "INSERT INTO usuarios (nome, email, hash_senha, perfil, criado_em) VALUES (?, ?, ?, ?, ?)",
        ("Ana", email, "scrypt$x", perfil, AGORA))
    return cur.lastrowid


def nova_ordem(conn, investidor_id, chave="k1", **sobrescrever):
    campos = dict(investidor_id=investidor_id, ticker="PETR4", lado="COMPRA", tipo="LIMITE", quantidade=100,
                  quantidade_executada=0, preco_centavos=3500, status="CRIADA", chave_idempotencia=chave,
                  criada_em=AGORA, atualizada_em=AGORA)
    campos.update(sobrescrever)
    nomes = ", ".join(campos)
    marcas = ", ".join("?" for _ in campos)
    return conn.execute("INSERT INTO ordens (%s) VALUES (%s)" % (nomes, marcas), list(campos.values())).lastrowid


def novo_registro_auditoria(conn):
    return conn.execute(
        "INSERT INTO auditoria (ocorrido_em, acao, resultado, correlacao_id, hash_registro) VALUES (?, ?, ?, ?, ?)",
        (AGORA, "LOGIN", "SUCESSO", "c-1", "h1")).lastrowid


# ---------- esquema e dados de demonstração ----------
def test_esquema_cria_as_14_tabelas(conn):
    nomes = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    assert nomes == {"usuarios", "mfa_segredos", "contas", "ativos", "posicoes", "limites_risco", "cotacoes",
                     "ordens", "execucoes", "fila_ordens", "auditoria", "notificacoes", "estado_sistema", "reservas"}


def test_esquema_pode_ser_executado_duas_vezes(conn):
    criar_schema(conn)
    carregar_seed(conn)
    assert conn.execute("SELECT count(*) FROM ativos").fetchone()[0] == 5


def test_seed_carrega_ativos_ficticios_e_nenhum_usuario(conn):
    tickers = {r["ticker"] for r in conn.execute("SELECT ticker FROM ativos")}
    assert tickers == {"PETR4", "VALE3", "ITUB4", "BOVA11", "HGLG11"}
    assert conn.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 0


def test_chaves_estrangeiras_estao_ativas(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_banco_em_arquivo_persiste_entre_conexoes(tmp_path):
    arquivo = tmp_path / "teste.db"
    c1 = conectar(arquivo)
    criar_schema(c1)
    novo_usuario(c1)
    c1.close()
    c2 = conectar(arquivo)
    assert c2.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 1
    c2.close()


# ---------- usuários e contas ----------
def test_email_e_unico_sem_diferenciar_maiusculas(conn):
    novo_usuario(conn, "ana@orion.com")
    with pytest.raises(sqlite3.IntegrityError):
        novo_usuario(conn, "ANA@orion.com")


def test_perfil_invalido_e_recusado(conn):
    with pytest.raises(sqlite3.IntegrityError):
        novo_usuario(conn, perfil="SUPERUSUARIO")


def test_conta_exige_usuario_existente(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contas (investidor_id) VALUES (999)")


def test_tc_rn01_banco_recusa_saldo_negativo(conn):
    uid = novo_usuario(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contas (investidor_id, saldo_disponivel_centavos) VALUES (?, -1)", (uid,))


def test_banco_recusa_deixar_o_saldo_negativo_por_atualizacao(conn):
    uid = novo_usuario(conn)
    conn.execute("INSERT INTO contas (investidor_id, saldo_disponivel_centavos) VALUES (?, 1000)", (uid,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE contas SET saldo_disponivel_centavos = saldo_disponivel_centavos - 1001 WHERE investidor_id = ?", (uid,))


# ---------- ativos, posições, limites ----------
@pytest.mark.parametrize("ticker", ["abc", "PETR", "PETR444", "PET R4", ""])
def test_ticker_fora_do_padrao_e_recusado(conn, ticker):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO ativos (ticker, tipo) VALUES (?, 'ACAO')", (ticker,))


def test_tipo_de_ativo_invalido_e_recusado(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO ativos (ticker, tipo) VALUES ('ABCD3', 'DERIVATIVO')")


def test_posicao_unica_por_investidor_e_ativo_e_sem_quantidade_negativa(conn):
    uid = novo_usuario(conn)
    conn.execute("INSERT INTO posicoes (investidor_id, ticker, quantidade_disponivel) VALUES (?, 'PETR4', 10)", (uid,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO posicoes (investidor_id, ticker, quantidade_disponivel) VALUES (?, 'PETR4', 5)", (uid,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE posicoes SET quantidade_disponivel = -1 WHERE investidor_id = ?", (uid,))


def test_posicao_exige_ativo_cadastrado(conn):
    uid = novo_usuario(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO posicoes (investidor_id, ticker) VALUES (?, 'ZZZZ9')", (uid,))


def test_limite_diario_nao_pode_ser_menor_que_o_por_operacao(conn):
    uid = novo_usuario(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO limites_risco VALUES (?, 100000, 50000)", (uid,))


# ---------- ordens ----------
def test_ordem_valida_e_aceita(conn):
    assert nova_ordem(conn, novo_usuario(conn)) == 1


def test_tc_rf08_mesma_chave_do_mesmo_investidor_e_recusada(conn):
    uid = novo_usuario(conn)
    nova_ordem(conn, uid, "k1")
    with pytest.raises(sqlite3.IntegrityError):
        nova_ordem(conn, uid, "k1")


def test_tc_rn08_mesma_chave_de_outro_investidor_e_permitida(conn):
    a, b = novo_usuario(conn, "a@orion.com"), novo_usuario(conn, "b@orion.com")
    nova_ordem(conn, a, "k1")
    nova_ordem(conn, b, "k1")


@pytest.mark.parametrize("campos", [
    dict(quantidade=0), dict(quantidade=-3), dict(status="QUALQUER"), dict(lado="TROCA"), dict(tipo="STOP"),
    dict(tipo="LIMITE", preco_centavos=None), dict(tipo="MERCADO", preco_centavos=3500),
    dict(preco_centavos=0), dict(quantidade_executada=101), dict(quantidade_executada=-1),
    dict(chave_idempotencia=""), dict(chave_idempotencia="x" * 65), dict(ticker="ZZZZ9"),
])
def test_ordem_invalida_e_recusada_pelo_banco(conn, campos):
    with pytest.raises(sqlite3.IntegrityError):
        nova_ordem(conn, novo_usuario(conn), **campos)


def test_ordem_a_mercado_sem_preco_e_aceita(conn):
    nova_ordem(conn, novo_usuario(conn), tipo="MERCADO", preco_centavos=None)


def test_fila_aceita_um_envio_e_um_cancelamento_por_ordem_mas_nao_dois_envios(conn):
    oid = nova_ordem(conn, novo_usuario(conn))
    inserir = "INSERT INTO fila_ordens (ordem_id, tipo, proxima_tentativa_em, criada_em) VALUES (?, ?, ?, ?)"
    conn.execute(inserir, (oid, "ENVIO", AGORA, AGORA))
    conn.execute(inserir, (oid, "CANCELAMENTO", AGORA, AGORA))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(inserir, (oid, "ENVIO", AGORA, AGORA))


def test_estado_da_fila_invalido_e_recusado(conn):
    oid = nova_ordem(conn, novo_usuario(conn))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO fila_ordens (ordem_id, tipo, estado, proxima_tentativa_em, criada_em) VALUES (?, 'ENVIO', 'TRAVADA', ?, ?)",
                     (oid, AGORA, AGORA))


# ---------- auditoria (imutável) ----------
def test_auditoria_aceita_inclusao(conn):
    novo_registro_auditoria(conn)
    assert conn.execute("SELECT count(*) FROM auditoria").fetchone()[0] == 1


def test_tc_rn11_auditoria_recusa_update(conn):
    rid = novo_registro_auditoria(conn)
    with pytest.raises(sqlite3.IntegrityError, match="imutável"):
        conn.execute("UPDATE auditoria SET resultado = 'FALHA' WHERE id = ?", (rid,))


def test_tc_rnf15_auditoria_recusa_delete(conn):
    rid = novo_registro_auditoria(conn)
    with pytest.raises(sqlite3.IntegrityError, match="imutável"):
        conn.execute("DELETE FROM auditoria WHERE id = ?", (rid,))
    assert conn.execute("SELECT count(*) FROM auditoria").fetchone()[0] == 1


def test_auditoria_recusa_apagar_tudo_de_uma_vez(conn):
    novo_registro_auditoria(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM auditoria")


# ---------- estado do sistema ----------
def test_estado_do_sistema_comeca_normal(conn):
    assert conn.execute("SELECT modo FROM estado_sistema").fetchone()["modo"] == "NORMAL"


def test_estado_do_sistema_tem_uma_unica_linha_e_modos_validos(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO estado_sistema VALUES (2, 'NORMAL', ?)", (AGORA,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE estado_sistema SET modo = 'DESLIGADO'")
    conn.execute("UPDATE estado_sistema SET modo = 'SEGURO'")


# ---------- transações ----------
def test_tc_rnf14_transacao_confirma_ao_final(conn):
    with transacao(conn):
        novo_usuario(conn)
    assert conn.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 1


def test_tc_rnf14_falha_no_meio_desfaz_tudo(conn):
    uid = novo_usuario(conn, "base@orion.com")
    with pytest.raises(sqlite3.IntegrityError):
        with transacao(conn):
            conn.execute("INSERT INTO contas (investidor_id, saldo_disponivel_centavos) VALUES (?, 5000)", (uid,))
            nova_ordem(conn, uid, "k1")
            nova_ordem(conn, uid, "k1")  # duplicada: a transação inteira deve ser desfeita
    assert conn.execute("SELECT count(*) FROM contas").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM ordens").fetchone()[0] == 0


def test_transacao_desfaz_tambem_em_erro_do_proprio_codigo(conn):
    class Falha(Exception):
        pass
    with pytest.raises(Falha):
        with transacao(conn):
            novo_usuario(conn)
            raise Falha()
    assert conn.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 0
    assert not conn.in_transaction


def test_conexao_continua_utilizavel_apos_rollback(conn):
    with pytest.raises(ZeroDivisionError):
        with transacao(conn):
            1 / 0
    with transacao(conn):
        novo_usuario(conn)
    assert conn.execute("SELECT count(*) FROM usuarios").fetchone()[0] == 1
