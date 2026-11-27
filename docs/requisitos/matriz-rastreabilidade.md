# SentinelTrade — Matriz de Rastreabilidade

Versão 3.0 · 22/11/2026 · Parte da [documentação de requisitos](requisitos.md).

Liga cada requisito e regra de negócio ao caso de uso, às classes que o implementam e aos testes que o verificam. Caminhos relativos a `src/sentinel/` (código) e a `tests/` (testes). Os testes seguem os casos do Anexo B (`test_tc_<id>_...`); a coluna cita o arquivo e, quando útil, o teste.

**Situação:**
- **Implementado**: o código cumpre o requisito e há teste automatizado que o verifica.
- **Simulado**: implementado e testado sobre um componente simulado (bolsa, provedor de cotações, notificador ou fila em tabela), como prevê a RT01.
- **Parcial**: parte do requisito está implementada; a observação diz o que falta.
- **Apenas especificado**: vale para a arquitetura-alvo e não foi implementado nesta versão acadêmica.

## Requisitos funcionais

| Requisito | Caso de uso | Classes e arquivos | Testes | Situação |
|---|---|---|---|---|
| RF01 — Cadastrar investidores | UC15 | `servicos/auth_service.py` (`AuthService.cadastrar_usuario`: usuário, MFA e conta), `interface/cli.py` (Administrador › Cadastrar usuário) | `integracao/test_auth_service.py`, `integracao/test_repositorio_usuario.py`, `integracao/test_cli_admin_analista.py::test_admin_cadastra_investidor_e_ve_o_segredo_uma_vez` | Implementado |
| RF02 — Autenticação com MFA | UC01 | `servicos/auth_service.py`, `seguranca/senha.py`, `seguranca/mfa.py`, `interface/cli.py` (login) | `integracao/test_auth_service.py`, `unitarios/test_mfa.py`, `unitarios/test_senha.py`, `integracao/test_cli.py` | Implementado |
| RF03 — Acesso por perfil | UC01, UC13–UC17 | `dominio/usuario.py` (`Perfil`, `Permissao`), `seguranca/controle_acesso.py`, `AuthService.autorizar`, menus por perfil em `interface/cli.py` | `unitarios/test_usuario.py`, `unitarios/test_controle_acesso.py`, `integracao/test_cli_admin_analista.py::test_tc_rf03_...`, `integracao/test_cli_investidor.py::test_menu_do_investidor_...` | Implementado |
| RF04 — Consultar cotações | UC04, UC18 | `integracoes/cotacao_provider.py` (`CotacaoProvider`, `ProvedorCotacoesSimulado`), `servicos/cotacao_service.py`, `repositorios/cotacao_repositorio.py` | `unitarios/test_cotacao_provider.py`, `integracao/test_cli_investidor.py::test_tc_rf04_...`, `integracao/test_timeout_retentativa.py::test_cotacao_com_timeout_e_retentativa` | Simulado |
| RF05 — Saldo, carteira e posição | UC02, UC03 | `servicos/carteira_service.py` (`CarteiraService.resumo`) | `integracao/test_cli_investidor.py::test_tc_rf05_saldo_e_carteira` | Implementado |
| RF06 — Ordens de compra e venda | UC05, UC06 | `dominio/ordem.py`, `servicos/ordem_service.py`, `servicos/modo_seguro_service.py` (`EnvioOrdemService`), `interface/cli.py` | `unitarios/test_ordem.py`, `unitarios/test_ordem_service.py`, `integracao/test_cli_investidor.py::test_tc_rf06_...` | Implementado |
| RF07 — Validar antes da transmissão | UC07, UC08 | `servicos/validador_ordem.py`, `servicos/risco_service.py`, `servicos/calendario_pregao.py` | `unitarios/test_validador_ordem.py`, `unitarios/test_ordem_service.py` | Implementado |
| RF08 — Impedir ordens duplicadas | UC05, UC06, UC10 | UNIQUE em `database/schema.sql`, `OrdemService._tratar_reenvio`, `FilaRepositorio` (UNIQUE ordem+tipo) | `unitarios/test_ordem_service.py`, `test_banco.py`, `integracao/test_repositorio_ordem.py` | Implementado |
| RF09 — Transmitir à corretora e processar a resposta | UC09, UC19 | `integracoes/bolsa_gateway.py`, `infra/worker_fila.py` (`WorkerFila`), `servicos/execucao_ordem_service.py` | `unitarios/test_bolsa_gateway.py`, `integracao/test_execucao_ordem.py`, `integracao/test_fila_recuperacao_modo_seguro.py` | Simulado |
| RF10 — Cancelar ordem | UC10 | `ExecucaoOrdemService.solicitar_cancelamento` e `aplicar_resposta`, `WorkerFila` | `integracao/test_execucao_ordem.py::test_tc_rf10_...`, `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rf10_...`, `integracao/test_cli_investidor.py::test_tc_rf10_...` | Implementado |
| RF11 — Ciclo de vida e status | UC11 | `dominio/status_ordem.py`, `OrdemRepositorio.atualizar_status`, `CarteiraService.detalhar_ordem` | `unitarios/test_status_ordem.py`, `integracao/test_repositorio_ordem.py`, `integracao/test_cli_investidor.py` | Implementado |
| RF12 — Histórico com filtros | UC12 | `CarteiraService.historico` (status, ativo e período) | `integracao/test_cli_investidor.py::test_tc_rf12_historico_com_filtros` | Implementado |
| RF13 — Notificar eventos críticos | UC21 | `servicos/notificacao_service.py`, `integracoes/notificador.py` (`NotificadorSimulado`) | `integracao/test_notificacao_service.py` | Simulado |
| RF14 — Gerenciar ativos, limites e parâmetros | UC13, UC14 | `servicos/administracao_service.py`, `ModoSeguroService.definir_pelo_administrador` | `integracao/test_administracao_service.py`, `integracao/test_cli_admin_analista.py` | Implementado |
| RF15 — Auditar eventos | UC20 | `servicos/auditoria_service.py`, `dominio/auditoria.py`, gatilhos em `database/schema.sql` | `integracao/test_auditoria_service.py`, `integracao/test_auditoria_imutavel.py` | Implementado |
| RF16 — Consultar auditoria | UC17 | `AuditoriaService.consultar`, `servicos/verificador_auditoria.py`, menu do Auditor | `integracao/test_auditoria_service.py`, `integracao/test_cli_admin_analista.py::test_auditor_...` | Implementado |
| RF17 — Modo de indisponibilidade segura | UC22, UC09 | `servicos/modo_seguro_service.py`, `infra/worker_fila.py`, `repositorios/estado_sistema_repositorio.py` | `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rf17_...`, `integracao/test_cli_investidor.py::test_tc_rf17_...` | Simulado |
| RF18 — Analista de risco | UC14, UC16 | `AnalistaRisco` em `dominio/usuario.py`, `AdministracaoService.definir_limite` e `ordens_rejeitadas` | `integracao/test_perfil_analista.py`, `integracao/test_administracao_service.py::test_tc_rf18_...`, `integracao/test_cli_admin_analista.py` | Implementado |

