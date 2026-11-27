# SentinelTrade — Documento de Requisitos

| | |
|---|---|
| Projeto | SentinelTrade — Plataforma de Trade Financeiro de Alta Criticidade |
| Cliente (fictício) | Orion Capital |
| Disciplina | Projeto de Software — Universidade Presbiteriana Mackenzie |
| Equipe | Miguel Bastos Dias Barbosa, Arthur Candido Palma e Kauê Cordeiro Abreu |
| Versão | 2.1 |
| Data | 22/11/2026 |

> **Aviso:** o SentinelTrade opera exclusivamente com **dados e operações simulados**. Não há dinheiro, corretora, bolsa ou cotações reais.

Documentos relacionados: [regras de negócio](regras-de-negocio.md) · [matriz de rastreabilidade](matriz-rastreabilidade.md) · [diagrama e descrições dos casos de uso](../uml/casos-de-uso/).

## 1. Visão do sistema

O SentinelTrade é uma plataforma simulada de negociação de ativos financeiros (ações, ETFs e fundos imobiliários) da corretora fictícia Orion Capital. Ela permite que investidores autenticados acompanhem sua carteira, consultem cotações e realizem operações de compra e venda, respeitando saldo, posição disponível, limites de risco e regras de segurança.

O sistema deve garantir que as ordens sejam **rastreáveis**, que **não sejam executadas de forma duplicada** e que todos os eventos relevantes sejam **registrados em auditoria**.

### 1.1 Objetivos

- **O1.** Nenhuma ordem é transmitida sem validação de saldo, posição, limite de risco e situação do mercado.
- **O2.** Ordens duplicadas são impedidas, mesmo com reenvio, falha de rede ou retentativa.
- **O3.** Toda ação relevante é rastreável, com registro de auditoria imutável.
- **O4.** O sistema opera de forma segura diante de falhas nas integrações externas.
- **O5.** Dados e acessos são protegidos por MFA, controle por perfil e boas práticas de segurança.

### 1.2 Criticidade

Uma ordem duplicada, uma cotação incorreta, a ausência de validação de saldo ou a falha na auditoria podem causar prejuízo ao investidor, à corretora e à integridade do mercado. Por isso, segurança, consistência e resiliência têm prioridade sobre conveniência.

## 2. Escopo

**Dentro do escopo:** cadastro de investidores, contas, carteiras, ativos e limites; autenticação com MFA e controle por perfil; cotações de um provedor simulado; envio, cancelamento e acompanhamento de ordens de compra e venda; validações pré-negociação; integração com corretora simulada; notificações; auditoria imutável; resiliência (timeout, retentativa, idempotência, fila e modo de indisponibilidade).

**Fora do escopo:** dinheiro, bolsa ou corretora reais; liquidação e custódia reais; derivativos, operações alavancadas e venda a descoberto; aplicativos móveis nativos.

## 3. Atores

| Ator | Tipo | Responsabilidade | Casos de uso |
|---|---|---|---|
| Investidor | Humano | Cliente da corretora: consulta cotações, carteira, saldo, histórico e status; envia e cancela ordens. | UC01–UC06, UC10–UC12 |
| Administrador | Humano | Gerencia usuários, ativos, limites e parâmetros operacionais. Não envia ordens em nome do investidor. | UC01, UC13–UC15 |
| Analista de Risco | Humano | Consulta e ajusta limites de risco e acompanha ordens bloqueadas ou rejeitadas. | UC01, UC14, UC16 |
| Auditor | Humano (extra) | Consulta a trilha de auditoria, somente leitura. Perfil adicional da equipe. | UC01, UC17 |
| Corretora/Bolsa Simulada | Sistema externo | Recebe ordens válidas e devolve confirmação, execução, rejeição ou falha. | UC09, UC19 |
| Provedor de Cotações | Sistema externo | Fornece valores atualizados (simulados) dos ativos. | UC18 |
| Serviço de Notificação | Sistema externo | Informa o investidor sobre eventos relevantes. | UC21 |
| Serviço de Auditoria | Sistema externo | Mantém o registro de ações, decisões e alterações de estado. | UC20 |

