"""Ponto de entrada: `python -m sentinel` (com `src` no PYTHONPATH; veja o README).

Configuração por variáveis SENTINEL_* (modelo no .env.example). O banco precisa existir com usuários:
crie com `python database/criar_banco.py --demo`.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from sentinel.dominio.excecoes import ValidacaoError
from sentinel.infra.composicao import montar_aplicacao
from sentinel.infra.configuracao import Configuracao
from sentinel.interface.cli import CLI


def _configurar_log(arquivo: str) -> None:
    """Log técnico vai para arquivo, para não misturar com a tela. Nenhum segredo é registrado."""
    logging.basicConfig(filename=arquivo, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sentinel", description="SentinelTrade (dados e operações simulados).")
    ap.add_argument("--banco", help="arquivo do banco SQLite (padrão: SENTINEL_CAMINHO_BANCO ou sentinel.db)")
    args = ap.parse_args(argv)
    try:
        config = Configuracao.do_ambiente()
    except ValidacaoError as erro:
        print(erro.mensagem_usuario, file=sys.stderr)
        return 2
    caminho = Path(args.banco or config.caminho_banco)
    if not caminho.exists():
        print("Banco não encontrado em %s. Crie-o com: python database/criar_banco.py --demo --caminho %s"
              % (caminho, caminho), file=sys.stderr)
        return 2
    _configurar_log(config.arquivo_log)
    app = montar_aplicacao(caminho, config)
    try:
        relatorio = app.iniciar_processamento()  # recupera a fila (RNF13) e liga o worker em segundo plano
        if relatorio.itens_devolvidos or relatorio.ordens_reenfileiradas:
            print("Recuperação: %d item(ns) da fila retomado(s) após reinício." % (
                relatorio.itens_devolvidos + len(relatorio.ordens_reenfileiradas)))
        CLI(app).executar()
    finally:
        app.encerrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
