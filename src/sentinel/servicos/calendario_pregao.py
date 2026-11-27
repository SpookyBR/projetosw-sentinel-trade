"""Horário de negociação (RN04): dias úteis, das 10h às 17h, horário de Brasília."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable

from sentinel.dominio.excecoes import ValidacaoError

FUSO_BRASILIA = timezone(timedelta(hours=-3))  # o Brasil não usa horário de verão desde 2019


class CalendarioPregao:
    def __init__(
        self,
        abertura: time = time(10, 0),
        fechamento: time = time(17, 0),
        feriados: Iterable[date] = (),
    ) -> None:
        if abertura >= fechamento:
            raise ValidacaoError("A abertura deve ser anterior ao fechamento.")
        lista = list(feriados)
        if any(isinstance(d, datetime) or not isinstance(d, date) for d in lista):
            raise ValidacaoError("Feriados devem ser datas.")
        self.__abertura = abertura
        self.__fechamento = fechamento
        self.__feriados = frozenset(lista)

    def esta_aberto(self, agora: datetime) -> bool:
        """Abre às 10:00 (inclusive) e fecha às 17:00 (exclusive). `agora` precisa ter fuso."""
        if not isinstance(agora, datetime) or agora.utcoffset() is None:
            raise ValidacaoError("O horário deve informar o fuso.")
        local = agora.astimezone(FUSO_BRASILIA)
        if local.weekday() >= 5 or local.date() in self.__feriados:
            return False
        return self.__abertura <= local.time() < self.__fechamento