Os sete atores pedidos pelo professor estão presentes; o **Auditor** é um perfil adicional da equipe. O diagrama está em [`docs/uml/casos-de-uso/SentinelTrade-Casos-de-Uso.png`](../uml/casos-de-uso/SentinelTrade-Casos-de-Uso.png).

### 3.1 Catálogo de casos de uso

| ID | Caso de uso | Ator principal | Relações no diagrama |
|---|---|---|---|
| UC01 | Autenticar-se com MFA | Investidor, Administrador, Analista de Risco, Auditor | — |
| UC02 | Consultar carteira | Investidor | — |
| UC03 | Consultar saldo | Investidor | — |
| UC04 | Consultar cotação | Investidor | inclui UC18 |
| UC05 | Enviar ordem de compra | Investidor | inclui UC07, UC09 e UC20 |
| UC06 | Enviar ordem de venda | Investidor | inclui UC07, UC09 e UC20 |
| UC07 | Validar ordem | Sistema (interno) | incluído por UC05 e UC06; inclui UC08 |
| UC08 | Verificar saldo ou posição | Sistema (interno) | incluído por UC07 |
| UC09 | Transmitir ordem à corretora | Corretora/Bolsa Simulada | incluído por UC05, UC06 e UC10; estendido por UC22 |
| UC10 | Cancelar ordem | Investidor | inclui UC09, UC20 e UC21 |
| UC11 | Consultar status da ordem | Investidor | — |
| UC12 | Consultar histórico de operações | Investidor | — |
| UC13 | Gerenciar ativos | Administrador | — |
| UC14 | Gerenciar limites de risco | Administrador, Analista de Risco | — |
| UC15 | Gerenciar usuários | Administrador | — |
| UC16 | Acompanhar ordens bloqueadas ou rejeitadas | Analista de Risco | — |
| UC17 | Consultar auditoria | Auditor | — |
| UC18 | Obter cotações do provedor | Provedor de Cotações | incluído por UC04 |
| UC19 | Processar execução ou rejeição da ordem | Corretora/Bolsa Simulada | inclui UC20 e UC21 |
| UC20 | Registrar auditoria | Serviço de Auditoria | incluído por UC05, UC06, UC10 e UC19 |
| UC21 | Enviar notificação | Serviço de Notificação | incluído por UC10 e UC19 |
| UC22 | Ativar modo de indisponibilidade segura | Sistema (interno) | estende UC09 |

Casos de uso marcados como “Sistema (interno)” são acionados por `include` ou `extend` e não têm ator no diagrama.

### 3.2 Relações `include` e `extend`

| Origem | Tipo | Destino | Justificativa |
|---|---|---|---|
| UC04 | «include» | UC18 | A cotação vem do provedor externo. |
| UC05 | «include» | UC07 | Toda ordem de compra é validada. |
| UC06 | «include» | UC07 | Toda ordem de venda é validada. |
| UC07 | «include» | UC08 | A validação verifica saldo (compra) ou posição (venda). |
| UC05 | «include» | UC09 | A ordem validada é transmitida à corretora. |
| UC06 | «include» | UC09 | A ordem validada é transmitida à corretora. |
| UC10 | «include» | UC09 | O cancelamento também é transmitido à corretora. |
| UC05 | «include» | UC20 | Toda ordem enviada é auditada. |
| UC06 | «include» | UC20 | Toda ordem enviada é auditada. |
| UC10 | «include» | UC20 | Todo cancelamento é auditado (RN13). |
| UC10 | «include» | UC21 | O cancelamento gera notificação (RN13). |
| UC19 | «include» | UC20 | Toda execução ou rejeição é auditada (RN13). |
| UC19 | «include» | UC21 | Toda execução ou rejeição gera notificação (RN13). |
| UC22 | «extend» | UC09 | Condicional: só ocorre quando a corretora está indisponível (RN14). |

