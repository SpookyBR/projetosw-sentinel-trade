#!/usr/bin/env python3
"""Cria o banco SQLite do SentinelTrade e, se pedido, os usuários de demonstração.

Uso (na raiz do repositório):
    python database/criar_banco.py                       # só esquema e dados-base (database/seed.sql)
    python database/criar_banco.py --demo                # também cria investidor, administrador, analista de risco e auditor
    python database/criar_banco.py --caminho outro.db --demo

As senhas de demonstração são geradas aleatoriamente a cada execução e mostradas UMA vez, na tela.
Nada de senha ou segredo é gravado em arquivo do repositório. O banco guarda só o hash da senha.
Dados simulados: os e-mails usam o domínio reservado .example e não pertencem a pessoas reais.
"""
from __future__ import annotations

import argparse
import secrets
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

_RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_RAIZ / "src"))  # permite rodar o script sem instalar o pacote

from sentinel.dominio.excecoes import ValidacaoError  # noqa: E402
from sentinel.dominio.limite_risco import LimiteRisco  # noqa: E402
from sentinel.dominio.posicao import Posicao  # noqa: E402
from sentinel.infra.banco import carregar_seed, conectar, criar_schema, transacao  # noqa: E402
from sentinel.repositorios.ativo_repositorio import AtivoRepositorio  # noqa: E402
from sentinel.repositorios.conta_repositorio import ContaRepositorio  # noqa: E402
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio  # noqa: E402
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio  # noqa: E402
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio  # noqa: E402
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio  # noqa: E402
from sentinel.seguranca.senha import validar_politica_senha  # noqa: E402
from sentinel.servicos._comum import agora_utc  # noqa: E402
from sentinel.servicos.auth_service import AuthService  # noqa: E402

SALDO_INICIAL_CENTAVOS = 10_000_000           # R$ 100.000,00 simulados
LIMITE_POR_OPERACAO_CENTAVOS = 5_000_000      # R$ 50.000,00
LIMITE_DIARIO_CENTAVOS = 20_000_000           # R$ 200.000,00
COTACOES_INICIAIS = {"PETR4": 3550, "VALE3": 6120, "ITUB4": 3280, "BOVA11": 12850, "HGLG11": 16200}  # centavos

_USUARIOS_DEMO = (
    ("Investidora Demo", "investidor.demo@orion.example", "INVESTIDOR"),
    ("Administrador Demo", "admin.demo@orion.example", "ADMINISTRADOR"),
    ("Analista de Risco Demo", "analista.demo@orion.example", "ANALISTA_RISCO"),
    ("Auditor Demo", "auditor.demo@orion.example", "AUDITOR"),
)


@dataclass(frozen=True)
class CredencialDemo:
    perfil: str
    email: str
    senha: str = field(repr=False)        # repr=False: não vaza se alguém imprimir o objeto
    segredo_mfa: str = field(repr=False)
    uri_mfa: str = field(repr=False)


def gerar_senha() -> str:
    """Senha aleatória que cumpre a política (10+ caracteres, com letras e números)."""
    while True:
        candidata = secrets.token_urlsafe(12)
        try:
            validar_politica_senha(candidata)
            return candidata
        except ValidacaoError:
            continue


def popular_demonstracao(conn, relogio: Callable[[], datetime] = agora_utc) -> tuple[list[CredencialDemo], list[str]]:
    """Cria os usuários de demonstração que ainda não existem.

    Devolve (credenciais dos criados agora, e-mails que já existiam). Senhas de usuários que já existiam
    não são recuperáveis, de propósito.
    """
    auth = AuthService(conn, relogio=relogio)
    usuarios = UsuarioRepositorio(conn)
    criados: list[CredencialDemo] = []
    existentes: list[str] = []
    for nome, email, perfil in _USUARIOS_DEMO:
        if usuarios.obter_por_email(email) is not None:
            existentes.append(email)
            continue
        senha = gerar_senha()
        cadastro = auth.criar_usuario_inicial(nome, email, senha, perfil)
        criados.append(CredencialDemo(perfil, email, senha, cadastro.segredo_mfa, cadastro.uri_provisionamento))
        if perfil == "INVESTIDOR":
            _preparar_carteira(conn, cadastro.usuario.id, relogio())
    return criados, existentes


def _preparar_carteira(conn, investidor_id: int, agora: datetime) -> None:
    """Saldo, limite de risco, uma posição e cotações iniciais para o investidor de demonstração."""
    contas, cotacoes = ContaRepositorio(conn), CotacaoRepositorio(conn)
    ativos = {a.ticker for a in AtivoRepositorio(conn).listar(apenas_habilitados=True)}
    with transacao(conn):
        conta = contas.obter(investidor_id)
        conta.creditar(SALDO_INICIAL_CENTAVOS)
        contas.salvar(conta)
        LimiteRiscoRepositorio(conn).salvar(
            LimiteRisco(investidor_id, LIMITE_POR_OPERACAO_CENTAVOS, LIMITE_DIARIO_CENTAVOS))
        if "PETR4" in ativos:
            PosicaoRepositorio(conn).salvar(Posicao(investidor_id, "PETR4", 1000, 0, 3500))
        for ticker, preco in COTACOES_INICIAIS.items():
            if ticker in ativos and cotacoes.ultima(ticker) is None:
                cotacoes.inserir(ticker, preco, agora)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cria o banco do SentinelTrade (dados simulados).")
    ap.add_argument("--caminho", default="sentinel.db", help="arquivo do banco (padrão: sentinel.db)")
    ap.add_argument("--demo", action="store_true", help="cria os usuários de demonstração")
    args = ap.parse_args(argv)

    destino = Path(args.caminho)
    if str(destino) != ":memory:":
        destino.parent.mkdir(parents=True, exist_ok=True)
    conn = conectar(destino)
    try:
        criar_schema(conn)
        carregar_seed(conn)
        print("Banco pronto em %s (esquema e dados-base carregados)." % args.caminho)
        if args.demo:
            criados, existentes = popular_demonstracao(conn)
            for email in existentes:
                print("Já existe: %s (a senha original não pode ser mostrada de novo)." % email)
            if criados:
                print("\nCREDENCIAIS DE DEMONSTRAÇÃO. Anote agora: não serão exibidas novamente.")
                for c in criados:
                    print("\n  Perfil : %s\n  E-mail : %s\n  Senha  : %s\n  MFA    : %s\n  QR/URI : %s" % (
                        c.perfil, c.email, c.senha, c.segredo_mfa, c.uri_mfa))
        print("\nAviso: o SentinelTrade opera exclusivamente com dados e operações simuladas.")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