## Requisitos não funcionais

| Requisito | Classes e arquivos | Testes | Situação |
|---|---|---|---|
| RNF01 — Senha com hash e salt | `seguranca/senha.py` (scrypt) | `unitarios/test_senha.py`, `integracao/test_auth_service.py` | Implementado |
| RNF02 — MFA para todos os perfis | `seguranca/mfa.py`, `AuthService.validar_mfa` | `unitarios/test_mfa.py`, `integracao/test_cli.py::test_tc_rnf02_...` | Implementado |
| RNF03 — RBAC no servidor | `seguranca/controle_acesso.py`, checagem nos serviços | `unitarios/test_controle_acesso.py`, `integracao/test_administracao_service.py::test_tc_rn19_...` | Implementado |
| RNF04 — Validação de entradas e SQL parametrizado | `dominio/validacao.py`, repositórios, leitura na borda em `interface/cli.py` | `integracao/test_entradas_maliciosas.py`, `integracao/test_cli_investidor.py::test_tc_rnf04_...` | Implementado |
| RNF05 — Exceções sem detalhe técnico | `dominio/excecoes.py` (`mensagem_usuario`), `CLI._executar_comando` | `integracao/test_cli.py::test_tc_rnf05_...` | Implementado |
| RNF06 — Encapsulamento | atributos privados e properties em `dominio/` e `integracoes/` | Revisão de código | Implementado |
| RNF07 — Sem segredos no repositório | `.gitignore`, `.env.example` (só nomes), senhas de demonstração geradas em `database/criar_banco.py` | `integracao/test_criar_banco.py`; bandit em `docs/evidencias/bandit.txt` | Implementado |
| RNF08 — TLS e criptografia em repouso | — (o segredo de MFA fica em texto no SQLite local) | — | Apenas especificado |
| RNF09 — Timeout nas integrações | `infra/timeout.py`, `infra/retentativa.py` (`chamar_integracao`) | `unitarios/test_timeout.py`, `integracao/test_timeout_retentativa.py` | Implementado |
| RNF10 — Retentativa com espera crescente | `infra/retentativa.py` (`PoliticaRetentativa`), reagendamento em `WorkerFila` | `unitarios/test_retentativa.py`, `integracao/test_timeout_retentativa.py::test_tc_rnf10_...` | Implementado |
| RNF11 — Idempotência no envio e no cancelamento | UNIQUE (investidor, chave), UNIQUE (ordem, tipo) na fila, bolsa idempotente pelo id da ordem | `unitarios/test_ordem_service.py`, `integracao/test_execucao_ordem.py::test_tc_rf10_...` | Implementado |
| RNF12 — Processamento assíncrono por fila | tabela `fila_ordens`, `FilaRepositorio`, `WorkerFila`, `WorkerEmSegundoPlano` | `integracao/test_repositorio_fila.py`, `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rnf12_...` | Simulado (fila em tabela) |
| RNF13 — Recuperação ao reiniciar | `infra/recuperacao.py` (`recuperar_fila`), chamada em `python -m sentinel` | `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rnf13_...`, `...test_reinicio_com_banco_em_arquivo_...` | Implementado |
| RNF14 — Consistência transacional | `infra/banco.py` (`transacao`), worker aplica resposta e conclui o item numa transação, notificação gravada na transação | `test_banco.py`, `unitarios/test_ordem_service.py`, `integracao/test_notificacao_service.py::test_tc_rnf14_...` | Implementado |
| RNF15 — Logs de auditoria imutáveis | gatilhos `auditoria_sem_update` e `auditoria_sem_delete` | `integracao/test_auditoria_imutavel.py`, `test_banco.py` | Implementado |
| RNF16 — Integridade por hash encadeado | `dominio/integridade_auditoria.py`, `VerificadorAuditoria` | `integracao/test_auditoria_imutavel.py`, `unitarios/test_integridade_auditoria.py`, `integracao/test_cli_admin_analista.py::test_auditor_detecta_adulteracao` | Implementado |
| RNF17 — Degradação controlada | modo seguro e verificação de saúde da bolsa; cotação gravada quando o provedor cai | `integracao/test_fila_recuperacao_modo_seguro.py`, `integracao/test_cli_investidor.py::test_provedor_de_cotacoes_fora_...` | Simulado |
| RNF18 — Desempenho (500 ms p95) | — | Sem teste de carga | Apenas especificado |
| RNF19 — ID de correlação na cadeia | correlação da criação gravada em `reservas` e reaproveitada pelo worker | `integracao/test_execucao_ordem.py::test_tc_rnf19_...` | Parcial: criação, validação, envio e execução compartilham o ID; o registro da notificação usa um ID próprio (com o número da notificação) |
| RNF20 — Manutenibilidade e cobertura | camadas em pacotes, CI no GitHub Actions | suíte pytest; cobertura medida em `docs/evidencias/cobertura.txt` | Implementado |
| RNF21 — Componentes sem estado | estado de ordens, fila e modo no banco; workers em paralelo | `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rnf21_...` | Parcial: as sessões de login ficam na memória do processo (`AuthService`), então duas instâncias de interface não compartilham sessão |
| RNF22 — Privacidade dos dados do investidor | `CarteiraService`, `NotificacaoService.listar`, dono checado em `ExecucaoOrdemService` | `integracao/test_notificacao_service.py::test_tc_rnf22_...`, `integracao/test_cli_investidor.py::test_tc_rn15_...` | Implementado |
| RNF23 — Integridade da ordem | `dominio/ordem.py`, `dominio/validacao.py`, `OrdemBolsa` | `unitarios/test_ordem.py`, `unitarios/test_validador_ordem.py` | Implementado |