O `extend` é usado apenas para o comportamento condicional (UC22, quando a corretora está indisponível). A idempotência (RN08) é verificada dentro de Enviar ordem e de Cancelar ordem, sem caso de uso próprio.

## 4. Requisitos funcionais

Prioridade: Alta = essencial para a entrega; Média = importante.

| ID | Requisito | Critério de aceitação | Casos de uso | Prioridade |
|---|---|---|---|---|
| RF01 | O sistema deve permitir cadastrar e manter investidores, com dados pessoais (fictícios), conta e carteira. | Investidor cadastrado com dados válidos tem conta e carteira criadas; dados inválidos são recusados. | UC15 | Alta |
| RF02 | O sistema deve autenticar usuários com senha e exigir um segundo fator de autenticação simulado (MFA). | Usuário válido só acessa após informar o código MFA correto; usuário inválido ou código incorreto é bloqueado. | UC01 | Alta |
| RF03 | O sistema deve restringir funcionalidades por perfil (Investidor, Administrador, Analista de Risco, Auditor). | Cada perfil acessa apenas suas funções; acesso indevido é negado no servidor. | UC01, UC13, UC14, UC15, UC16, UC17 | Alta |
| RF04 | O investidor deve consultar cotações dos ativos disponíveis. | O sistema apresenta preço, horário da cotação e variação simulada. | UC04, UC18 | Alta |
| RF05 | O investidor deve consultar saldo, carteira e posição por ativo. | A carteira apresenta ativos, quantidades, preço médio e valor estimado; o saldo é exibido separadamente. | UC02, UC03 | Alta |
| RF06 | O investidor deve enviar ordens de compra e de venda. | A compra só é aceita quando houver saldo e limite disponíveis; a venda só quando houver quantidade disponível do ativo. | UC05, UC06 | Alta |
| RF07 | O sistema deve validar as ordens antes da transmissão à corretora simulada (dados, saldo, posição, limite de risco e situação do mercado). | Dados inválidos, saldo insuficiente, posição insuficiente, limite excedido ou mercado fechado impedem o envio. | UC07, UC08 | Alta |
| RF08 | O sistema deve impedir ordens duplicadas (reenvio ou clique duplo) por chave de idempotência. | A mesma chave devolve a ordem original e não cria outra. | UC05, UC06, UC10 | Alta |
| RF09 | O sistema deve transmitir a ordem à corretora simulada e processar a confirmação, a execução ou a rejeição. | Confirmação, execução e rejeição atualizam ordem, saldo e posição de forma consistente. | UC09, UC19 | Alta |
| RF10 | O investidor deve cancelar uma ordem ainda não totalmente executada. | Ordens executadas, rejeitadas ou já canceladas não podem ser canceladas; o cancelamento libera a reserva. | UC10 | Alta |
| RF11 | O sistema deve controlar o ciclo de vida da ordem e permitir acompanhar o status. | O usuário visualiza o status atualizado de cada ordem; toda mudança segue as transições do Anexo A. | UC11 | Alta |
| RF12 | O investidor deve consultar o histórico de ordens e operações, com filtro por período, ativo e status. | O histórico mostra apenas ordens do próprio investidor e respeita os filtros informados. | UC12 | Média |
| RF13 | O sistema deve notificar o investidor sobre eventos críticos. | Uma notificação é gerada em execução, rejeição, cancelamento ou falha. | UC10, UC19, UC21 | Média |
| RF14 | O administrador deve gerenciar ativos negociáveis, limites e parâmetros operacionais do sistema. | Alterações realizadas ficam registradas na auditoria e disponíveis para consulta. | UC13, UC14 | Média |
| RF15 | O sistema deve registrar em log de auditoria imutável todo evento relevante (login, criação, validação, rejeição, envio, execução, cancelamento e alteração de limite). | Cada evento gera um registro com data/hora, usuário, ação, resultado e ID de correlação; o registro não pode ser alterado nem removido. | UC20 | Alta |
| RF16 | O auditor deve poder consultar a trilha de auditoria, sem poder alterá-la. | O auditor lista e filtra registros; qualquer tentativa de alteração é bloqueada. | UC17 | Média |
| RF17 | Em caso de indisponibilidade da corretora, o sistema deve entrar em modo seguro (enfileirar ou rejeitar ordens de forma controlada e avisar o usuário). | A ordem não é apagada nem altera indevidamente a carteira; ao voltar, as ordens enfileiradas são reprocessadas sem duplicidade. | UC22, UC09 | Alta |
| RF18 | O analista de risco deve consultar e ajustar limites de risco e acompanhar ordens bloqueadas ou rejeitadas. | O analista altera limites (com registro em auditoria) e lista as ordens rejeitadas ou bloqueadas com o motivo. | UC14, UC16 | Média |

