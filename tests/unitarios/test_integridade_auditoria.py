"""Verificação pura da cadeia de hashes (TC-RNF16)."""
import dataclasses

from sentinel.dominio.auditoria import RegistroAuditoria, calcular_hash
from sentinel.dominio.integridade_auditoria import verificar_cadeia


def _cadeia(n):
    registros, anterior = [], None
    for i in range(1, n + 1):
        h = calcular_hash(anterior, "2026-11-10T12:00:0%d+00:00" % i, i, "LOGIN", "SUCESSO", "c%d" % i, None)
        registros.append(RegistroAuditoria(i, "2026-11-10T12:00:0%d+00:00" % i, i, "LOGIN", "SUCESSO", "c%d" % i, None, anterior, h))
        anterior = h
    return registros


def test_cadeia_vazia_e_integra():
    r = verificar_cadeia([])
    assert r.integra and r.total_verificados == 0


def test_cadeia_correta_e_integra():
    r = verificar_cadeia(_cadeia(5))
    assert r.integra and r.total_verificados == 5 and r.primeiro_registro_invalido is None


def test_registro_alterado_e_apontado():
    cadeia = _cadeia(5)
    cadeia[2] = dataclasses.replace(cadeia[2], resultado="FALHA")
    r = verificar_cadeia(cadeia)
    assert not r.integra and r.primeiro_registro_invalido == 3 and r.motivo == "conteúdo alterado"


def test_registro_removido_do_meio_quebra_o_encadeamento():
    cadeia = _cadeia(5)
    del cadeia[2]
    r = verificar_cadeia(cadeia)
    assert not r.integra and r.primeiro_registro_invalido == 4 and r.motivo == "encadeamento quebrado"


def test_registros_trocados_de_ordem_sao_detectados():
    cadeia = _cadeia(4)
    cadeia[1], cadeia[2] = cadeia[2], cadeia[1]
    assert not verificar_cadeia(cadeia).integra


def test_primeiro_registro_com_hash_anterior_e_recusado():
    cadeia = _cadeia(2)
    cadeia[0] = dataclasses.replace(cadeia[0], hash_anterior="f" * 64)
    assert not verificar_cadeia(cadeia).integra


def test_alterar_o_proprio_hash_tambem_e_detectado():
    cadeia = _cadeia(3)
    cadeia[1] = dataclasses.replace(cadeia[1], hash_registro="0" * 64)
    assert not verificar_cadeia(cadeia).integra


def test_limite_conhecido_remover_os_ultimos_registros_nao_e_detectado():
    """Documenta a limitação: sem âncora externa, cortar a cauda da cadeia deixa o resto íntegro."""
    assert verificar_cadeia(_cadeia(5)[:3]).integra
