# Evidências

| Arquivo | Conteúdo | Como foi gerado |
|---|---|---|
| [`testes.txt`](testes.txt) | Saída completa de `python -m pytest -v` (Python 3.12) | Execução real em 22/11/2026 |
| [`testes-python311.txt`](testes-python311.txt) | Resumo da mesma suíte no Python 3.11 | Execução real em 22/11/2026 |
| [`cobertura.txt`](cobertura.txt) | Cobertura por arquivo (total de 95%; meta de referência do RNF20: 70%) | `coverage` instalado só para a medição |
| [`bandit.txt`](bandit.txt) | Análise estática: comando da CI e todas as severidades | Execução real em 22/11/2026 |
| [`pip-audit.txt`](pip-audit.txt) | Vulnerabilidades conhecidas nas dependências | Execução real em 22/11/2026 |
| [`ci.md`](ci.md) | Pipeline, reprodução local dos passos e o que falta confirmar no GitHub | — |
| [`historico-commits.txt`](historico-commits.txt) e [`participacao-integrantes.txt`](participacao-integrantes.txt) | Histórico e contagem de commits por integrante | Gerados antes desta entrega; **regenerar depois do push** com `git log --oneline --graph > docs/evidencias/historico-commits.txt` e `git shortlog -sn > docs/evidencias/participacao-integrantes.txt` |

Os arquivos `__main__.py` e `autenticador_simulado.py` aparecem com 0% na cobertura porque são pontos de entrada interativos. A CLI completa é coberta pelos testes de `tests/integracao/test_cli*.py`. O `python -m sentinel` foi executado de ponta a ponta com banco em arquivo e worker em segundo plano, seguindo o [roteiro de demonstração](../roteiro-demonstracao.md).