## 5. Requisitos não funcionais

Valores numéricos marcados como “referência” são parâmetros configuráveis.

| ID | Categoria | Requisito | Critério de verificação |
|---|---|---|---|
| RNF01 | Segurança | Senhas armazenadas apenas como hash com salt (nesta implementação, scrypt). | Nenhuma senha em texto puro no banco ou nos logs. |
| RNF02 | Segurança | MFA obrigatório para todos os perfis (TOTP simulado). | Login sem segundo fator é recusado. |
| RNF03 | Segurança | Controle de acesso por perfil (RBAC) aplicado no servidor, com permissões mínimas por perfil. | Acesso indevido é negado. |
| RNF04 | Segurança | Validação de todas as entradas no servidor (formato, tipo, tamanho, intervalo e allowlist) e consultas SQL parametrizadas. | Payloads de SQL injection e XSS não têm efeito. |
| RNF05 | Segurança | Tratamento seguro de exceções, sem expor stack trace, SQL ou dados internos. | Erros retornam mensagem genérica e código de correlação. |
| RNF06 | Segurança | Atributos privados e encapsulamento nas classes de domínio. | Revisão de código. |
| RNF07 | Segurança | Nenhum segredo, token ou chave no repositório; logs sem segredos. | O .env.example é versionado sem valores e o .env está no .gitignore; varredura de segredos. |
| RNF08 | Segurança | Confidencialidade: TLS em trânsito e criptografia de dados sensíveis em repouso na arquitetura-alvo (na versão acadêmica local, simulado). | Na arquitetura-alvo, nenhuma comunicação sem HTTPS. |
| RNF09 | Resiliência | Timeout em toda integração externa (cotações e corretora). | Chamada abortada ao exceder o limite (referência: 3 s). |
| RNF10 | Resiliência | Retentativa controlada, com limite de tentativas e espera crescente (backoff). | No máximo N tentativas (referência: 3). |
| RNF11 | Resiliência | Idempotência no envio e no cancelamento de ordens. | A mesma chave gera um único efeito. |
| RNF12 | Resiliência | Processamento assíncrono das ordens por fila de mensagens. | Ordem enfileirada é processada após a volta do serviço. |
| RNF13 | Resiliência | Recuperação de falhas: reprocessar mensagens pendentes ao reiniciar. | Nenhuma ordem perdida após queda simulada. |
| RNF14 | Resiliência | Consistência de dados, com transações atômicas entre saldo, ordem e log. | Nenhum saldo divergente após falhas parciais. |
| RNF15 | Qualidade | Auditabilidade: logs imutáveis, com data/hora, usuário, ação e resultado. | Alteração ou remoção de log é bloqueada. |
| RNF16 | Qualidade | Integridade dos registros financeiros: não são alterados, apenas complementados. | Verificação de hash ou encadeamento do log. |
| RNF17 | Qualidade | Disponibilidade dos serviços principais, com degradação controlada. Falha em serviço externo não corrompe ordens nem posições. | Health checks e teste de falha da corretora. |
| RNF18 | Qualidade | Desempenho: validação e aceite da ordem em até 500 ms (p95); consultas de carteira e cotação em até 2 s (referência para o ambiente simulado). | Teste de carga simples. |
| RNF19 | Qualidade | Rastreabilidade: identificador de correlação em toda a cadeia (ordem, validação, corretora, notificação). | Um ID permite reconstruir o fluxo nos logs. |
| RNF20 | Qualidade | Manutenibilidade: arquitetura em camadas, código, documentação, banco e diagramas organizados e versionados; cobertura de testes mínima (referência: 70%). | Relatório de cobertura e estrutura do repositório. |
| RNF21 | Qualidade | Escalabilidade: componentes sem estado, para permitir várias instâncias. | Duas instâncias funcionam em paralelo. |
| RNF22 | Qualidade | Privacidade: dados do investidor acessíveis somente a usuários autorizados. | Investidor não acessa dados de outro; perfis sem permissão são negados. |
| RNF23 | Qualidade | Integridade da ordem: toda ordem possui investidor, ativo, tipo, quantidade e preço válidos. | Ordem sem algum desses campos válidos não é criada. |

