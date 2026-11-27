# SentinelTrade — Roteiro de demonstração

Este roteiro mostra as principais funcionalidades na CLI, com cenários normais e de falha. Leva cerca de 20 minutos. **Tudo é simulado**: não há dinheiro, corretora, bolsa nem cotações reais.

Os números de menu citados abaixo são os da CLI atual.

## 0. Preparação (uma vez)

Na raiz do repositório, com o ambiente virtual ativo (veja o [README](../README.md#como-executar)):

```bash
python database/criar_banco.py --demo
```

O script cria `sentinel.db` com 5 ativos e 4 usuários de demonstração (investidor, administrador, analista de risco e auditor) e mostra **uma única vez** o e-mail, a senha e o segredo de MFA de cada um. Anote-os. A investidora de demonstração começa com R$ 100.000,00 de saldo, 1.000 PETR4 (preço médio R$ 35,00), limite de R$ 50.000,00 por operação e R$ 200.000,00 por dia.

Abra **dois terminais** na raiz do repositório. O pacote não é instalado, então cada terminal precisa de `src` no `PYTHONPATH`:

| Terminal | Linux / macOS | Windows (PowerShell) | Para quê |
|---|---|---|---|
| 1 | `export PYTHONPATH=src SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO=1`<br>`python -m sentinel` | `$env:PYTHONPATH="src"; $env:SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO="1"`<br>`python -m sentinel` | A aplicação (CLI e worker da fila em segundo plano). |
| 2 | `export PYTHONPATH=src`<br>`python -m sentinel.interface.autenticador_simulado` | `$env:PYTHONPATH="src"`<br>`python -m sentinel.interface.autenticador_simulado` | Faz o papel do app autenticador: pede o segredo de MFA (sem eco) e mostra o código atual. Rode de novo a cada login. |

> `SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO=1` existe só para demonstrar fora do horário de pregão (dias úteis, 10h às 17h de Brasília, RN04). Sem ela, vale o calendário real (última linha da tabela de rejeições, no cenário 2).

**Login:** no menu inicial, `1 - Entrar`, digite e-mail e senha (sem eco) e depois o código do terminal 2. O mesmo código não vale duas vezes (anti-replay): para entrar de novo com o **mesmo** usuário, espere o código seguinte (até 30 s).

---

## 1. Autenticação e perfis

| Passo | O que fazer | Resultado esperado | Regra |
|---|---|---|---|
| 1.1 | Entrar com a investidora e um código **errado** | "Credenciais inválidas ou acesso temporariamente bloqueado." | RF02 |
| 1.2 | Entrar com um e-mail que não existe | A mesma mensagem (não revela se o e-mail existe) | RNF05 |
| 1.3 | Entrar com a investidora corretamente | Menu do Investidor (8 opções, nenhuma administrativa) | RF03, RN15 |
| 1.4 | `0 - Encerrar sessão` e entrar como administrador, analista e auditor | Cada perfil vê só o seu menu | RF03 |
| 1.5 | (opcional) Errar a senha 5 vezes seguidas | A conta fica bloqueada por 15 minutos, mesmo com a senha certa | RN12 |

## 2. Investidor: fluxo normal

Entre como **investidora**.

| Passo | Menu | Entrada | Resultado esperado | Regra |
|---|---|---|---|---|
| 2.1 | `1` Saldo e carteira | — | Saldo R$ 100.000,00; PETR4 1.000 com preço médio e valor estimado | RF05 |
| 2.2 | `2` Cotações | — | 5 ativos com preço, variação e horário | RF04 |
| 2.3 | `3` Compra | `PETR4`, `100`, `L`, preço perto da cotação mostrada (ex.: `35,50`), `s` | "Ordem N registrada: Validada (aguardando transmissão)" | RF06, RF07, RN09 |
| 2.4 | `6` Acompanhar | o número da ordem | "Executada — executado 100 de 100" e a execução | RF09, RF11 |
| 2.5 | `1` Saldo e carteira | — | Saldo menor e 1.100 PETR4 | RF09 |
| 2.6 | `8` Notificações | — | "Ordem N executada (...)" | RF13, RN13 |
| 2.7 | `5` Histórico | filtros em branco; depois `EXECUTADA` | Só as ordens da própria investidora, com o filtro aplicado | RF12 |

**Rejeições na validação** (a ordem é gravada como REJEITADA e nada é reservado; menu `3` ou `4`):

| Entrada | Motivo exibido | Regra |
|---|---|---|
| Compra de `2000` PETR4 a `35,50` (R$ 71.000) | "A operação excede o limite de risco permitido." | RN03 |
| Venda de `1200` PETR4 (há 1.100) a `35,50` | "Quantidade insuficiente do ativo na carteira." | RN02 |
| Compra de `10` PETR4 a `50,00` | "Preço fora da faixa permitida." (±10% da cotação) | RN06 |
| Ativo `PETR` ou `'; DROP TABLE ordens;--` | "Código de ativo inválido" (a ordem nem é criada) | RN05, RNF04 |
| Quantidade `0` ou `10001` | "Informe um número inteiro entre 1 e 10000." | RN05 |
| **Mercado fechado:** reinicie sem `SENTINEL_DEMO_MERCADO_SEMPRE_ABERTO` fora do horário de pregão | "Mercado fechado." | RN04 |

## 3. Execução parcial e cancelamento

1. Entre como **administrador**, menu `9` Simulação da corretora, `P`, `PARCIAL`. Encerre a sessão.
2. Entre como **investidora**, compre `10` PETR4 a limite. Em `6` Acompanhar: "Parcialmente executada — executado 5 de 10".
3. Menu `7` Cancelar, número da ordem, `s`: "Pedido de cancelamento ... registrado".
4. Em `6` Acompanhar: "Cancelada — executado 5 de 10". Em `1`: "Saldo reservado em ordens: R$ 0,00" (só o restante foi devolvido, RN10, RN09).
5. Tente cancelar de novo a mesma ordem: "A ordem N já está cancelada." (idempotente). Tente cancelar uma ordem **executada**: "Esta operação não é permitida para o estado atual da ordem." (RF10).
6. Para demonstrar o cancelamento de uma ordem ainda aberta, use a política `SEM_EXECUCAO` (a ordem fica ENVIADA até ser cancelada). Ao final, volte a política para `TOTAL`.

## 4. Administrador e analista de risco

| Perfil | Menu | O que mostrar | Regra |
|---|---|---|---|
| Administrador | `4` Cadastrar ativo | `WEGE3`, `ACAO`, `42,00`: o ativo passa a ter cotação | RF14 |
| Administrador | `5` Habilitar/desabilitar | `PETR4`, `D`; a investidora tenta comprar: "Ativo indisponível para negociação." Depois `H` | RN05, RF14 |
| Administrador | `7` Definir limite | número da investidora (menu `2` mostra), novos valores, `s` | RN03, RF14 |
| Administrador | `1` Cadastrar usuário | o segredo de MFA aparece uma única vez; a senha nunca aparece | RF01 |
| Analista | `3` Ajustar limite | o mesmo fluxo; a alteração vai para a auditoria com o valor anterior e o novo | RF18 |
| Analista | `4` Ordens rejeitadas | as rejeições do cenário 2, cada uma com o motivo | RF18, UC16 |
| Auditor | `1` Consultar trilha | eventos de login, MFA, ordens, limites e ativos, com correlação | RF15, RF16 |
| Auditor | `2` Verificar integridade | "Trilha íntegra: N registros verificados." | RNF16 |

Repare que o menu do analista não tem cadastro de ativos nem de usuários, e que nenhum perfil além do investidor envia ordens (RN15, RN19). Os serviços também conferem a permissão: chamar uma operação sem permissão é negado e auditado.

## 5. Cenários de falha

### 5.1 Corretora fora do ar: modo de indisponibilidade segura (política ENFILEIRAR)

1. **Administrador**, `9`, `F` (derruba a bolsa simulada). Encerre a sessão.
2. **Investidora** compra `10` PETR4 a limite: a ordem é registrada e fica **Validada**, com o valor reservado.
3. Em instantes o worker esgota as 3 tentativas (esperas de 0,2 s e 0,4 s) e o sistema entra em **modo seguro**. Em `8` Notificações: "A corretora está indisponível. A ordem N continua registrada, com a reserva mantida, e será reenviada automaticamente." (RN13, RN18).
4. Nova compra: a ordem é aceita **com aviso** ("Aviso: A corretora está indisponível no momento...") (RN14, RF17).
5. **Analista**, `5`: "Modo: SEGURO (política: ENFILEIRAR). Fila: 2 pendente(s)...". A carteira e as ordens não mudaram (RN18).
6. **Administrador**, `9`, `R` (restabelece). Em até 5 s a verificação de saúde da bolsa responde, o sistema volta a **NORMAL** e a fila é reprocessada, cancelamentos primeiro. Em `6` Acompanhar, as duas ordens aparecem **Executadas**, uma vez cada (RF17, RN17).

### 5.2 Recuperação depois de reiniciar (fila persistida)

1. Repita os passos 1 e 2 de 5.1 (bolsa fora, ordem registrada).
2. Saia do programa (`0` e `0`, ou Ctrl+C) **sem** restabelecer a bolsa.
3. Inicie de novo `python -m sentinel` (com a mesma variável de demonstração). A bolsa simulada recomeça no ar, a recuperação da fila roda na inicialização, a verificação de saúde tira o sistema do modo seguro e a ordem pendente é transmitida e executada. Nenhuma ordem se perde (RNF13). O log técnico (`sentinel.log`) registra a recuperação.

### 5.3 Política RECUSAR

1. Saia e inicie com `SENTINEL_POLITICA_MODO_SEGURO=RECUSAR` (mais a variável de demonstração).
2. **Administrador**, `8`, `A` (liga o modo seguro manualmente).
3. **Investidora** tenta comprar: "A corretora está indisponível no momento e novas ordens estão temporariamente suspensas. Nenhum valor foi reservado." Nenhuma ordem é criada (RN14).
4. **Administrador**, `8`, `D` desliga o modo seguro.

### 5.4 Timeout da corretora

Inicie com `SENTINEL_BOLSA_LATENCIA_SEGUNDOS=5` (maior que o tempo limite padrão de 3 s). Cada tentativa de transmissão é abandonada em 3 s; depois de 3 tentativas o sistema entra em modo seguro, como em 5.1. O log mostra `codigo=TIMEOUT_INTEGRACAO` (RNF09, RNF10). Como a verificação de saúde também esbarra na latência, o sistema só sai do modo seguro quando a aplicação é reiniciada sem a variável. Para outros valores: `SENTINEL_TIMEOUT_INTEGRACAO_SEGUNDOS`, `SENTINEL_MAX_TENTATIVAS` e `SENTINEL_ESPERA_INICIAL_SEGUNDOS` (lista completa no `.env.example`).

### 5.5 Provedor de cotações fora do ar

Inicie com `SENTINEL_COTACOES_TAXA_FALHA=1`. Em `2` Cotações (a tela demora uns 3 s, por causa das retentativas), cada ativo aparece com "(provedor indisponível: última cotação conhecida)": a consulta continua funcionando com o último dado gravado (RNF17). Ordens a mercado passam a ser rejeitadas por "Cotação desatualizada" (RN07).

### 5.6 Erro inesperado e entradas maliciosas

Qualquer erro interno aparece como "Não foi possível concluir a operação. Código para o suporte: ...", sem stack trace nem SQL; o detalhe fica só no `sentinel.log` (RNF05). Textos como `' OR '1'='1` nos campos de e-mail, ativo ou correlação são recusados ou tratados como texto comum (consultas parametrizadas, RNF04).

---

## 6. Os mesmos cenários nos testes automatizados

```bash
python -m pytest                                                     # suíte completa
python -m pytest tests/integracao/test_timeout_retentativa.py -v     # timeout, retentativa, timeout ambíguo
python -m pytest tests/integracao/test_fila_recuperacao_modo_seguro.py -v  # fila, reinício, modo seguro
python -m pytest tests/integracao/test_cli_investidor.py tests/integracao/test_cli_admin_analista.py -v  # CLI por perfil
```

A correspondência entre requisito, classe e teste está na [matriz de rastreabilidade](requisitos/matriz-rastreabilidade.md).