## Regras de negócio

| Regra | Classes e arquivos | Testes | Situação |
|---|---|---|---|
| RN01 — Saldo para compra | `Conta.reservar`, `ValidadorOrdem` | `unitarios/test_conta.py`, `unitarios/test_validador_ordem.py` | Implementado (taxas de corretagem valem zero nesta versão) |
| RN02 — Posição para venda | `Posicao.reservar`, `ValidadorOrdem` | `unitarios/test_posicao.py`, `unitarios/test_validador_ordem.py` | Implementado |
| RN03 — Limites por operação e diário | `LimiteRisco`, `RiscoService`, `OrdensSQLite.acumulado_do_dia` (`infra/adaptadores.py`) | `unitarios/test_limite_risco.py`, `integracao/test_execucao_ordem.py::test_acumulado_do_dia_...` | Implementado |
| RN04 — Mercado aberto | `servicos/calendario_pregao.py` | `unitarios/test_calendario_pregao.py`, `integracao/test_cli_investidor.py::test_tc_rn04_...` | Implementado |
| RN05 — Formato do ativo, quantidade e ativo habilitado | `dominio/ordem.py`, `dominio/validacao.py`, `AdministracaoService.alterar_habilitacao` | `unitarios/test_ordem.py`, `unitarios/test_ordem_quantidade.py`, `integracao/test_administracao_service.py::test_desabilitar_ativo_...` | Implementado |
| RN06 — Faixa de preço | `ValidadorOrdem` (±10%) | `unitarios/test_validador_ordem.py` | Implementado |
| RN07 — Idade máxima da cotação | `ValidadorOrdem` (10 s), cotação atualizada antes do envio na CLI | `unitarios/test_validador_ordem.py` | Implementado |
| RN08 — Chave de idempotência | UNIQUE (investidor, chave), `OrdemService` | `unitarios/test_ordem_service.py`, `integracao/test_repositorio_ordem.py` | Parcial: a chave não expira (a janela de 24 h não foi implementada) |
| RN09 — Reserva, liberação e consumo | `Conta`, `Posicao`, tabela `reservas` e `ReservaRepositorio`, `ExecucaoOrdemService` | `integracao/test_execucao_ordem.py`, `unitarios/test_conta.py`, `unitarios/test_posicao.py` | Implementado |
| RN10 — Cancelar só em Enviada ou Parcial | `dominio/status_ordem.py`, `ExecucaoOrdemService.solicitar_cancelamento` | `unitarios/test_status_ordem.py`, `integracao/test_execucao_ordem.py::test_tc_rn10_...`, `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rn10_...` | Implementado |
| RN11 — Auditoria somente de inclusão | gatilhos no SQLite, `AuditoriaRepositorio` sem UPDATE e DELETE | `integracao/test_auditoria_imutavel.py` | Implementado |
| RN12 — Bloqueio após 5 tentativas | `Usuario.registrar_falha_login`, `AuthService` | `unitarios/test_usuario.py`, `integracao/test_auth_service.py`, `integracao/test_cli.py::test_tc_rn12_...` | Implementado |
| RN13 — Auditoria e notificação por mudança de estado | `OrdemService`, `ExecucaoOrdemService`, `NotificacaoService` | `integracao/test_execucao_ordem.py`, `integracao/test_notificacao_service.py::test_tc_rn13_...` | Implementado |
| RN14 — Modo seguro: enfileirar ou recusar; cancelamentos primeiro | `ModoSeguroService`, `EnvioOrdemService`, `FilaRepositorio.reservar_proximo` | `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rn14_...` e `test_cancelamento_pedido_em_modo_seguro_...` | Simulado |
| RN15 — Cada perfil só no que lhe cabe | `controle_acesso.py`, serviços, `CarteiraService` | `unitarios/test_controle_acesso.py`, `integracao/test_cli_investidor.py::test_tc_rn15_...`, `integracao/test_execucao_ordem.py::test_tc_rn15_...` | Implementado |
| RN16 — Estados finais sem saída | `dominio/status_ordem.py` | `unitarios/test_status_ordem.py::test_tc_rf11_estados_finais_nao_tem_saida`, `unitarios/test_validador_ordem.py` | Implementado |
| RN17 — Não processar duas vezes | bolsa idempotente, liquidação da diferença em `ExecucaoOrdemService._aplicar` | `integracao/test_execucao_ordem.py::test_tc_rn17_...`, `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rn17_...`, `integracao/test_timeout_retentativa.py::test_timeout_ambiguo_...` | Simulado |
| RN18 — Falha da corretora não apaga ordem nem mexe na carteira | `WorkerFila._tratar_indisponibilidade` | `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rf17_...`, `integracao/test_timeout_retentativa.py::test_tc_rnf09_...` | Simulado |
| RN19 — Acesso administrativo restrito | `Permissao` por perfil, `AdministracaoService` | `integracao/test_administracao_service.py::test_tc_rn19_...`, `integracao/test_fila_recuperacao_modo_seguro.py::test_tc_rn19_...` | Implementado |