## 6. Regras de negócio

As regras estão detalhadas em [`regras-de-negocio.md`](regras-de-negocio.md) (RN01 a RN19).

## 7. Restrições técnicas

- **RT01.** A corretora e o provedor de cotações são simulados. Não há dinheiro nem integração real.
- **RT02.** Código e documentação ficam em repositório Git privado, com README, `.gitignore`, `.env.example`, `docs/` e histórico coerente.
- **RT03.** É proibido versionar senhas, tokens, chaves de API ou dados sensíveis.
- **RT04.** A arquitetura separa o recebimento das ordens do seu processamento, com comunicação assíncrona por fila de mensagens. Nesta versão, a fila é a tabela `fila_ordens`, consumida por um worker em thread com conexão própria (`infra/worker_fila.py`); ela simula um broker e sobrevive a reinício.
- **RT05.** Banco relacional com transações ACID para saldo, ordens e auditoria. Nesta versão, **SQLite** (`BEGIN IMMEDIATE`), com o SQL em `database/`.
- **RT06.** Toda integração externa tem timeout, retentativa controlada e tratamento de erro.
- **RT07.** A equipe tem no máximo 3 integrantes.
- **RT08.** A linguagem, escolhida na fase de implementação, é **Python 3.11+**, com orientação a objetos e arquitetura em camadas. As tecnologias de referência do documento original ficam para a arquitetura-alvo; a versão acadêmica usa equivalentes locais, sem servidor:

  | Referência original | Adotado nesta versão | Situação |
  |---|---|---|
  | Banco relacional com transações ACID (ex.: PostgreSQL) | SQLite, biblioteca padrão do Python | Implementado |
  | Fila de mensagens (ex.: RabbitMQ) | Tabela `fila_ordens` + worker em thread | Simulado |
  | Contêineres (ex.: Docker Compose) | Execução local com ambiente virtual (`venv`) | Não adotado |

## 8. Critérios de aceitação (Dado / Quando / Então)

**CA-RF02 — Autenticação com MFA**
- Dado um usuário com credenciais válidas, quando informa o código MFA correto, então o acesso é concedido e o login é auditado.
- Dado credenciais válidas, quando o código MFA é incorreto ou ausente, então o acesso é negado.
- Dado 5 tentativas inválidas seguidas, quando ocorre uma nova tentativa, então a conta está bloqueada temporariamente (RN12).

**CA-RF05 — Carteira e saldo**
- Dado um investidor com posições, quando consulta a carteira, então vê ativos, quantidades, preço médio e valor estimado.
- Dado um investidor, quando tenta consultar a carteira de outro, então o acesso é negado (RN15).

