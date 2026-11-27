"""ContaRepositorio: saldo disponível e reservado (TC-RN01, TC-RN09, TC-RNF14)."""
import pytest

from sentinel.dominio.excecoes import SaldoInsuficienteError, ValidacaoError
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from tests.integracao._fabricas import novo_usuario


def test_criar_e_obter_conta(conn):
    usuario = novo_usuario(conn)
    repo = ContaRepositorio(conn)
    repo.criar(usuario.id, 100_000)
    conta = repo.obter(usuario.id)
    assert conta.saldo_disponivel_centavos == 100_000 and conta.saldo_reservado_centavos == 0


def test_obter_conta_inexistente_devolve_none(conn):
    assert ContaRepositorio(conn).obter(999) is None


def test_um_investidor_nao_tem_duas_contas(conn):
    usuario = novo_usuario(conn)
    repo = ContaRepositorio(conn)
    repo.criar(usuario.id)
    with pytest.raises(ValidacaoError, match="já possui conta"):
        repo.criar(usuario.id)


def test_conta_de_investidor_inexistente_e_recusada(conn):
    with pytest.raises(ValidacaoError, match="inexistente"):
        ContaRepositorio(conn).criar(999)


def test_saldo_inicial_negativo_e_recusado(conn):
    usuario = novo_usuario(conn)
    with pytest.raises(ValidacaoError):
        ContaRepositorio(conn).criar(usuario.id, -1)


def test_tc_rn09_reserva_e_liberacao_sao_gravadas(conn):
    usuario = novo_usuario(conn)
    repo = ContaRepositorio(conn)
    repo.criar(usuario.id, 100_000)
    conta = repo.obter(usuario.id)
    conta.reservar(30_000)
    repo.salvar(conta)
    lida = repo.obter(usuario.id)
    assert (lida.saldo_disponivel_centavos, lida.saldo_reservado_centavos) == (70_000, 30_000)
    lida.liberar(30_000)
    repo.salvar(lida)
    assert repo.obter(usuario.id).saldo_disponivel_centavos == 100_000


def test_tc_rn01_reserva_acima_do_saldo_falha_e_nada_e_gravado(conn):
    usuario = novo_usuario(conn)
    repo = ContaRepositorio(conn)
    repo.criar(usuario.id, 1_000)
    conta = repo.obter(usuario.id)
    with pytest.raises(SaldoInsuficienteError):
        conta.reservar(2_000)
    assert repo.obter(usuario.id).saldo_disponivel_centavos == 1_000


def test_salvar_conta_inexistente_falha(conn):
    from sentinel.dominio.conta import Conta
    with pytest.raises(ValidacaoError):
        ContaRepositorio(conn).salvar(Conta(999, 10))
