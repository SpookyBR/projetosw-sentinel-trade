"""LimiteRiscoRepositorio (TC-RN03)."""
import pytest

from sentinel.dominio.excecoes import LimiteRiscoError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from tests.integracao._fabricas import novo_usuario


def test_sem_limite_definido_devolve_none(conn):
    ana = novo_usuario(conn)
    assert LimiteRiscoRepositorio(conn).obter(ana.id) is None


def test_definir_e_ler_limite(conn):
    ana = novo_usuario(conn)
    repo = LimiteRiscoRepositorio(conn)
    repo.salvar(LimiteRisco(ana.id, 500_000, 2_000_000))
    limite = repo.obter(ana.id)
    assert (limite.max_por_operacao_centavos, limite.max_diario_centavos) == (500_000, 2_000_000)


def test_alterar_limite_substitui_o_anterior(conn):
    ana = novo_usuario(conn)
    repo = LimiteRiscoRepositorio(conn)
    repo.salvar(LimiteRisco(ana.id, 500_000, 2_000_000))
    repo.salvar(LimiteRisco(ana.id, 100_000, 300_000))
    assert repo.obter(ana.id).max_por_operacao_centavos == 100_000
    assert conn.execute("SELECT COUNT(*) FROM limites_risco").fetchone()[0] == 1


def test_tc_rn03_limite_lido_do_banco_barra_operacao_acima_do_teto(conn):
    ana = novo_usuario(conn)
    repo = LimiteRiscoRepositorio(conn)
    repo.salvar(LimiteRisco(ana.id, 500_000, 2_000_000))
    limite = repo.obter(ana.id)
    limite.verificar(500_000)
    with pytest.raises(LimiteRiscoError):
        limite.verificar(500_001)
    with pytest.raises(LimiteRiscoError):
        limite.verificar(400_000, acumulado_dia_centavos=1_700_000)


def test_limite_para_investidor_inexistente_e_recusado(conn):
    with pytest.raises(ValidacaoError):
        LimiteRiscoRepositorio(conn).salvar(LimiteRisco(999, 100, 200))
