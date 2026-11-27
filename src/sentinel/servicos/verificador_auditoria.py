"""Verificação da integridade da trilha de auditoria (RNF16)."""
from __future__ import annotations

import sqlite3
from typing import Callable
from datetime import datetime

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.excecoes import AutorizacaoError
from sentinel.dominio.integridade_auditoria import ResultadoVerificacao, verificar_cadeia
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.repositorios.auditoria_repositorio import AuditoriaRepositorio
from sentinel.servicos._comum import agora_utc
from sentinel.servicos.auditoria_service import AuditoriaService


class VerificadorAuditoria:
    def __init__(self, conn: sqlite3.Connection, relogio: Callable[[], datetime] = agora_utc) -> None:
        self._repo = AuditoriaRepositorio(conn)
        self._auditoria = AuditoriaService(conn, relogio)

    def verificar(self, solicitante: Usuario) -> ResultadoVerificacao:
        """Confere a cadeia inteira. Exige CONSULTAR_AUDITORIA e registra quem pediu e o resultado."""
        if not isinstance(solicitante, Usuario) or not solicitante.tem_permissao(Permissao.CONSULTAR_AUDITORIA):
            self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO,
                                      usuario_id=solicitante.id if isinstance(solicitante, Usuario) else None,
                                      detalhe={"recurso": "verificacao_auditoria"})
            raise AutorizacaoError("verificação de auditoria negada")
        registros = self._repo.percorrer()
        try:
            resultado = verificar_cadeia(registros)
        finally:
            registros.close()  # libera o cursor mesmo se a verificação parar no primeiro erro
        self._auditoria.registrar(
            AcaoAuditoria.CONSULTA_AUDITORIA, ResultadoAuditoria.SUCESSO if resultado.integra else ResultadoAuditoria.FALHA,
            usuario_id=solicitante.id,
            detalhe={"verificacao": "cadeia", "integra": resultado.integra, "verificados": resultado.total_verificados,
                     "primeiro_invalido": resultado.primeiro_registro_invalido})
        return resultado
