"""Recuperação da fila ao reiniciar (RNF13, RN18): nenhuma ordem validada fica para trás.

Rodar UMA vez na inicialização, antes de iniciar o(s) worker(s):
1. itens que ficaram PROCESSANDO (o processo caiu no meio) voltam a PENDENTE. Reprocessar é seguro: a
   bolsa é idempotente pelo id da ordem e só a diferença executada é liquidada (RN17);
2. ordens VALIDADA sem item de envio na fila são enfileiradas de novo (defesa extra: na criação, validar e
   enfileirar já acontecem na mesma transação);
3. ordem VALIDADA sem reserva registrada (gravada por versão anterior): a reserva é reconstituída quando
   o valor é dedutível da própria ordem (compra a limite: quantidade × preço; venda: quantidade). Compra a
   mercado não tem o preço de referência gravado e fica listada para análise manual;
4. o resultado é auditado (FILA_RECUPERADA) e devolvido.

Tudo acontece numa única transação: ou a recuperação inteira vale, ou nada muda.
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.ordem import LadoOrdem, TipoOrdem
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.infra.banco import transacao
from sentinel.repositorios.fila_repositorio import FilaRepositorio, TipoItemFila
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio, RegistroOrdem
from sentinel.repositorios.reserva_repositorio import ReservaRepositorio, TipoReserva
from sentinel.servicos._comum import agora_utc
from sentinel.servicos.auditoria_service import AuditoriaService, novo_id_correlacao

_log = logging.getLogger("sentinel.recuperacao")
_LOTE = 500


@dataclass(frozen=True)
class RelatorioRecuperacao:
    itens_devolvidos: int                  # PROCESSANDO -> PENDENTE
    ordens_reenfileiradas: tuple[int, ...]  # VALIDADA que estavam fora da fila
    reservas_reconstituidas: tuple[int, ...]
    ordens_sem_reserva: tuple[int, ...]     # precisam de análise manual
    pendentes: int                          # itens PENDENTE depois da recuperação


def recuperar_fila(conn: sqlite3.Connection, auditoria: AuditoriaService | None = None,
                   relogio: Callable[[], datetime] = agora_utc) -> RelatorioRecuperacao:
    auditoria = auditoria or AuditoriaService(conn, relogio)
    fila, ordens, reservas = FilaRepositorio(conn), OrdemRepositorio(conn), ReservaRepositorio(conn)
    correlacao = novo_id_correlacao()
    reenfileiradas: list[int] = []
    reconstituidas: list[int] = []
    sem_reserva: list[int] = []
    with transacao(conn):
        devolvidos = fila.recuperar_processando()
        agora = relogio()
        for registro in ordens.listar_por_status(StatusOrdem.VALIDADA, limite=_LOTE):
            if reservas.obter(registro.id) is None:
                valor = _reserva_dedutivel(registro)
                if valor is None:
                    sem_reserva.append(registro.id)
                    continue
                tipo = TipoReserva.SALDO if registro.lado is LadoOrdem.COMPRA else TipoReserva.QUANTIDADE
                reservas.registrar(registro.id, tipo, valor, correlacao)
                reconstituidas.append(registro.id)
            if fila.obter_por_ordem(registro.id, TipoItemFila.ENVIO) is None:
                fila.enfileirar(registro.id, TipoItemFila.ENVIO, agora)
                reenfileiradas.append(registro.id)
        pendentes = fila.contar_por_estado()["PENDENTE"]
        resultado = ResultadoAuditoria.FALHA if sem_reserva else ResultadoAuditoria.SUCESSO
        auditoria.registrar(AcaoAuditoria.FILA_RECUPERADA, resultado, correlacao, detalhe={
            "itens_devolvidos": devolvidos, "reenfileiradas": reenfileiradas,
            "reservas_reconstituidas": reconstituidas, "sem_reserva": sem_reserva, "pendentes": pendentes})
    if sem_reserva:
        _log.warning("ordens validadas sem reserva registrada (análise manual) ordens=%s correlacao=%s",
                     sem_reserva, correlacao)
    _log.info("recuperacao da fila devolvidos=%d reenfileiradas=%d pendentes=%d correlacao=%s",
              devolvidos, len(reenfileiradas), pendentes, correlacao)
    return RelatorioRecuperacao(devolvidos, tuple(reenfileiradas), tuple(reconstituidas), tuple(sem_reserva), pendentes)


def _reserva_dedutivel(registro: RegistroOrdem) -> int | None:
    if registro.lado is LadoOrdem.VENDA:
        return registro.quantidade
    if registro.tipo is TipoOrdem.LIMITE:
        return registro.quantidade * registro.preco_centavos  # type: ignore[operator]
    return None
