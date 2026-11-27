"""Acesso às ordens (tabela `ordens`).

A ordem do domínio (`Ordem`) não conhece banco. Aqui ela é gravada e lida como `RegistroOrdem`
(dados da linha, imutável). Se o serviço precisar do objeto de domínio, use `RegistroOrdem.para_dominio()`.

A mudança de status é protegida em duas camadas: este repositório confere o mapa de transições do
domínio e o UPDATE só vale se o status ainda for o que foi lido (compare-and-swap).
"""
from __future__ import annotations

import sqlite3
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from sentinel.dominio.excecoes import OrdemDuplicadaError, TransicaoInvalidaError, ValidacaoError
from sentinel.dominio.ordem import LadoOrdem, Ordem, OrdemCompra, OrdemVenda, TipoOrdem
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.validacao import converter_enum, inteiro_nao_negativo, inteiro_positivo
from sentinel.repositorios._comum import de_iso, limitar, para_iso, violou

@dataclass(frozen=True)
class RegistroOrdem:
    id: int
    investidor_id: int
    ticker: str
    lado: LadoOrdem
    tipo: TipoOrdem
    quantidade: int
    quantidade_executada: int
    preco_centavos: int | None
    status: StatusOrdem
    chave_idempotencia: str
    criada_em: datetime
    atualizada_em: datetime

    @property
    def quantidade_restante(self) -> int:
        return self.quantidade - self.quantidade_executada

    def para_dominio(self) -> Ordem:
        """Reconstitui o objeto de domínio no status gravado, percorrendo o caminho válido de transições.

        O histórico do objeto é reconstituído (o histórico real fica na auditoria).
        """
        classe = OrdemCompra if self.lado is LadoOrdem.COMPRA else OrdemVenda
        ordem = classe(self.investidor_id, self.ticker, self.quantidade, self.tipo,
                       self.chave_idempotencia, self.preco_centavos)
        for etapa in _caminho_ate(self.status):
            ordem.transicionar(etapa)
        return ordem


def _caminho_ate(destino: StatusOrdem) -> list[StatusOrdem]:
    """Menor sequência de status, a partir de CRIADA, que leva ao `destino` pelo mapa de transições."""
    fila: deque[tuple[StatusOrdem, list[StatusOrdem]]] = deque([(StatusOrdem.CRIADA, [])])
    vistos = {StatusOrdem.CRIADA}
    while fila:
        atual, caminho = fila.popleft()
        if atual is destino:
            return caminho
        for proximo in sorted(atual.transicoes_permitidas, key=lambda s: s.value):
            if proximo not in vistos:
                vistos.add(proximo)
                fila.append((proximo, caminho + [proximo]))
    raise ValidacaoError("Status de ordem inalcançável.")


def _para_registro(linha: sqlite3.Row) -> RegistroOrdem:
    return RegistroOrdem(
        id=linha["id"], investidor_id=linha["investidor_id"], ticker=linha["ticker"],
        lado=converter_enum(LadoOrdem, linha["lado"], "Lado"), tipo=converter_enum(TipoOrdem, linha["tipo"], "Tipo"),
        quantidade=linha["quantidade"], quantidade_executada=linha["quantidade_executada"],
        preco_centavos=linha["preco_centavos"], status=converter_enum(StatusOrdem, linha["status"], "Status"),
        chave_idempotencia=linha["chave_idempotencia"],
        criada_em=de_iso(linha["criada_em"]), atualizada_em=de_iso(linha["atualizada_em"]),  # type: ignore[arg-type]
    )


