# Integração contínua (CI) — verificação

Data: 22/11/2026.

## O pipeline

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) roda a cada push e pull request, em `ubuntu-latest` com Python 3.12:

1. `pip install -r requirements.txt bandit pip-audit`
2. `python -m pytest`
3. `bandit -r src -ll` (falha se houver achado de severidade média ou alta)
4. `pip-audit -r requirements.txt` (falha se alguma dependência tiver vulnerabilidade conhecida)

O arquivo do workflow não foi alterado nesta entrega.

## Reprodução local dos mesmos passos

Os três passos foram executados num ambiente virtual limpo com Python 3.12 e só o `requirements.txt` instalado (mais `bandit` e `pip-audit`, como a CI faz):

| Passo | Resultado | Evidência |
|---|---|---|
| `python -m pytest` (Python 3.12) | 1086 testes passaram, código de saída 0 | [`testes.txt`](testes.txt) |
| `python -m pytest` (Python 3.11, versão mínima) | 1086 testes passaram, código de saída 0 | [`testes-python311.txt`](testes-python311.txt) |
| `bandit -r src -ll` | nenhum achado médio ou alto, código de saída 0 | [`bandit.txt`](bandit.txt), seção 1 |
| `pip-audit -r requirements.txt` | "No known vulnerabilities found", código de saída 0 | [`pip-audit.txt`](pip-audit.txt) |

Durante esta verificação o bandit apontou um achado médio (B608) numa consulta montada com `%` em `reserva_repositorio.py` (a lista de colunas era constante, sem entrada do usuário). A consulta foi reescrita como texto literal antes desta entrega, e o bandit passou a terminar sem achados nesse nível.

Achados de severidade baixa que continuam (seção 2 de `bandit.txt`): dois B311, uso de `random.Random` em `integracoes/_simulacao.py` e `integracoes/cotacao_provider.py`. Eles geram preços e falhas da **simulação**, não segredos; tokens, senhas e segredos de MFA usam o módulo `secrets`. O nível usado pela CI (`-ll`) não os considera.

## O que só pode ser confirmado no GitHub

Esta verificação não teve acesso ao repositório no GitHub (ele é privado), então não há aqui o resultado de uma execução do GitHub Actions. Depois do push, confira a aba **Actions** do repositório: o job `testes-e-seguranca` deve terminar verde, com os mesmos resultados da tabela acima.
