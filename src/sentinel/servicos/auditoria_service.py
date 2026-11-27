"""Serviço de auditoria (RF10): grava eventos com hash encadeado e permite consulta restrita.

Para o encadeamento não bifurcar, ler o último hash e inserir o novo registro acontecem na mesma
transação (BEGIN IMMEDIATE). Se o chamador já abriu uma transação, o registro participa dela:
nesse caso, se o chamador desfizer a transação, o registro some junto. Para auditar uma falha que
será desfeita, registre depois do ROLLBACK, ou em transação própria.
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from typing import Callable, Mapping

from sentinel.dominio.auditoria import (AcaoAuditoria, RegistroAuditoria, ResultadoAuditoria, calcular_hash,
                                        sanitizar_detalhe, validar_correlacao)
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.excecoes import AutorizacaoError
from sentinel.dominio.validacao import converter_enum, inteiro_positivo
from sentinel.repositorios._comum import para_iso
from sentinel.repositorios.auditoria_repositorio import AuditoriaRepositorio
from sentinel.servicos._comum import agora_utc, transacao_ou_existente


def novo_id_correlacao() -> str:
    return uuid.uuid4().hex


class AuditoriaService:
    def __init__(self, conn: sqlite3.Connection, relogio: Callable[[], datetime] = agora_utc) -> None:
        self._conn = conn
        self._repo = AuditoriaRepositorio(conn)
        self._relogio = relogio

    def registrar(self, acao: AcaoAuditoria | str, resultado: ResultadoAuditoria | str,
                  correlacao_id: str | None = None, usuario_id: int | None = None,
                  detalhe: Mapping[str, object] | str | None = None) -> RegistroAuditoria:
        """Grava um evento. `detalhe` é sanitizado (segredos mascarados, tamanho limitado)."""
        acao_valida = converter_enum(AcaoAuditoria, acao, "Ação de auditoria").value
        resultado_valido = converter_enum(ResultadoAuditoria, resultado, "Resultado de auditoria").value
        correlacao = validar_correlacao(correlacao_id) if correlacao_id is not None else novo_id_correlacao()
        if usuario_id is not None:
            inteiro_positivo(usuario_id, "Usuário")
        texto = sanitizar_detalhe(detalhe)
        momento = para_iso(self._relogio())
        with transacao_ou_existente(self._conn):
            anterior = self._repo.ultimo_hash()
            hash_novo = calcular_hash(anterior, momento, usuario_id, acao_valida, resultado_valido, correlacao, texto)
            return self._repo.inserir(RegistroAuditoria(
                0, momento, usuario_id, acao_valida, resultado_valido, correlacao, texto, anterior, hash_novo))

    def consultar(self, solicitante: Usuario, *, correlacao_id: str | None = None, acao: AcaoAuditoria | str | None = None,
                  usuario_id: int | None = None, limite: int = 100) -> list[RegistroAuditoria]:
        """Consulta da trilha. Só perfis com CONSULTAR_AUDITORIA (Auditor, RN15); a própria consulta é auditada."""
        if not isinstance(solicitante, Usuario) or not solicitante.tem_permissao(Permissao.CONSULTAR_AUDITORIA):
            self.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO,
                           usuario_id=solicitante.id if isinstance(solicitante, Usuario) else None,
                           detalhe={"recurso": "auditoria"})
            raise AutorizacaoError("consulta de auditoria negada")
        if correlacao_id is not None:
            validar_correlacao(correlacao_id)
        acao_filtro = converter_enum(AcaoAuditoria, acao, "Ação de auditoria").value if acao is not None else None
        with transacao_ou_existente(self._conn):
            resultado = self._repo.listar(correlacao_id=correlacao_id, acao=acao_filtro,
                                          usuario_id=usuario_id, limite=limite)
            self.registrar(AcaoAuditoria.CONSULTA_AUDITORIA, ResultadoAuditoria.SUCESSO, usuario_id=solicitante.id,
                           detalhe={"filtros": {"correlacao_id": correlacao_id, "acao": acao_filtro, "usuario_id": usuario_id}})
        return resultado
