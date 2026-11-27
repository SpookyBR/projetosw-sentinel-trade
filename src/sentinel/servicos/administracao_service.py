"""Funções administrativas e de risco (RF14, RF18, UC13, UC14, UC16; RN03, RN15, RN19).

- Administrador: ativos (cadastrar, habilitar e desabilitar) e limites de risco;
- Analista de Risco: limites de risco e acompanhamento das ordens rejeitadas, com o motivo;
- os dois listam investidores (só id, nome e e-mail: nada de hash ou dado de login).
Toda alteração é auditada com o valor anterior e o novo; toda negação é auditada.

O motivo de uma rejeição fica na trilha de auditoria (o serviço de ordens grava o código na rejeição). Para o
analista, este serviço lê ali só o necessário (número da ordem e motivo); ele não ganha acesso à trilha, que
continua exclusiva do Auditor (RN15).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from sentinel.dominio.ativo import Ativo, TipoAtivo
from sentinel.dominio.auditoria import AcaoAuditoria, ResultadoAuditoria
from sentinel.dominio.excecoes import AutorizacaoError, ValidacaoError
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.rejeicao import MotivoRejeicao, OrdemRejeitadaError
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Perfil, Permissao, Usuario
from sentinel.dominio.validacao import converter_enum, inteiro_positivo, normalizar_ticker
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio
from sentinel.repositorios.auditoria_repositorio import AuditoriaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.fila_repositorio import FilaRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.ordem_repositorio import OrdemRepositorio, RegistroOrdem
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio
from sentinel.seguranca.controle_acesso import exigir_permissao
from sentinel.servicos._comum import agora_utc, transacao_ou_existente
from sentinel.servicos.auditoria_service import AuditoriaService
from sentinel.servicos.modo_seguro_service import ModoSeguroService
from sentinel.servicos.risco_service import RiscoService

_ORDEM_ID = re.compile(r"\bordem_id=(\d+)\b")
_MOTIVOS_CORRETORA = {
    "CORRETORA": "Recusada pela corretora.",
    "CORRETORA_INDISPONIVEL": "Corretora indisponível (modo seguro com política de recusa).",
}


@dataclass(frozen=True)
class ResumoUsuario:
    id: int
    nome: str
    email: str
    perfil: Perfil


@dataclass(frozen=True)
class OrdemRejeitada:
    ordem: RegistroOrdem
    motivo: str          # código (ex.: SALDO_INSUFICIENTE)
    descricao: str       # texto para exibir


@dataclass(frozen=True)
class PainelOperacao:
    modo: str
    politica: str
    fila: dict[str, int]


class AdministracaoService:
    def __init__(self, conn: sqlite3.Connection, auditoria: AuditoriaService, modo_seguro: ModoSeguroService,
                 relogio: Callable[[], datetime] = agora_utc,
                 ao_cadastrar_ativo: Callable[[str, int], None] | None = None) -> None:
        self._conn = conn
        self._auditoria = auditoria
        self._modo = modo_seguro
        self._relogio = relogio
        self._ao_cadastrar_ativo = ao_cadastrar_ativo
        self._risco = RiscoService()
        self._ativos = AtivoRepositorio(conn)
        self._cotacoes = CotacaoRepositorio(conn)
        self._limites = LimiteRiscoRepositorio(conn)
        self._usuarios = UsuarioRepositorio(conn)
        self._ordens = OrdemRepositorio(conn)
        self._trilha = AuditoriaRepositorio(conn)
        self._fila = FilaRepositorio(conn)

    # ================================================================== investidores
    def listar_investidores(self, usuario: Usuario) -> list[ResumoUsuario]:
        self._exigir_alguma(usuario, (Permissao.GERIR_INVESTIDORES, Permissao.GERIR_LIMITES_RISCO), "listar_investidores")
        return [ResumoUsuario(u.id, u.nome, u.email, u.perfil) for u in self._usuarios.listar(Perfil.INVESTIDOR)]

    # ================================================================== ativos (UC13)
    def listar_ativos(self, usuario: Usuario) -> list[Ativo]:
        self._exigir(usuario, Permissao.GERIR_ATIVOS, "listar_ativos")
        return self._ativos.listar()

    def cadastrar_ativo(self, usuario: Usuario, ticker: str, tipo: TipoAtivo | str, preco_referencia_centavos: int) -> Ativo:
        """Novo ativo habilitado, com a cotação inicial (o provedor simulado passa a cobri-lo)."""
        self._exigir(usuario, Permissao.GERIR_ATIVOS, "cadastrar_ativo")
        ativo = Ativo(ticker, converter_enum(TipoAtivo, tipo, "Tipo de ativo"), True)
        preco = inteiro_positivo(preco_referencia_centavos, "Preço de referência")
        with transacao_ou_existente(self._conn):
            self._ativos.inserir(ativo)
            self._cotacoes.inserir(ativo.ticker, preco, self._relogio())
            self._auditoria.registrar(AcaoAuditoria.ATIVO_ALTERADO, ResultadoAuditoria.SUCESSO, usuario_id=usuario.id,
                                      detalhe={"operacao": "cadastro", "ticker": ativo.ticker, "tipo": ativo.tipo.value,
                                               "preco_referencia": preco})
        if self._ao_cadastrar_ativo is not None:
            self._ao_cadastrar_ativo(ativo.ticker, preco)
        return ativo

    def alterar_habilitacao(self, usuario: Usuario, ticker: str, habilitado: bool) -> Ativo:
        self._exigir(usuario, Permissao.GERIR_ATIVOS, "alterar_ativo")
        with transacao_ou_existente(self._conn):
            ativo = self._ativos.obter(normalizar_ticker(ticker))
            if ativo is None:
                raise ValidacaoError("Ativo inexistente.")
            anterior = ativo.habilitado
            ativo.habilitar() if habilitado else ativo.desabilitar()
            self._ativos.salvar(ativo)
            self._auditoria.registrar(AcaoAuditoria.ATIVO_ALTERADO, ResultadoAuditoria.SUCESSO, usuario_id=usuario.id,
                                      detalhe={"operacao": "habilitacao", "ticker": ativo.ticker,
                                               "antes": anterior, "depois": ativo.habilitado})
        return ativo

    # ================================================================== limites de risco (UC14)
    def consultar_limite(self, usuario: Usuario, investidor_id: int) -> LimiteRisco | None:
        self._exigir(usuario, Permissao.GERIR_LIMITES_RISCO, "consultar_limite")
        self._investidor(investidor_id)
        return self._limites.obter(investidor_id)

    def definir_limite(self, usuario: Usuario, investidor_id: int, max_por_operacao_centavos: int,
                       max_diario_centavos: int) -> LimiteRisco:
        self._exigir(usuario, Permissao.GERIR_LIMITES_RISCO, "definir_limite")
        novo = self._risco.definir_limite(usuario, investidor_id, max_por_operacao_centavos, max_diario_centavos)
        with transacao_ou_existente(self._conn):
            self._investidor(investidor_id)
            anterior = self._limites.obter(investidor_id)
            self._limites.salvar(novo)
            self._auditoria.registrar(AcaoAuditoria.LIMITE_ALTERADO, ResultadoAuditoria.SUCESSO, usuario_id=usuario.id,
                                      detalhe={"investidor": investidor_id,
                                               "antes": [anterior.max_por_operacao_centavos, anterior.max_diario_centavos]
                                               if anterior else None,
                                               "depois": [novo.max_por_operacao_centavos, novo.max_diario_centavos]})
        return novo

    # ================================================================== acompanhamento de risco (UC16)
    def ordens_rejeitadas(self, usuario: Usuario, limite: int = 50) -> list[OrdemRejeitada]:
        """Ordens rejeitadas de todos os investidores, mais recentes primeiro, com o motivo."""
        self._exigir(usuario, Permissao.ACOMPANHAR_ORDENS_RISCO, "ordens_rejeitadas")
        motivos = self._motivos_de_rejeicao()
        rejeitadas = sorted(self._ordens.listar_por_status(StatusOrdem.REJEITADA, limite=500), key=lambda o: -o.id)
        resultado = []
        for o in rejeitadas[:max(1, min(int(limite), 500))]:
            codigo = motivos.get(o.id, "DESCONHECIDO")
            resultado.append(OrdemRejeitada(o, codigo, _descrever_motivo(codigo)))
        return resultado

    def painel(self, usuario: Usuario) -> PainelOperacao:
        """Modo de operação, política e situação da fila (acompanhamento de ordens bloqueadas)."""
        self._exigir_alguma(usuario, (Permissao.ACOMPANHAR_ORDENS_RISCO, Permissao.GERIR_PARAMETROS), "painel")
        return PainelOperacao(self._modo.modo_atual().value, self._modo.politica.value, self._fila.contar_por_estado())

    def _motivos_de_rejeicao(self) -> dict[int, str]:
        motivos: dict[int, str] = {}
        for registro in self._trilha.listar(acao=AcaoAuditoria.ORDEM_REJEITADA.value, limite=500):
            dados = _json(registro.detalhe)
            if "ordem_id" in dados:  # rejeição pela corretora ou por indisponibilidade
                motivos.setdefault(int(dados["ordem_id"]), str(dados.get("motivo", "CORRETORA")))
                continue
            codigo = str(dados.get("resultado_ordem", "DESCONHECIDO"))  # rejeição na validação (mesma correlação)
            for criada in self._trilha.listar(correlacao_id=registro.correlacao_id,
                                              acao=AcaoAuditoria.ORDEM_CRIADA.value, limite=5):
                achado = _ORDEM_ID.search(str(_json(criada.detalhe).get("info", "")))
                if achado:
                    motivos.setdefault(int(achado.group(1)), codigo)
        return motivos

    # ================================================================== apoio
    def _investidor(self, investidor_id: int) -> Usuario:
        alvo = self._usuarios.obter_por_id(inteiro_positivo(investidor_id, "Investidor"))
        if alvo is None or alvo.perfil is not Perfil.INVESTIDOR:
            raise ValidacaoError("Investidor inexistente.")
        return alvo

    def _exigir(self, usuario: Usuario, permissao: Permissao, operacao: str) -> None:
        self._exigir_alguma(usuario, (permissao,), operacao)

    def _exigir_alguma(self, usuario: Usuario, permissoes: tuple[Permissao, ...], operacao: str) -> None:
        if isinstance(usuario, Usuario) and any(usuario.tem_permissao(p) for p in permissoes):
            return
        self._auditoria.registrar(AcaoAuditoria.ACESSO_NEGADO, ResultadoAuditoria.NEGADO,
                                  usuario_id=usuario.id if isinstance(usuario, Usuario) else None,
                                  detalhe={"operacao": operacao})
        exigir_permissao(usuario, permissoes[0])  # levanta AutorizacaoError com a mensagem padrão
        raise AutorizacaoError("operação %s negada" % operacao)


def _json(texto: str | None) -> dict:
    try:
        dados = json.loads(texto) if texto else {}
    except ValueError:
        return {}
    return dados if isinstance(dados, dict) else {}


def _descrever_motivo(codigo: str) -> str:
    if codigo in _MOTIVOS_CORRETORA:
        return _MOTIVOS_CORRETORA[codigo]
    try:
        return OrdemRejeitadaError(MotivoRejeicao(codigo)).mensagem_usuario
    except ValueError:
        return "Motivo não registrado."
