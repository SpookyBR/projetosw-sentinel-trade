# Diagrama entidade-relacionamento (ER)

Modelo relacional do SentinelTrade em SQLite, conforme `database/schema.sql`. O diagrama abaixo usa Mermaid
e é desenhado automaticamente pelo GitHub. Valores monetários ficam em centavos (INTEGER) e datas em texto
ISO-8601 em UTC. Todos os dados são simulados.

```mermaid
erDiagram
    usuarios ||--o| mfa_segredos : "tem segundo fator"
    usuarios ||--o| contas : "investidor possui"
    usuarios ||--o| limites_risco : "investidor tem"
    usuarios ||--o{ posicoes : "investidor mantem"
    ativos ||--o{ posicoes : "e mantido em"
    usuarios ||--o{ ordens : "investidor envia"
    ativos ||--o{ ordens : "e negociado em"
    ativos ||--o{ cotacoes : "recebe"
    ordens ||--o{ execucoes : "gera"
    ordens ||--o{ fila_ordens : "aguarda na fila"
    ordens ||--o| reservas : "reserva de"
    usuarios ||--o{ notificacoes : "recebe"

    usuarios {
        INTEGER id PK
        TEXT nome
        TEXT email UK "sem diferenciar maiusculas"
        TEXT hash_senha "scrypt com sal"
        TEXT perfil "INVESTIDOR, ADMINISTRADOR, ANALISTA_RISCO ou AUDITOR"
        INTEGER tentativas_falhas
        TEXT bloqueado_ate
        TEXT criado_em
    }
    mfa_segredos {
        INTEGER usuario_id PK, FK
        TEXT segredo
        INTEGER ultimo_passo_usado "anti-replay do TOTP"
    }
    contas {
        INTEGER investidor_id PK, FK
        INTEGER saldo_disponivel_centavos
        INTEGER saldo_reservado_centavos
    }
    limites_risco {
        INTEGER investidor_id PK, FK
        INTEGER max_por_operacao_centavos
        INTEGER max_diario_centavos
    }
    ativos {
        TEXT ticker PK "ex.: PETR4"
        TEXT tipo "ACAO, ETF ou FII"
        INTEGER habilitado
    }
    posicoes {
        INTEGER investidor_id PK, FK
        TEXT ticker PK, FK
        INTEGER quantidade_disponivel
        INTEGER quantidade_reservada
        INTEGER preco_medio_centavos
    }
    cotacoes {
        INTEGER id PK
        TEXT ticker FK
        INTEGER preco_centavos
        TEXT cotado_em
    }
    ordens {
        INTEGER id PK
        INTEGER investidor_id FK
        TEXT ticker FK
        TEXT lado "COMPRA ou VENDA"
        TEXT tipo "LIMITE ou MERCADO"
        INTEGER quantidade
        INTEGER quantidade_executada
        INTEGER preco_centavos "vazio em ordem a mercado"
        TEXT status "ciclo de vida da ordem"
        TEXT chave_idempotencia "UNIQUE com investidor_id"
        TEXT criada_em
        TEXT atualizada_em
    }
    execucoes {
        INTEGER id PK
        INTEGER ordem_id FK
        INTEGER quantidade
        INTEGER preco_centavos
        TEXT executada_em
    }
    fila_ordens {
        INTEGER id PK
        INTEGER ordem_id FK "UNIQUE com tipo"
        TEXT tipo "ENVIO ou CANCELAMENTO"
        TEXT estado "PENDENTE, PROCESSANDO ou CONCLUIDA"
        INTEGER tentativas
        TEXT proxima_tentativa_em
        TEXT criada_em
    }
    reservas {
        INTEGER ordem_id PK, FK
        TEXT tipo "SALDO ou QUANTIDADE"
        INTEGER valor_reservado
        INTEGER valor_consumido
        INTEGER valor_liberado
        TEXT correlacao_id "da criacao da ordem"
    }
    notificacoes {
        INTEGER id PK
        INTEGER usuario_id FK
        TEXT tipo
        TEXT mensagem
        TEXT criada_em
        TEXT enviada_em
    }
    auditoria {
        INTEGER id PK
        TEXT ocorrido_em
        INTEGER usuario_id "sem FK, de proposito"
        TEXT acao
        TEXT resultado
        TEXT correlacao_id
        TEXT detalhe
        TEXT hash_anterior
        TEXT hash_registro
    }
    estado_sistema {
        INTEGER id PK "sempre 1"
        TEXT modo "NORMAL ou SEGURO"
        TEXT atualizado_em
    }
```

## Como ler

- **Perfis** ficam em `usuarios.perfil`. Só investidores têm conta, limite de risco, posições e ordens.
- **Saldo e posição têm parte reservada** (`saldo_reservado_centavos`, `quantidade_reservada`): o valor de uma
  ordem validada sai do disponível e fica reservado até a execução ou a devolução (RN09).
- **Duplicidade de ordem (RN08):** a restrição `UNIQUE (investidor_id, chave_idempotencia)` em `ordens` é a
  garantia final de que a mesma ordem não é criada duas vezes.
- **Fila:** `UNIQUE (ordem_id, tipo)` impede enfileirar duas vezes o mesmo trabalho.
- **Reserva por ordem (RN09):** `reservas` guarda quanto cada ordem validada reservou, quanto as execuções já
  consumiram e quanto foi devolvido. É o que permite liquidar e cancelar com exatidão, inclusive a compra a
  mercado (cujo preço de referência não fica em `ordens`), e guarda o ID de correlação da criação (RNF19).
- **`auditoria` e `estado_sistema` não têm chave estrangeira.** O registro de auditoria precisa existir mesmo
  para eventos sem usuário (tentativa de login de e-mail desconhecido, ações do sistema).
- **A auditoria é somente de inclusão:** gatilhos do banco bloqueiam `UPDATE` e `DELETE`, e cada registro guarda
  o hash do anterior (`hash_anterior`) e o próprio (`hash_registro`), formando uma cadeia que pode ser verificada.

## Restrições de integridade (resumo)

| Tabela | Restrições principais |
|---|---|
| `usuarios` | e-mail único; perfil limitado à lista; tentativas não negativas |
| `contas` | saldos disponível e reservado nunca negativos |
| `ativos` | ticker no padrão de 4 letras e 1 ou 2 números; tipo limitado à lista |
| `posicoes` | quantidades nunca negativas (impede venda a descoberto) |
| `limites_risco` | limite por operação positivo; limite diário maior ou igual ao por operação |
| `ordens` | quantidade positiva; executada entre 0 e a quantidade; preço obrigatório em ordem a limite e proibido em ordem a mercado; status limitado ao ciclo de vida |
| `execucoes`, `cotacoes` | quantidade e preço positivos |
| `reservas` | valor reservado positivo; consumido + liberado nunca passa do reservado |
