"""Controle de acesso por perfil (TC-RN15, TC-RNF01, TC-RNF08)."""
import pytest

from sentinel.dominio.excecoes import AutorizacaoError
from sentinel.dominio.usuario import Administrador, AnalistaRisco, Auditor, Investidor, Permissao
from sentinel.seguranca.controle_acesso import exigir_permissao, exigir_proprio_investidor, requer_permissao

HASH = "scrypt$x"


def investidor(id_=1):
    return Investidor(id_, "Ana", "ana@orion.example", HASH)


def admin():
    return Administrador(2, "Adm", "adm@orion.example", HASH)


def auditor():
    return Auditor(3, "Aud", "aud@orion.example", HASH)


def analista():
    return AnalistaRisco(4, "Ris", "ris@orion.example", HASH)


def test_exigir_permissao_devolve_o_solicitante_autorizado():
    ana = investidor()
    assert exigir_permissao(ana, Permissao.ENVIAR_ORDEM) is ana


@pytest.mark.parametrize("solicitante, permissao", [
    (admin(), Permissao.ENVIAR_ORDEM),          # administrador não envia ordens
    (auditor(), Permissao.CANCELAR_ORDEM),      # auditor só lê
    (investidor(), Permissao.GERIR_ATIVOS),
    (investidor(), Permissao.GERIR_LIMITES_RISCO),
    (analista(), Permissao.ENVIAR_ORDEM),       # analista de risco não envia ordens
    (analista(), Permissao.GERIR_ATIVOS),       # nem gere ativos
    (analista(), Permissao.GERIR_INVESTIDORES),
    (analista(), Permissao.CONSULTAR_AUDITORIA),
    (admin(), Permissao.ACOMPANHAR_ORDENS_RISCO),
    (investidor(), Permissao.CONSULTAR_AUDITORIA),
])
def test_perfil_sem_a_permissao_e_negado(solicitante, permissao):
    with pytest.raises(AutorizacaoError):
        exigir_permissao(solicitante, permissao)


@pytest.mark.parametrize("ausente", [None, "admin", 1, {"perfil": "ADMINISTRADOR"}, object()])
def test_falha_segura_solicitante_invalido_e_negado(ausente):
    with pytest.raises(AutorizacaoError):
        exigir_permissao(ausente, Permissao.ENVIAR_ORDEM)
    with pytest.raises(AutorizacaoError):
        exigir_proprio_investidor(ausente, 1)


@pytest.mark.parametrize("solicitante, permissao", [
    (analista(), Permissao.GERIR_LIMITES_RISCO),
    (analista(), Permissao.ACOMPANHAR_ORDENS_RISCO),
    (admin(), Permissao.GERIR_ATIVOS),
    (admin(), Permissao.GERIR_LIMITES_RISCO),
    (auditor(), Permissao.CONSULTAR_AUDITORIA),
])
def test_cada_perfil_tem_as_permissoes_do_seu_papel(solicitante, permissao):
    assert exigir_permissao(solicitante, permissao) is solicitante


def test_investidor_acessa_os_proprios_dados():
    ana = investidor(1)
    assert exigir_proprio_investidor(ana, 1) is ana


def test_tc_rnf08_investidor_nao_acessa_dados_de_outro():
    with pytest.raises(AutorizacaoError):
        exigir_proprio_investidor(investidor(1), 2)


@pytest.mark.parametrize("outro", [admin(), auditor(), analista()])
def test_outros_perfis_nao_acessam_carteira_de_investidor(outro):
    with pytest.raises(AutorizacaoError):
        exigir_proprio_investidor(outro, outro.id)


class _Servico:
    chamadas = 0

    @requer_permissao(Permissao.ENVIAR_ORDEM)
    def enviar(self, solicitante, quantidade, *, preco=1):
        type(self).chamadas += 1
        return (solicitante.id, quantidade, preco)


def test_decorador_deixa_passar_quem_tem_permissao_e_repassa_argumentos():
    assert _Servico().enviar(investidor(7), 10, preco=5) == (7, 10, 5)


def test_decorador_barra_sem_executar_o_metodo():
    antes = _Servico.chamadas
    for intruso in (admin(), auditor(), None):
        with pytest.raises(AutorizacaoError):
            _Servico().enviar(intruso, 10)
    assert _Servico.chamadas == antes


def test_decorador_preserva_nome_e_docstring():
    assert _Servico.enviar.__name__ == "enviar"