**CA-RF07 — Validação da ordem**
- Dado um saldo de R$ 1.000, quando envia uma compra de R$ 1.500, então a ordem é rejeitada por saldo insuficiente e nada é transmitido.
- Dado uma posição de 100 ações, quando tenta vender 150, então a ordem é rejeitada.
- Dado o mercado fechado, quando uma ordem é enviada, então ela é rejeitada com o motivo “mercado fechado”.
- Dado que o limite de risco foi excedido, quando a ordem é enviada, então ela é rejeitada.
- Dado um código de ativo fora do formato permitido, quando a ordem é enviada, então ela não é criada.

**CA-RF08 — Prevenção de duplicidade**
- Dado uma ordem enviada com a chave K, quando a mesma requisição é reenviada com a chave K, então o sistema devolve a ordem original e não cria outra.
- Dado duas requisições simultâneas com a mesma chave, então apenas uma ordem é criada.

**CA-RF09 — Integração com a corretora simulada**
- Dado uma ordem validada, quando a corretora confirma a execução, então saldo e posição são atualizados de forma consistente e o investidor é notificado.
- Dado que a corretora não responde dentro do timeout, quando as tentativas se esgotam, então a ordem fica pendente ou é recusada conforme RN14, sem perder a reserva indevidamente.

**CA-RF10 — Cancelamento**
- Dado uma ordem no estado Enviada, quando o investidor a cancela, então o estado passa a Cancelada, a reserva é liberada e o investidor é notificado.
- Dado uma ordem Executada, quando o investidor tenta cancelá-la, então o sistema recusa.

**CA-RF15 — Auditoria**
- Dado qualquer ação relevante, então existe um registro com data/hora, usuário, ação, resultado e ID de correlação.
- Dado um registro de auditoria, quando alguém tenta alterá-lo ou removê-lo, então a operação é bloqueada.

**CA-RF17 — Modo de indisponibilidade segura**
- Dado que a corretora está indisponível, quando o investidor envia uma ordem, então o sistema a enfileira ou recusa conforme a política e informa o usuário, sem alterar a carteira.
- Dado o retorno da corretora, então as ordens enfileiradas são reprocessadas sem duplicidade.

**CA-RNF — Segurança**
- Nenhuma senha aparece em texto puro no banco ou nos logs.
- Varredura no repositório não encontra segredos.
- Entradas com payloads de injeção ou fora de formato, tamanho ou intervalo são rejeitadas ou neutralizadas.

## 9. Correspondência com a numeração do documento do professor

O documento da Fase 1 traz uma numeração mínima “esperada, mas que pode variar”. Mantivemos a numeração da equipe e registramos a equivalência:

| Professor | Descrição | Equipe |
|---|---|---|
| RF01 | Autenticação de usuários | RF02 |
| RF02 | Segundo fator simulado | RF02, RNF02 |
| RF03 | Saldo, carteira e posição por ativo | RF05 |
| RF04 | Cotações dos ativos | RF04 |
| RF05 | Ordem de compra | RF06, RF07 |
| RF06 | Ordem de venda | RF06, RF07 |
| RF07 | Cancelar ordem | RF10 |
| RF08 | Validar ordens antes da transmissão | RF07 |
| RF09 | Ciclo de vida da ordem | RF11 |
| RF10 | Eventos de auditoria | RF15 |
| RF11 | Notificar eventos críticos | RF13 |
| RF12 | Administrador gerencia ativos e parâmetros | RF14 |
| RNF01 | Segurança | RNF01 a RNF08 |
| RNF02 | Integridade | RNF16, RNF23 |
| RNF03 | Auditabilidade | RNF15, RNF19 |
| RNF04 | Disponibilidade | RNF09 a RNF13, RNF17 |
| RNF05 | Desempenho | RNF18 |
| RNF06 | Confiabilidade | RNF11, RF08 |
| RNF07 | Manutenibilidade | RNF20 |
| RNF08 | Privacidade | RNF22, RN15 |