class OrdemRepositorio:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def inserir(self, ordem: Ordem, agora: datetime) -> RegistroOrdem:
        """Grava a ordem. A restrição UNIQUE (investidor, chave) é a garantia final contra duplicidade (RN08).

        Levanta OrdemDuplicadaError se a chave já foi usada; o serviço deve então devolver a ordem original
        (`obter_por_chave`).
        """
        momento = para_iso(agora)
        try:
            cur = self._conn.execute(
                "INSERT INTO ordens (investidor_id, ticker, lado, tipo, quantidade, quantidade_executada, "
                "preco_centavos, status, chave_idempotencia, criada_em, atualizada_em) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                (ordem.investidor_id, ordem.ticker, ordem.lado.value, ordem.tipo.value, ordem.quantidade,
                 ordem.preco_centavos, ordem.status.value, ordem.chave_idempotencia, momento, momento))
        except sqlite3.IntegrityError as erro:
            if violou(erro, "UNIQUE"):
                raise OrdemDuplicadaError("investidor=%d" % ordem.investidor_id) from None
            if violou(erro, "FOREIGN KEY"):
                raise ValidacaoError("Investidor ou ativo inexistente.") from None
            raise
        return self.obter(cur.lastrowid)  # type: ignore[return-value]

    def obter(self, ordem_id: int) -> RegistroOrdem | None:
        linha = self._conn.execute(
            "SELECT id, investidor_id, ticker, lado, tipo, quantidade, quantidade_executada, preco_centavos, status, chave_idempotencia, criada_em, atualizada_em FROM ordens WHERE id = ?", (inteiro_positivo(ordem_id, "Ordem"),)).fetchone()
        return _para_registro(linha) if linha else None

    def obter_por_chave(self, investidor_id: int, chave_idempotencia: str) -> RegistroOrdem | None:
        inteiro_positivo(investidor_id, "Investidor")
        if not isinstance(chave_idempotencia, str):
            return None
        linha = self._conn.execute(
            "SELECT id, investidor_id, ticker, lado, tipo, quantidade, quantidade_executada, preco_centavos, status, chave_idempotencia, criada_em, atualizada_em FROM ordens WHERE investidor_id = ? AND chave_idempotencia = ?",
            (investidor_id, chave_idempotencia.strip())).fetchone()
        return _para_registro(linha) if linha else None

    def listar_do_investidor(self, investidor_id: int, status: StatusOrdem | str | None = None,
                             limite: int = 100) -> list[RegistroOrdem]:
        """Histórico do investidor (RF09), mais recentes primeiro. Só devolve ordens do `investidor_id` (RNF08)."""
        inteiro_positivo(investidor_id, "Investidor")
        filtro = converter_enum(StatusOrdem, status, "Status").value if status is not None else None
        linhas = self._conn.execute(
            "SELECT id, investidor_id, ticker, lado, tipo, quantidade, quantidade_executada, preco_centavos, "
            "status, chave_idempotencia, criada_em, atualizada_em FROM ordens "
            "WHERE investidor_id = ? AND (? IS NULL OR status = ?) ORDER BY id DESC LIMIT ?",
            (investidor_id, filtro, filtro, limitar(limite, 100, 500)))
        return [_para_registro(l) for l in linhas]

    def listar_por_status(self, status: StatusOrdem | str, limite: int = 100) -> list[RegistroOrdem]:
        """Ordens em um status (ex.: ENVIADA, para reprocessar depois de uma falha)."""
        valor = converter_enum(StatusOrdem, status, "Status").value
        return [_para_registro(l) for l in self._conn.execute(
            "SELECT id, investidor_id, ticker, lado, tipo, quantidade, quantidade_executada, preco_centavos, status, chave_idempotencia, criada_em, atualizada_em FROM ordens WHERE status = ? ORDER BY id LIMIT ?", (valor, limitar(limite, 100, 500)))]

    def atualizar_status(self, ordem_id: int, novo_status: StatusOrdem | str, agora: datetime,
                         quantidade_executada: int | None = None) -> RegistroOrdem:
        """Muda o status seguindo o mapa de transições (Anexo A). Outra transição levanta TransicaoInvalidaError.

        `quantidade_executada`, quando informada, é o total acumulado e não pode diminuir nem passar da quantidade.
        """
        destino = converter_enum(StatusOrdem, novo_status, "Status")
        atual = self.obter(ordem_id)
        if atual is None:
            raise ValidacaoError("Ordem inexistente.")
        if not atual.status.pode_ir_para(destino):
            raise TransicaoInvalidaError(atual.status.value, destino.value)
        executada = atual.quantidade_executada
        if quantidade_executada is not None:
            executada = inteiro_nao_negativo(quantidade_executada, "Quantidade executada")
            if executada < atual.quantidade_executada or executada > atual.quantidade:
                raise ValidacaoError("Quantidade executada inválida.")
        cur = self._conn.execute(
            "UPDATE ordens SET status = ?, quantidade_executada = ?, atualizada_em = ? WHERE id = ? AND status = ?",
            (destino.value, executada, para_iso(agora), atual.id, atual.status.value))
        if cur.rowcount == 0:  # outro processo mudou o status entre a leitura e a gravação
            raise TransicaoInvalidaError(atual.status.value, destino.value)
        return self.obter(atual.id)  # type: ignore[return-value]

    def valor_comprometido_no_dia(self, investidor_id: int, inicio: datetime, fim: datetime) -> int:
        """Total em centavos já comprometido no intervalo [inicio, fim), para o limite diário (RN03).

        Conta as ordens a limite que ainda valem (nem rejeitadas nem canceladas) por quantidade x preço, e,
        nas ordens a mercado, o que já foi executado. O serviço de risco soma o valor da nova ordem a este total.
        """
        inteiro_positivo(investidor_id, "Investidor")
        linha = self._conn.execute(
            "SELECT COALESCE(SUM(CASE "
            "  WHEN o.tipo = 'LIMITE' AND o.status NOT IN ('REJEITADA', 'CANCELADA') THEN o.quantidade * o.preco_centavos "
            "  WHEN o.tipo = 'MERCADO' AND o.status <> 'REJEITADA' THEN "
            "    COALESCE((SELECT SUM(e.quantidade * e.preco_centavos) FROM execucoes e WHERE e.ordem_id = o.id), 0) "
            "  ELSE 0 END), 0) AS total "
            "FROM ordens o WHERE o.investidor_id = ? AND o.criada_em >= ? AND o.criada_em < ?",
            (investidor_id, para_iso(inicio), para_iso(fim))).fetchone()
        return int(linha["total"])

