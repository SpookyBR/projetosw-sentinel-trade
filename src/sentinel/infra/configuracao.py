"""Parâmetros operacionais com padrões não sensíveis, sobrescrevíveis por variáveis de ambiente.

Nenhum segredo passa por aqui: só números e opções de simulação. Os nomes das variáveis estão
documentados no `.env.example` (sem valores). Valor inválido em variável de ambiente é recusado com
mensagem que diz qual variável corrigir.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, fields
from typing import Mapping

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.infra.retentativa import PoliticaRetentativa
from sentinel.infra.timeout import TIMEOUT_PADRAO_SEGUNDOS, validar_timeout


@dataclass(frozen=True)
class Configuracao:
    timeout_integracao_segundos: float = TIMEOUT_PADRAO_SEGUNDOS  # RNF09
    max_tentativas: int = 3                                         # RNF10
    espera_inicial_segundos: float = 0.2
    fator_espera: float = 2.0
    espera_maxima_segundos: float = 5.0
    politica_modo_seguro: str = "ENFILEIRAR"                        # RN14: ENFILEIRAR ou RECUSAR
    intervalo_verificacao_saude_segundos: float = 5.0               # modo seguro: health check da bolsa
    caminho_banco: str = "sentinel.db"                              # arquivo SQLite (dados simulados)
    arquivo_log: str = "sentinel.log"                               # log técnico (sem segredos)
    # ---- simulação das integrações (RT01) ----
    bolsa_latencia_segundos: float = 0.0
    bolsa_taxa_falha: float = 0.0
    bolsa_politica_execucao: str = "TOTAL"                          # TOTAL, PARCIAL, SEM_EXECUCAO ou REJEITAR
    cotacoes_latencia_segundos: float = 0.0
    cotacoes_taxa_falha: float = 0.0
    notificador_taxa_falha: float = 0.0
    semente_simulacao: int = -1                                     # -1 = aleatória; outro valor = reprodutível
    # Só para demonstração fora do horário de pregão (RN04). Padrão: desligado, vale o calendário real.
    demo_mercado_sempre_aberto: bool = False

    def __post_init__(self) -> None:
        validar_timeout(self.timeout_integracao_segundos)
        self.politica_retentativa()  # valida os campos da retentativa
        if self.politica_modo_seguro not in ("ENFILEIRAR", "RECUSAR"):
            raise ValidacaoError("A política do modo seguro deve ser ENFILEIRAR ou RECUSAR.")
        if isinstance(self.intervalo_verificacao_saude_segundos, bool) \
                or not isinstance(self.intervalo_verificacao_saude_segundos, (int, float)) \
                or not 0 < self.intervalo_verificacao_saude_segundos <= 3600:
            raise ValidacaoError("O intervalo da verificação de saúde deve estar entre 0 e 3600 segundos.")
        for nome in ("bolsa_latencia_segundos", "cotacoes_latencia_segundos"):
            valor = getattr(self, nome)
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 0 <= valor <= 60:
                raise ValidacaoError("A latência simulada deve estar entre 0 e 60 segundos.")
        for nome in ("bolsa_taxa_falha", "cotacoes_taxa_falha", "notificador_taxa_falha"):
            valor = getattr(self, nome)
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 0 <= valor <= 1:
                raise ValidacaoError("A taxa de falha simulada deve estar entre 0 e 1.")
        if self.bolsa_politica_execucao not in ("TOTAL", "PARCIAL", "SEM_EXECUCAO", "REJEITAR"):
            raise ValidacaoError("Política de execução da bolsa simulada inválida.")
        if isinstance(self.semente_simulacao, bool) or not isinstance(self.semente_simulacao, int) \
                or self.semente_simulacao < -1:
            raise ValidacaoError("Semente da simulação inválida.")
        for nome, valor in (("caminho do banco", self.caminho_banco), ("arquivo de log", self.arquivo_log)):
            if not isinstance(valor, str) or not valor.strip() or len(valor) > 260 or "\x00" in valor:
                raise ValidacaoError("O %s é inválido." % nome)

    def politica_retentativa(self) -> PoliticaRetentativa:
        return PoliticaRetentativa(self.max_tentativas, self.espera_inicial_segundos, self.fator_espera,
                                   self.espera_maxima_segundos)

    @classmethod
    def do_ambiente(cls, ambiente: Mapping[str, str] | None = None) -> "Configuracao":
        """Lê `SENTINEL_<CAMPO_EM_MAIÚSCULAS>` do ambiente; o que não estiver definido fica no padrão."""
        env = os.environ if ambiente is None else ambiente
        valores: dict[str, object] = {}
        for campo in fields(cls):
            nome = "SENTINEL_" + campo.name.upper()
            bruto = env.get(nome)
            if bruto is None or not bruto.strip():
                continue
            valores[campo.name] = _converter(nome, bruto.strip(), campo.default)
        try:
            return cls(**valores)  # type: ignore[arg-type]
        except ValidacaoError as erro:
            raise ValidacaoError("Configuração inválida: %s" % erro.mensagem_usuario) from None


def _converter(nome: str, bruto: str, padrao: object) -> object:
    try:
        if isinstance(padrao, bool):
            if bruto.lower() not in ("1", "0", "true", "false", "sim", "nao", "não"):
                raise ValueError
            return bruto.lower() in ("1", "true", "sim")
        if isinstance(padrao, int):
            return int(bruto)
        if isinstance(padrao, float):
            return float(bruto)
    except ValueError:
        raise ValidacaoError("Valor inválido na variável de ambiente %s." % nome) from None
    return bruto
