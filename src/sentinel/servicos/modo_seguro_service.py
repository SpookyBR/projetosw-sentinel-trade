"""Modo de indisponibilidade segura (UC22, RF17, RN14, RN18, RNF17).

Quando a corretora fica indisponível (retentativas esgotadas), o sistema entra em modo SEGURO:
- novas ordens: conforme a política configurada (RN14),
    ENFILEIRAR -> a ordem é validada, reservada e fica na fila; o investidor é avisado;
    RECUSAR    -> a ordem não é criada (nada é reservado) e o investidor recebe a mensagem de indisponibilidade;
- o worker não transmite nada enquanto o modo durar; só faz a verificação de saúde da bolsa, de tempos em
  tempos. Quando ela responde, o modo volta a NORMAL e a fila é reprocessada, cancelamentos primeiro;
- consultas (carteira, cotações, histórico) continuam funcionando: degradação controlada (RNF17);
- nenhuma ordem é apagada e a carteira não muda por causa da falha (RN18).

O modo fica gravado no banco (`estado_sistema`), então vale para todas as instâncias e sobrevive a reinício.
Ativar e desativar é auditado. O administrador também pode ativar ou desativar manualmente (parâmetro
operacional, RF14).
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.excecoes import AutorizacaoError, IntegracaoIndisponivelError, SentinelError
from sentinel.dominio.usuario import Permissao, Usuario
from sentinel.dominio.validacao import converter_enum
from sentinel.repositorios.estado_sistema_repositorio import EstadoSistemaRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.servicos._comum import agora_utc, transacao_ou_existente
from sentinel.servicos.auditoria_service import AuditoriaService, novo_id_correlacao
from sentinel.servicos.ordem_service import OrdemService, ResultadoCriacao
from sentinel.servicos.portas import Notificador

_log = logging.getLogger("sentinel.modo_seguro")
INTERVALO_VERIFICACAO_SAUDE = timedelta(seconds=5)
AVISO_ENFILEIRADA = ("A corretora está indisponível no momento. Sua ordem foi registrada, o valor ficou reservado e ela "
                     "será transmitida automaticamente quando a corretora voltar.")


class ModoOperacao(str, Enum):
    NORMAL = "NORMAL"
    SEGURO = "SEGURO"


class PoliticaModoSeguro(str, Enum):
    ENFILEIRAR = "ENFILEIRAR"
    RECUSAR = "RECUSAR"


class SistemaIndisponivelError(SentinelError):
    """Modo seguro com política RECUSAR: novas ordens não são aceitas agora (RN14)."""

    codigo = "MODO_SEGURO"
    mensagem_usuario = ("A corretora está indisponível no momento e novas ordens estão temporariamente suspensas. "
                        "Nenhum valor foi reservado. Tente novamente mais tarde.")


class ModoSeguroService:
    def __init__(self, conn: sqlite3.Connection, auditoria: AuditoriaService,
                 politica: PoliticaModoSeguro | str = PoliticaModoSeguro.ENFILEIRAR,
                 relogio: Callable[[], datetime] = agora_utc,
                 intervalo_verificacao: timedelta = INTERVALO_VERIFICACAO_SAUDE) -> None:
        self._conn = conn
        self._auditoria = auditoria
        self._politica = converter_enum(PoliticaModoSeguro, politica, "Política do modo seguro")
        self._relogio = relogio
        self._intervalo = intervalo_verificacao
        self._estado = EstadoSistemaRepositorio(conn)
        self._fila = FilaRepositorio(conn)
        self._ultima_verificacao: datetime | None = None

    @property
    def politica(self) -> PoliticaModoSeguro:
        return self._politica

    def modo_atual(self) -> ModoOperacao:
        return converter_enum(ModoOperacao, self._estado.obter().modo, "Modo de operação")

    def em_modo_seguro(self) -> bool:
        return self.modo_atual() is ModoOperacao.SEGURO

    # ------------------------------------------------------------------ mudança de modo
    def ativar(self, motivo: str, usuario_id: int | None = None) -> bool:
        """Entra em modo SEGURO. Devolve True se mudou agora. Auditado.

        A falha que motivou a ativação conta como a última verificação de saúde: a próxima só depois do intervalo.
        """
        self._ultima_verificacao = self._relogio()
        return self._mudar(ModoOperacao.SEGURO, motivo, usuario_id)

    def desativar(self, motivo: str, usuario_id: int | None = None) -> bool:
        """Volta ao modo NORMAL e antecipa os itens que aguardavam na fila. Auditado."""
        return self._mudar(ModoOperacao.NORMAL, motivo, usuario_id)

    def definir_pelo_administrador(self, usuario: Usuario, ativar: bool) -> bool:
        """Parâmetro operacional (RF14): só quem tem GERIR_PARAMETROS (Administrador)."""
        try:
            exigir_permissao(usuario, Permissao.GERIR_PARAMETROS)
        except AutorizacaoError:
            self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO,
                                      usuario_id=usuario.id if isinstance(usuario, Usuario) else None,
                                      detalhe={"operacao": "modo_seguro"})
            raise
        if ativar:
            return self.ativar("manual", usuario.id)
        return self.desativar("manual", usuario.id)

    def _mudar(self, destino: ModoOperacao, motivo: str, usuario_id: int | None) -> bool:
        with transacao_ou_existente(self._conn):
            agora = self._relogio()
            mudou = self._estado.definir(destino.value, agora)
            if mudou:
                antecipados = self._fila.antecipar_pendentes(agora) if destino is ModoOperacao.NORMAL else 0
                self._auditoria.registrar(AcaoAuditoria.MODO_SEGURO, ResultadoAuditoria.SUCESSO, novo_id_correlacao(),
                                          usuario_id=usuario_id, detalhe={"modo": destino.value, "motivo": motivo,
                                                                          "itens_antecipados": antecipados})
        if mudou:
            _log.warning("modo de operacao alterado para %s motivo=%s", destino.value, motivo)
        return mudou

    # ------------------------------------------------------------------ uso pelo worker
    def tentar_restabelecer(self, verificar_saude: Callable[[], None], forcar: bool = False) -> bool:
        """Em modo SEGURO, verifica a saúde da bolsa (no máximo a cada intervalo). Se respondeu, volta ao NORMAL.

        Devolve True se o sistema está em modo NORMAL ao final. `verificar_saude` deve levantar
        IntegracaoIndisponivelError quando a bolsa ainda está fora (e já vir protegida por timeout).
        """
        if not self.em_modo_seguro():
            return True
        agora = self._relogio()
        if not forcar and self._ultima_verificacao is not None and agora - self._ultima_verificacao < self._intervalo:
            return False
        self._ultima_verificacao = agora
        try:
            verificar_saude()
        except IntegracaoIndisponivelError:
            return False
        self.desativar("bolsa respondeu à verificação de saúde")
        return True

    # ------------------------------------------------------------------ uso na entrada de ordens
    def verificar_entrada_de_ordem(self, usuario: Usuario) -> str | None:
        """None em modo NORMAL. Em modo SEGURO: aviso (ENFILEIRAR) ou SistemaIndisponivelError (RECUSAR), auditado."""
        if not self.em_modo_seguro():
            return None
        if self._politica is PoliticaModoSeguro.RECUSAR:
            self._auditoria.registrar(AcaoAuditoria.MODO_SEGURO, ResultadoAuditoria.NEGADO,
                                      usuario_id=usuario.id if isinstance(usuario, Usuario) else None,
                                      detalhe={"operacao": "nova_ordem", "politica": self._politica.value})
            raise SistemaIndisponivelError("nova ordem recusada em modo seguro")
        return AVISO_ENFILEIRADA


@dataclass(frozen=True)
class ResultadoEnvio:
    """Resultado da criação da ordem mais o aviso do modo seguro, quando houver."""

    criacao: ResultadoCriacao
    aviso: str | None = None


class EnvioOrdemService:
    """Entrada de ordens pela interface: aplica o modo seguro antes de delegar ao OrdemService (sem alterá-lo)."""

    def __init__(self, ordens: OrdemService, modo_seguro: ModoSeguroService, notificador: Notificador) -> None:
        self._ordens = ordens
        self._modo = modo_seguro
        self._notificador = notificador

    def criar(self, usuario: Usuario, **dados) -> ResultadoEnvio:
        aviso = self._modo.verificar_entrada_de_ordem(usuario)
        resultado = self._ordens.criar(usuario, **dados)
        if aviso is not None and resultado.duplicada is False and resultado.motivo is None:
            try:
                self._notificador.enviar(usuario.id, "MODO_SEGURO", "Ordem %d: %s" % (resultado.ordem_id, aviso))
            except SentinelError:  # o aviso também aparece na tela; falhar a notificação não desfaz a ordem
                _log.warning("aviso de modo seguro não registrado ordem=%d", resultado.ordem_id)
        return ResultadoEnvio(resultado, aviso if resultado.motivo is None else None)