Requisitos extras da equipe: RF01 (cadastro de investidores), RF03 (perfis), RF12 (histórico), RF16 (consulta de auditoria), RF17 (modo seguro) e RF18 (analista de risco).

## Anexo A — Ciclo de vida da ordem

| Estado | Descrição | Transições permitidas |
|---|---|---|
| Criada | Ordem recebida e registrada com a chave de idempotência. | Validada, Rejeitada |
| Validada | Passou nas regras RN01 a RN07; valor ou quantidade reservados. | Enviada, Rejeitada |
| Enviada | Transmitida à corretora simulada, aguardando resposta. | Parcialmente executada, Executada, Rejeitada, Cancelada |
| Parcialmente executada | Parte da quantidade foi executada. | Executada, Cancelada (apenas o restante) |
| Executada | Toda a quantidade foi executada. Estado final. | — |
| Rejeitada | Recusada pelo sistema ou pela corretora. Reserva liberada. Estado final. | — |
| Cancelada | Cancelada pelo investidor. Reserva liberada. Estado final. | — |

Em caso de falha de integração após o esgotamento das retentativas, a ordem permanece pendente ou é rejeitada conforme a política do modo de indisponibilidade (RN14), sem perder a reserva de forma indevida. Estados finais não voltam a nenhum estado anterior (RN16).

## Anexo B — Casos de teste previstos

Cada caso será detalhado (passos e dados) na fase de implementação. RNF06, RNF07 e RNF20 são verificados por revisão de código, varredura de segredos e relatório de cobertura, sem caso de teste próprio.