## Restrições técnicas

| Restrição | Onde é atendida | Situação |
|---|---|---|
| RT01 — Bolsa e cotações simuladas | `integracoes/` (simulações com latência e falha configuráveis) | Simulado |
| RT02 — Repositório com README, `.gitignore`, `.env.example` e `docs/` | raiz do repositório | Implementado |
| RT03 — Nada de segredos versionados | `.gitignore`, `.env.example` sem valores, senhas de demonstração geradas em tempo de execução | Implementado |
| RT04 — Processamento assíncrono por fila | `fila_ordens`, `WorkerFila`, `WorkerEmSegundoPlano` | Simulado |
| RT05 — Transações ACID | `infra/banco.py` (`BEGIN IMMEDIATE`), SQLite | Implementado |
| RT06 — Timeout, retentativa e tratamento de erro nas integrações | `infra/timeout.py`, `infra/retentativa.py`, worker, `CotacaoService`, `NotificacaoService` | Implementado |
| RT07 — Até 3 integrantes | README | Implementado |
| RT08 — Linguagem e tecnologias | Python 3.11+; SQLite no lugar de PostgreSQL, fila em tabela no lugar de RabbitMQ; sem contêineres (ver `requisitos.md`) | Implementado (Docker não adotado) |

## Observações

- A execução e o cancelamento de ordens (`servicos/execucao_ordem_service.py`) foram implementados junto com o worker da fila, porque o worker depende deles e ainda não existiam no núcleo de ordens.
- O cancelamento de uma ordem VALIDADA (aguardando na fila) segue o Anexo A: não é permitido. A decisão de mudar isso continua pendente (comentário em `dominio/status_ordem.py`).
- O diagrama de classes está em [`docs/diagramas/diagrama-classes.md`](../diagramas/diagrama-classes.md) e o entidade-relacionamento em [`docs/diagramas/diagrama-entidade-relacionamento.md`](../diagramas/diagrama-entidade-relacionamento.md).
