"""Notificação de eventos críticos ao investidor (RF13, RN13, UC21).

Eventos críticos (RN13): execução (total ou parcial), rejeição, cancelamento e falha. O modo seguro também
avisa o investidor quando a ordem fica enfileirada (RN14). Qualquer outro tipo é recusado.

Fluxo em duas etapas (caixa de saída):
1. `enviar` (porta Notificador, chamada pelos serviços de ordem): grava a notificação e audita, DENTRO da
   transação de quem chamou. Se a operação for desfeita, a notificação some junto: ninguém é avisado de
   algo que não aconteceu (RNF14);
2. `despachar_pendentes` (chamado pelo worker): entrega as pendentes pelo canal externo simulado, com
   timeout e retentativa, FORA de transação, e marca como enviadas. Canal fora do ar: as notificações
   continuam pendentes e saem no próximo ciclo; a entrega é idempotente pelo id.

A consulta (`listar`) só devolve as notificações do próprio investidor (RNF22).
"""
from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime
from enum import Enum
from typing import Callable

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.excecoes import RetentativasEsgotadasError, ValidacaoError
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import converter_enum, inteiro_positivo
from sentinel.infra.retentativa import PoliticaRetentativa, chamar_integracao
from sentinel.infra.timeout import TIMEOUT_PADRAO_SEGUNDOS
from sentinel.integracoes.notificador import NotificadorExterno
from sentinel.repositorios.notificacao_repositorio import Notificacao, NotificacaoRepositorio
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.servicos._comum import agora_utc, transacao_ou_existente
from sentinel.servicos.auditoria_service import AuditoriaService

_log = logging.getLogger("sentinel.notificacao")


class TipoNotificacao(str, Enum):
    """Eventos que geram notificação (RN13 e RN14)."""

    ORDEM_EXECUTADA = "ORDEM_EXECUTADA"
    ORDEM_PARCIALMENTE_EXECUTADA = "ORDEM_PARCIALMENTE_EXECUTADA"
    ORDEM_REJEITADA = "ORDEM_REJEITADA"
    ORDEM_CANCELADA = "ORDEM_CANCELADA"
    FALHA_CORRETORA = "FALHA_CORRETORA"
    MODO_SEGURO = "MODO_SEGURO"


class NotificacaoService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        auditoria: AuditoriaService,
        canal: NotificadorExterno,
        *,
        relogio: Callable[[], datetime] = agora_utc,
        politica: PoliticaRetentativa = PoliticaRetentativa(),
        timeout_segundos: float = TIMEOUT_PADRAO_SEGUNDOS,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._conn = conn
        self._auditoria = auditoria
        self._canal = canal
        self._relogio = relogio
        self._politica = politica
        self._timeout = timeout_segundos
        self._dormir = dormir
        self._repo = NotificacaoRepositorio(conn)
        self._usuarios = UsuarioRepositorio(conn)

    # ------------------------------------------------------------------ porta Notificador
    def enviar(self, usuario_id: int, tipo: str, mensagem: str) -> None:
        """Registra a notificação de um evento crítico (na transação de quem chamou) e audita."""
        tipo_valido = converter_enum(TipoNotificacao, tipo, "Tipo de notificação")
        inteiro_positivo(usuario_id, "Usuário")
        with transacao_ou_existente(self._conn):
            destinatario = self._usuarios.obter_por_id(usuario_id)
            if destinatario is None or not destinatario.tem_permissao(Permissao.RECEBER_NOTIFICACOES):
                raise ValidacaoError("Destinatário de notificação inválido.")
            notificacao = self._repo.inserir(usuario_id, tipo_valido.value, mensagem, self._relogio())
            self._auditoria.registrar(AcaoAuditoria.NOTIFICACAO_GERADA, ResultadoAuditoria.SUCESSO,
                                      usuario_id=None, detalhe={"notificacao_id": notificacao.id,
                                                                "destinatario": usuario_id, "tipo": tipo_valido.value})

    # ------------------------------------------------------------------ entrega (worker)
    def despachar_pendentes(self, limite: int = 50) -> int:
        """Entrega as notificações pendentes pelo canal externo. Devolve quantas foram entregues agora."""
        entregues = 0
        for n in self._repo.listar_nao_enviadas(limite):
            try:
                chamar_integracao(lambda n=n: self._canal.entregar(n.id, n.usuario_id, n.tipo, n.mensagem),
                                  politica=self._politica, timeout_segundos=self._timeout, nome="notificador",
                                  dormir=self._dormir)
            except RetentativasEsgotadasError:
                _log.warning("canal de notificação indisponível; %d notificação(ões) seguem pendentes",
                             len(self._repo.listar_nao_enviadas(limite)))
                break  # canal fora: tenta de novo no próximo ciclo, na mesma ordem
            with transacao_ou_existente(self._conn):
                if self._repo.marcar_enviada(n.id, self._relogio()):
                    entregues += 1
        return entregues

    # ------------------------------------------------------------------ consulta (investidor)
    def listar(self, usuario: Usuario, apenas_nao_enviadas: bool = False, limite: int = 20) -> list[Notificacao]:
        exigir_permissao(usuario, Permissao.RECEBER_NOTIFICACOES)
        return self._repo.listar_do_usuario(usuario.id, apenas_nao_enviadas=apenas_nao_enviadas, limite=limite)