| ID | Cenário verificado |
|---|---|
| TC-RF01 | Cadastrar investidor com dados válidos cria conta e carteira; dados inválidos são recusados. |
| TC-RF02 | Login com senha e código MFA correto concede acesso; código incorreto ou ausente nega. |
| TC-RF03 | Cada perfil acessa apenas as funções permitidas; acesso indevido é negado. |
| TC-RF04 | A cotação exibe preço, horário e variação simulada dentro do tempo previsto. |
| TC-RF05 | Consulta de carteira mostra ativos, quantidade, preço médio e valor estimado; o saldo é correto. |
| TC-RF06 | Envio de ordem de compra e de venda válidas cria a ordem no estado Criada. |
| TC-RF07 | Ordens com dados, saldo, posição, limite ou mercado inválidos são rejeitadas sem chegar à corretora. |
| TC-RF08 | Reenvio com a mesma chave devolve a ordem original; requisições simultâneas criam uma só ordem. |
| TC-RF09 | Confirmação, execução e rejeição da corretora simulada atualizam ordem, saldo e posição. |
| TC-RF10 | Cancelar ordem Enviada libera a reserva; cancelar ordem Executada é recusado. |
| TC-RF11 | Cada mudança de estado segue as transições do Anexo A e aparece na consulta de status. |
| TC-RF12 | Histórico filtra corretamente por período, ativo e status e mostra só ordens do próprio investidor. |
| TC-RF13 | Execução, rejeição, cancelamento e falha geram notificação ao investidor. |
| TC-RF14 | Administrador cria e altera ativos e limites com registro em auditoria; investidor não consegue. |
| TC-RF15 | Ações relevantes geram registro com data/hora, usuário, ação, resultado e ID de correlação. |
| TC-RF16 | Auditor consulta a trilha e não consegue alterá-la. |
| TC-RF17 | Com a corretora fora do ar, a ordem é enfileirada ou recusada conforme a política; ao voltar, o reprocessamento não duplica ordens. |
| TC-RF18 | Analista de risco ajusta limite e lista ordens rejeitadas com o motivo; investidor não consegue. |
| TC-RNF01 | Inspeção do banco e dos logs: nenhuma senha em texto puro. |
| TC-RNF02 | Login sem segundo fator é recusado para todos os perfis. |
| TC-RNF03 | Requisição de perfil sem permissão é negada no servidor. |
| TC-RNF04 | Payloads de SQL injection, XSS e entradas fora de formato, tamanho ou intervalo são rejeitados. |
| TC-RNF05 | Erro interno forçado retorna mensagem genérica com código de correlação, sem stack trace. |
| TC-RNF08 | Na arquitetura-alvo, acesso por HTTP é recusado e campos sensíveis são cifrados. |
| TC-RNF09 | Integração que excede o timeout é abortada. |
| TC-RNF10 | Falha repetida gera no máximo N tentativas, com espera crescente. |
| TC-RNF11 | Envio e cancelamento repetidos com a mesma chave geram um único efeito. |
| TC-RNF12 | Ordem enfileirada com o processador parado é consumida quando ele volta. |
| TC-RNF13 | Após queda simulada, mensagens pendentes são reprocessadas e nenhuma ordem se perde. |
| TC-RNF14 | Falha parcial no meio da operação não deixa saldo, ordem e log divergentes. |
| TC-RNF15 | Tentativa de alterar ou remover log de auditoria é bloqueada. |
| TC-RNF16 | A verificação do encadeamento de hash detecta qualquer registro adulterado. |
| TC-RNF17 | Falha da corretora simulada não corrompe ordens nem posições; o sistema degrada de forma controlada. |
| TC-RNF18 | Validação e aceite em até 500 ms (p95); consultas básicas em até 2 s. |
| TC-RNF19 | O ID de correlação de uma ordem reconstitui todo o fluxo nos logs. |
| TC-RNF21 | Duas instâncias em paralelo atendem requisições sem conflito de estado. |
| TC-RNF22 | Investidor não acessa dados de outro; perfil sem permissão é negado. |
| TC-RNF23 | Ordem sem investidor, ativo, tipo, quantidade ou preço válidos não é criada. |
| TC-RN01 | Compra com saldo abaixo de quantidade × preço + taxas é rejeitada; com saldo suficiente é aceita. |
| TC-RN02 | Venda acima da quantidade disponível é rejeitada; venda a descoberto não é permitida. |
| TC-RN03 | Ordem acima do limite por operação ou do limite diário é rejeitada. |
| TC-RN04 | Ordem fora do horário de negociação é rejeitada com o motivo “mercado fechado”. |
| TC-RN05 | Código de ativo fora do formato, quantidade zero, negativa, não inteira ou acima do máximo, e ativo inativo são rejeitados. |
| TC-RN06 | Ordem a preço limite fora da faixa é rejeitada; ordem a mercado sem cotação recente é rejeitada. |
| TC-RN07 | Cotação acima da idade máxima bloqueia ordem a mercado. |
| TC-RN08 | Mesma chave dentro da janela devolve a ordem original; após a janela, é tratada como nova. |
| TC-RN09 | Reserva é criada na validação, liberada na rejeição ou cancelamento e consumida na execução. |
| TC-RN10 | Cancelamento só é aceito em Enviada ou Parcialmente executada; na parcial, cancela apenas o restante. |
| TC-RN11 | Nenhum perfil consegue editar ou remover registro de auditoria. |
| TC-RN12 | Após 5 tentativas inválidas, a conta é bloqueada temporariamente. |
| TC-RN13 | Toda mudança de estado gera evento de auditoria; execução, rejeição, cancelamento e falha geram notificação. |
| TC-RN14 | No modo seguro, ordens são enfileiradas ou recusadas conforme a política; cancelamentos são reprocessados primeiro. |
| TC-RN15 | Investidor não acessa dados de outro; administrador não envia ordens em nome do investidor; auditor só lê. |
| TC-RN16 | Ordem em estado final (Executada, Rejeitada, Cancelada) não aceita nenhuma transição. |
| TC-RN17 | Resposta duplicada da corretora para a mesma ordem não gera segunda execução. |
| TC-RN18 | Com a corretora indisponível, a ordem permanece registrada e saldo e posição não mudam. |
| TC-RN19 | Perfil sem autorização administrativa não acessa funções de gestão. |
