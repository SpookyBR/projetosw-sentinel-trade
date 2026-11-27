# SentinelTrade — Plataforma de Trade Financeiro de Alta Criticidade

O **SentinelTrade** é uma plataforma de negociação segura, rastreável e tolerante a falhas para o mercado de capitais **simulado** (ações, ETFs e fundos imobiliários) da corretora fictícia **Orion Capital**.

Por se tratar de um sistema financeiro de **alta criticidade**, o projeto prioriza segurança, rastreabilidade das ordens, controle de risco, auditoria imutável e resiliência (timeout, retentativa, idempotência e indisponibilidade segura).

Projeto integrador da disciplina **Projeto de Software**, da **Universidade Presbiteriana Mackenzie** (Faculdade de Computação e Informática — FCI).

> ## ⚠️ Aviso: sistema 100% simulado
> Este projeto é acadêmico. **Todos os dados e operações são simulados**: não há dinheiro real, corretora real, bolsa real, cotações reais nem dados pessoais reais. Nenhuma ordem enviada por este sistema tem qualquer efeito financeiro.

---

## Integrantes

| Nome | TIA | GitHub |
|---|---|---|
| Miguel Bastos Dias Barbosa | 10736603 | [@SpookyBR](https://github.com/SpookyBR) |
| Arthur Candido Palma | 10743580 | [@arthurcpalm0](https://github.com/arthurcpalm0) |
| Kauê Cordeiro Abreu | 10741435 | [@kaue-byte](https://github.com/kaue-byte) |

---

## Status do projeto

O núcleo do sistema está implementado e testado, com interface de linha de comando para os quatro perfis. A situação de cada requisito está na [matriz de rastreabilidade](docs/requisitos/matriz-rastreabilidade.md).

| Área | Situação |
|---|---|
| Requisitos, regras de negócio e casos de uso | Documentados (`docs/requisitos/`, `docs/uml/`) |
| Domínio (ordens, estados, usuários, contas, ativos, posições, limites, auditoria) | Implementado e testado |
| Segurança (hash scrypt, MFA TOTP, bloqueio, controle de acesso por perfil) | Implementado e testado |
| Banco de dados (SQLite, restrições, gatilhos, repositórios) | Implementado e testado |
| Serviços (autenticação, ordens, validação, risco, auditoria, execução, notificação, modo seguro) | Implementado e testado |
| Integrações simuladas (cotações, bolsa, notificação) com latência e falha configuráveis | Implementado e testado (simulado) |
| Resiliência (timeout, retentativa, fila com worker, recuperação, modo seguro) | Implementado e testado |
| Interface (CLI por perfil) | Implementado e testado |
| TLS, criptografia em repouso, alta disponibilidade e várias máquinas | Apenas especificado (arquitetura-alvo, RNF08) |

---

## Linguagem, banco e tecnologias

| Finalidade | Escolha |
|---|---|
| Linguagem | **Python 3.11+** (desenvolvido e testado em 3.13; a CI usa 3.12) |
| Paradigma | Programação orientada a objetos, em arquitetura em camadas |
| Banco de dados | **SQLite** (módulo `sqlite3` da biblioteca padrão), com transações `BEGIN IMMEDIATE` |
| Fila de mensagens | Tabela `fila_ordens` + worker em thread (simula um broker e sobrevive a reinício) |
| Testes | pytest |
| Segurança (hash e MFA) | `hashlib.scrypt` e TOTP (RFC 6238), apenas biblioteca padrão |
| Análise de segurança | bandit (código) e pip-audit (dependências), no pipeline de CI |
| Versionamento | Git e GitHub |
| Modelagem UML | draw.io, Mermaid e Python (Matplotlib) |

**Por que SQLite e biblioteca padrão?** O banco é local, simples de reproduzir e não exige servidor. Evitamos frameworks para manter poucas dependências, o que reduz a superfície de ataque e facilita a auditoria. As consultas são sempre **parametrizadas**. A arquitetura-alvo do documento de requisitos (PostgreSQL, RabbitMQ, Docker Compose) está descrita na restrição RT08; aqui ela é simulada.

### Dependências

Listadas em [`requirements.txt`](requirements.txt). A única dependência de execução e teste é o `pytest`. A CI instala também `bandit` e `pip-audit`, só para a análise de segurança.

---

## Arquitetura

Camadas e regra de dependência: **interface → serviços → (domínio, repositórios, integrações)**. O domínio não depende de nenhuma outra camada; só `repositorios/` (e `infra/banco.py`) escrevem SQL; a interface nunca acessa o banco. O diagrama de classes está em [`docs/diagramas/`](docs/diagramas/).

| Pacote | Responsabilidade | Principais classes |
|---|---|---|
| `dominio/` | Entidades, regras puras e exceções | `Ordem` (abstrata), `OrdemCompra`, `OrdemVenda`, `StatusOrdem`, `Usuario` (abstrata) e perfis, `Conta`, `Posicao`, `LimiteRisco`, `Cotacao`, `SentinelError` e derivadas |
| `seguranca/` | Senha, MFA e controle de acesso | `gerar_hash`/`verificar_senha` (scrypt), TOTP, `exigir_permissao` |
| `repositorios/` | Único lugar com SQL (parametrizado) | `OrdemRepositorio`, `FilaRepositorio`, `ReservaRepositorio`, `AuditoriaRepositorio`, `EstadoSistemaRepositorio`... |
| `servicos/` | Casos de uso | `AuthService`, `OrdemService`, `ValidadorOrdem`, `RiscoService`, `ExecucaoOrdemService`, `NotificacaoService`, `ModoSeguroService`, `CotacaoService`, `CarteiraService`, `AdministracaoService`, `AuditoriaService` |
| `integracoes/` | Sistemas externos simulados, atrás de interfaces | `CotacaoProvider`, `BolsaGateway`, `NotificadorExterno` e as implementações `...Simulado(a)` |
| `infra/` | Banco, timeout, retentativa, fila, recuperação, configuração e montagem | `executar_com_timeout`, `PoliticaRetentativa`, `WorkerFila`, `recuperar_fila`, `Configuracao`, `montar_aplicacao` |
| `interface/` | CLI por perfil | `CLI`, autenticador simulado |

### Fluxo de uma ordem

1. A CLI valida o formato e chama o serviço; a permissão é conferida no servidor a cada comando.
2. `OrdemService` reconhece reenvio pela chave de idempotência (RN08), grava a ordem como CRIADA, valida (mercado, cotação, faixa de preço, limites, saldo ou posição), reserva o valor ou a quantidade e, **na mesma transação**, leva a ordem a VALIDADA e a coloca na fila (ou a REJEITADA, com auditoria e notificação).
3. O worker (thread com conexão própria) pega o item, chama a bolsa simulada **fora de transação**, com timeout (3 s) e até 3 tentativas com espera crescente, e aplica a resposta (execução, rejeição ou cancelamento) numa única transação com saldo, posição, reserva, auditoria e notificação.
4. Se a bolsa não responde, o sistema entra em **modo de indisponibilidade segura**: novas ordens são enfileiradas com aviso ou recusadas, conforme a política (RN14); nada some e a carteira não muda. Quando a verificação de saúde da bolsa responde, a fila é reprocessada, cancelamentos primeiro.
5. Ao iniciar, a recuperação devolve à fila o que ficou pela metade; reprocessar é seguro porque a bolsa é idempotente pelo id da ordem e só a diferença executada é liquidada (RN17).

---

## Organização do repositório

```
Mercado-Trade/
├── README.md
├── .gitignore
├── .env.example           # modelo das variáveis SENTINEL_* (só nomes, sem valores)
├── requirements.txt
├── pytest.ini
├── .github/workflows/     # pipeline de CI (pytest, bandit, pip-audit)
├── database/              # schema.sql, seed.sql e criar_banco.py
├── diagrams/              # diagramas adicionais
├── docs/
│   ├── enunciado/         # enunciado do professor
│   ├── requisitos/        # requisitos, regras de negócio e rastreabilidade
│   ├── uml/casos-de-uso/  # diagrama e descrições de casos de uso
│   ├── diagramas/         # diagrama entidade-relacionamento e diagrama de classes
│   ├── evidencias/        # testes, bandit, pip-audit, CI e histórico de commits
│   ├── planejamento/      # plano de implementação
│   └── roteiro-demonstracao.md
├── src/sentinel/
│   ├── __main__.py        # python -m sentinel
│   ├── dominio/
│   ├── seguranca/
│   ├── repositorios/
│   ├── servicos/
│   ├── integracoes/       # cotações, bolsa e notificação simuladas
│   ├── infra/             # banco, timeout, retentativa, worker, recuperação, configuração, composição
│   └── interface/         # CLI e autenticador simulado
└── tests/
    ├── unitarios/         # domínio, regras e componentes isolados (sem banco)
    └── integracao/        # serviços, worker e CLI sobre SQLite real (em memória ou arquivo temporário)
```

---

## Como executar

### Pré-requisitos

- [Git](https://git-scm.com)
- Python 3.11 ou superior
- Acesso ao repositório (ele é **privado**; é preciso ser colaborador)

### Passo a passo

```bash
# 1. Clonar
git clone https://github.com/SpookyBR/Mercado-Trade.git
cd Mercado-Trade

# 2. Criar e ativar o ambiente virtual
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Instalar as dependências
pip install -r requirements.txt

# 4. Criar o banco com os usuários de demonstração (as senhas e os segredos de MFA aparecem UMA vez)
python database/criar_banco.py --demo

# 5. Rodar a CLI (o pacote não é instalado: aponte o PYTHONPATH para src)
export PYTHONPATH=src            # Windows (PowerShell): $env:PYTHONPATH="src"
python -m sentinel

# 6. Em outro terminal (com o mesmo PYTHONPATH), gerar o código de MFA de um usuário
python -m sentinel.interface.autenticador_simulado
```

A CLI recupera a fila e liga o worker em segundo plano ao iniciar. O log técnico vai para `sentinel.log` (ignorado pelo Git, sem senhas nem segredos). Fora do horário de pregão (dias úteis, 10h às 17h de Brasília) as ordens são rejeitadas com "Mercado fechado" (RN04); para demonstrar em outro horário, use `SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO=1`.

O passo a passo completo da apresentação, com cenários normais e de falha, está no [roteiro de demonstração](docs/roteiro-demonstracao.md).

### Variáveis de ambiente

O `.env.example` lista as variáveis `SENTINEL_*` aceitas (tempo limite, retentativas, política do modo seguro, caminho do banco e da simulação das integrações) e **não contém valores nem segredos**: nenhuma é obrigatória, todas têm padrão no código (`src/sentinel/infra/configuracao.py`). A aplicação lê as variáveis do ambiente do processo; ela não carrega o arquivo `.env` sozinha. Valor inválido é recusado na inicialização, com o nome da variável a corrigir.

### Banco de dados

[`database/schema.sql`](database/schema.sql) cria as 14 tabelas, com `CHECK`, `UNIQUE`, chaves estrangeiras e os gatilhos que impedem alterar ou apagar a auditoria; [`database/seed.sql`](database/seed.sql) traz só ativos fictícios. Os dois podem rodar mais de uma vez. Os usuários de demonstração são criados em tempo de execução por `criar_banco.py --demo`, com senha aleatória, para nenhum segredo ficar no repositório. O diagrama está em [`docs/diagramas/diagrama-entidade-relacionamento.md`](docs/diagramas/diagrama-entidade-relacionamento.md).

---

## Testes

```bash
python -m pytest                       # suíte completa
python -m pytest tests/unitarios       # só os unitários (sem banco)
python -m pytest tests/integracao      # serviços, worker e CLI sobre SQLite
python -m pytest -k modo_seguro -v     # um assunto específico
```

O `pytest.ini` já configura `pythonpath = src`. Os testes de integração usam SQLite em memória (ou arquivo temporário, nos de reinício e de workers em paralelo), relógio controlado e as integrações simuladas com latência e falhas programadas. Os nomes dos testes seguem os casos do Anexo B dos requisitos (por exemplo, `test_tc_rnf10_...`), o que liga cada teste à [matriz de rastreabilidade](docs/requisitos/matriz-rastreabilidade.md).

Análise de segurança, como na CI:

```bash
pip install bandit pip-audit
bandit -r src -ll
pip-audit -r requirements.txt
```

As saídas registradas estão em [`docs/evidencias/`](docs/evidencias/).

---

## Entregáveis

| # | Entregável | Onde está |
|---|---|---|
| 1 | Repositório Git organizado | Este repositório |
| 2 | Engenharia de requisitos | [`docs/requisitos/`](docs/requisitos/) |
| 3 | UML: casos de uso | [`docs/uml/casos-de-uso/`](docs/uml/casos-de-uso/) |
| 4 | Diagramas entidade-relacionamento e de classes | [`docs/diagramas/`](docs/diagramas/) |
| 5 | Implementação (Python + SQL) | [`src/`](src/), [`database/`](database/) e [`tests/`](tests/) |
| 6 | Roteiro de demonstração | [`docs/roteiro-demonstracao.md`](docs/roteiro-demonstracao.md) |
| 7 | Evidências de desenvolvimento | [`docs/evidencias/`](docs/evidencias/) |

---

## Escopo do sistema

O SentinelTrade deve:

- autenticar usuários com MFA;
- manter investidores, contas, carteiras, ativos e limites de risco;
- receber cotações de um provedor externo **simulado**;
- permitir ordens de compra, venda, cancelamento e consulta;
- validar saldo, posição em carteira, limite de risco e situação do mercado antes de transmitir a ordem;
- integrar-se a uma Bolsa/Corretora **simulada**;
- acompanhar o ciclo de vida das ordens (criada, validada, enviada, parcialmente executada, executada, rejeitada, cancelada);
- registrar logs de auditoria imutáveis, com hash encadeado;
- notificar o investidor sobre execução, rejeição, cancelamento ou falha;
- operar com recuperação de falhas e prevenção de ordens duplicadas (idempotência).

---

## Diagrama de casos de uso

![Diagrama de casos de uso do SentinelTrade](docs/uml/casos-de-uso/SentinelTrade-Casos-de-Uso.png)

---

## Segurança

- Nenhuma senha, token, chave de API ou dado sensível é versionado.
- O `.env` está no `.gitignore`; o `.env.example` é versionado e não contém valores.
- Senhas são armazenadas apenas como hash (scrypt com salt); o MFA (TOTP) é obrigatório para todos os perfis, com anti-replay do código e bloqueio de 15 minutos após 5 tentativas inválidas.
- A permissão é conferida no serviço, no servidor, a cada operação; o menu da CLI só esconde o que o perfil não pode fazer. Toda negação é auditada.
- Na CLI, senha e código MFA são lidos sem eco e nunca são exibidos; o segredo de MFA de um usuário novo aparece uma única vez.
- Todas as consultas SQL são parametrizadas; não há uso de `eval`/`exec`.
- As entradas são validadas no servidor, com lista de valores permitidos (por exemplo, o formato do ticker).
- Valores monetários são inteiros em centavos, para evitar erros de ponto flutuante.
- Logs e mensagens de erro não expõem senhas, tokens nem segredos; erro inesperado aparece para o usuário só como um código de correlação.
- A auditoria é somente de inclusão (gatilhos no banco) e encadeada por hash; o Auditor verifica a integridade pela CLI.
- O pipeline de CI roda testes, `bandit` e `pip-audit` a cada push.

---

## Convenção de commits

Usamos prefixos curtos nas mensagens:

| Prefixo | Uso |
|---|---|
| `docs:` | documentação, README, requisitos, evidências |
| `uml:` | diagramas |
| `db:` | `schema.sql` e `seed.sql` |
| `feat:` | nova funcionalidade |
| `test:` | testes |
| `ci:` | pipeline |