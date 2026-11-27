# SentinelTrade — Regras de Negócio

Versão 2.0 · 11/11/2026 · Parte da [documentação de requisitos](requisitos.md). Operações e dados **simulados**.

As regras RN01 a RN19 definem as condições para uma operação de trade ser válida e segura. Valores marcados como “referência” são parâmetros configuráveis. A coluna **Origem** indica se a regra consta do mínimo pedido pelo professor ou foi acrescentada pela equipe.

| ID | Regra | Origem | Requisitos | Teste previsto |
|---|---|---|---|---|
| RN01 | Uma ordem de compra só é aceita se o saldo disponível for maior ou igual a quantidade × preço + taxas. | Professor | RF07 | TC-RN01 |
| RN02 | Uma ordem de venda só é aceita se a quantidade disponível do ativo na carteira for suficiente. Venda a descoberto não é permitida. | Professor | RF07 | TC-RN02 |
| RN03 | Cada ordem deve respeitar o limite de risco por operação, e o total do dia deve respeitar o limite diário do investidor, definidos pelo administrador ou pelo analista de risco. | Equipe | RF07, RF14, RF18 | TC-RN03 |
| RN04 | Ordens só podem ser enviadas com o mercado aberto, dentro do horário de negociação configurado (referência: dias úteis, 10h às 17h, horário de Brasília). Fora do horário, a ordem é rejeitada. | Equipe | RF07 | TC-RN04 |
| RN05 | O código do ativo deve obedecer ao formato `^[A-Z]{4}[0-9]{1,2}$`; a quantidade deve ser um inteiro positivo, até o máximo por ordem configurado (referência: 10.000); o preço deve ser positivo; e o ativo deve estar ativo para negociação. | Equipe | RF07 | TC-RN05 |
| RN06 | Ordens a preço limite devem estar dentro de uma faixa em relação ao último preço (referência: ±10%). Ordens a mercado exigem cotação recente. | Equipe | RF07 | TC-RN06 |
| RN07 | Cotação com idade acima de um limite (referência: 10 s) é considerada obsoleta e bloqueia ordens a mercado. | Equipe | RF07 | TC-RN07 |
| RN08 | Toda ordem carrega uma chave de idempotência única por usuário. Repetir a chave dentro da janela de validade (referência: 24 h) devolve a ordem original, sem criar outra. | Equipe | RF08 | TC-RN08 |
| RN09 | Ao validar uma ordem, o valor (compra) ou a quantidade (venda) é reservado. A reserva é liberada em caso de rejeição ou cancelamento, e consumida na execução. | Equipe | RF07, RF10 | TC-RN09 |
| RN10 | Só é possível cancelar ordens nos estados Enviada ou Parcialmente executada. Na parcial, cancela-se apenas a quantidade restante. | Equipe | RF10 | TC-RN10 |
| RN11 | O registro de auditoria é somente de inclusão (append-only) e não pode ser editado nem removido por nenhum perfil. | Equipe | RF15 | TC-RN11 |
| RN12 | Após um número de tentativas de login inválidas (referência: 5), a conta é bloqueada temporariamente (referência: 15 minutos). | Equipe | RF02 | TC-RN12 |
| RN13 | Toda mudança de estado da ordem gera evento de auditoria e, quando for execução, rejeição, cancelamento ou falha, gera notificação ao investidor. | Professor | RF11, RF13, RF15 | TC-RN13 |
| RN14 | No modo de indisponibilidade segura, novas ordens são enfileiradas com aviso ao investidor ou recusadas, conforme a política configurada. Cancelamentos têm prioridade no reprocessamento. | Equipe | RF17 | TC-RN14 |
| RN15 | Um investidor só acessa seus próprios dados. O administrador não envia ordens em nome do investidor. O auditor tem acesso somente leitura à trilha de auditoria. | Professor | RF03 | TC-RN15 |
| RN16 | Uma ordem executada, rejeitada ou cancelada (estados finais) não pode retornar a nenhum estado anterior, inclusive ao inicial. | Professor | RF11 | TC-RN16 |
| RN17 | A mesma ordem não pode ser processada ou executada duas vezes, inclusive quando a corretora responder em duplicidade; respostas repetidas são ignoradas. | Professor | RF08, RF09 | TC-RN17 |
| RN18 | Uma indisponibilidade da corretora simulada não pode apagar a ordem nem alterar indevidamente a carteira. | Professor | RF17 | TC-RN18 |
| RN19 | O acesso administrativo é restrito a usuários com perfil autorizado (Administrador; limites também ao Analista de Risco). | Professor | RF03, RF14 | TC-RN19 |

## Estados da ordem (resumo)

`Criada` → `Validada` → `Enviada` → `Parcialmente executada` → `Executada`; a ordem pode ir a `Rejeitada` (de Criada, Validada ou Enviada) e a `Cancelada` (de Enviada ou Parcialmente executada). `Executada`, `Rejeitada` e `Cancelada` são finais (RN16). Detalhes no Anexo A de [`requisitos.md`](requisitos.md).
