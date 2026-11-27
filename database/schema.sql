-- SentinelTrade: esquema relacional (SQLite).
-- Valores monetários em centavos (INTEGER). Datas e horas em texto ISO-8601, em UTC.
-- Pode ser executado mais de uma vez sem erro (IF NOT EXISTS).
-- As restrições (CHECK, UNIQUE, chaves estrangeiras e gatilhos) são a segunda linha de defesa:
-- mesmo que o código erre, o banco recusa dados inválidos.

CREATE TABLE IF NOT EXISTS usuarios (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  nome              TEXT    NOT NULL CHECK (length(nome) BETWEEN 1 AND 100),
  email             TEXT    NOT NULL UNIQUE COLLATE NOCASE CHECK (length(email) <= 254),
  hash_senha        TEXT    NOT NULL,
  perfil            TEXT    NOT NULL CHECK (perfil IN ('INVESTIDOR', 'ADMINISTRADOR', 'ANALISTA_RISCO', 'AUDITOR')),
  tentativas_falhas INTEGER NOT NULL DEFAULT 0 CHECK (tentativas_falhas >= 0),
  bloqueado_ate     TEXT,
  criado_em         TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS mfa_segredos (
  usuario_id         INTEGER PRIMARY KEY REFERENCES usuarios (id),
  segredo            TEXT    NOT NULL,
  ultimo_passo_usado INTEGER            -- anti-replay: impede reusar o mesmo código TOTP
);

CREATE TABLE IF NOT EXISTS contas (
  investidor_id            INTEGER PRIMARY KEY REFERENCES usuarios (id),
  saldo_disponivel_centavos INTEGER NOT NULL DEFAULT 0 CHECK (saldo_disponivel_centavos >= 0),
  saldo_reservado_centavos  INTEGER NOT NULL DEFAULT 0 CHECK (saldo_reservado_centavos >= 0)
);

CREATE TABLE IF NOT EXISTS ativos (
  ticker     TEXT    NOT NULL PRIMARY KEY
             CHECK (ticker GLOB '[A-Z][A-Z][A-Z][A-Z][0-9]' OR ticker GLOB '[A-Z][A-Z][A-Z][A-Z][0-9][0-9]'),
  tipo       TEXT    NOT NULL CHECK (tipo IN ('ACAO', 'ETF', 'FII')),
  habilitado INTEGER NOT NULL DEFAULT 1 CHECK (habilitado IN (0, 1))
);

CREATE TABLE IF NOT EXISTS posicoes (
  investidor_id         INTEGER NOT NULL REFERENCES usuarios (id),
  ticker                TEXT    NOT NULL REFERENCES ativos (ticker),
  quantidade_disponivel INTEGER NOT NULL DEFAULT 0 CHECK (quantidade_disponivel >= 0),
  quantidade_reservada  INTEGER NOT NULL DEFAULT 0 CHECK (quantidade_reservada >= 0),
  preco_medio_centavos  INTEGER NOT NULL DEFAULT 0 CHECK (preco_medio_centavos >= 0),
  PRIMARY KEY (investidor_id, ticker)
);

CREATE TABLE IF NOT EXISTS limites_risco (
  investidor_id              INTEGER PRIMARY KEY REFERENCES usuarios (id),
  max_por_operacao_centavos  INTEGER NOT NULL CHECK (max_por_operacao_centavos > 0),
  max_diario_centavos        INTEGER NOT NULL CHECK (max_diario_centavos > 0),
  CHECK (max_diario_centavos >= max_por_operacao_centavos)
);

CREATE TABLE IF NOT EXISTS cotacoes (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ticker         TEXT    NOT NULL REFERENCES ativos (ticker),
  preco_centavos INTEGER NOT NULL CHECK (preco_centavos > 0),
  cotado_em      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS ordens (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  investidor_id        INTEGER NOT NULL REFERENCES usuarios (id),
  ticker               TEXT    NOT NULL REFERENCES ativos (ticker),
  lado                 TEXT    NOT NULL CHECK (lado IN ('COMPRA', 'VENDA')),
  tipo                 TEXT    NOT NULL CHECK (tipo IN ('LIMITE', 'MERCADO')),
  quantidade           INTEGER NOT NULL CHECK (quantidade > 0),
  quantidade_executada INTEGER NOT NULL DEFAULT 0,
  preco_centavos       INTEGER CHECK (preco_centavos IS NULL OR preco_centavos > 0),
  preco_reserva_centavos INTEGER CHECK (preco_reserva_centavos IS NULL OR preco_reserva_centavos > 0),
  status               TEXT    NOT NULL CHECK (status IN ('CRIADA', 'VALIDADA', 'ENVIADA',
                         'PARCIALMENTE_EXECUTADA', 'EXECUTADA', 'REJEITADA', 'CANCELADA')),
  chave_idempotencia   TEXT    NOT NULL CHECK (length(chave_idempotencia) BETWEEN 1 AND 64),
  criada_em            TEXT    NOT NULL,
  atualizada_em        TEXT    NOT NULL,
  CHECK (quantidade_executada >= 0 AND quantidade_executada <= quantidade),
  CHECK ((tipo = 'LIMITE' AND preco_centavos IS NOT NULL) OR (tipo = 'MERCADO' AND preco_centavos IS NULL)),
  UNIQUE (investidor_id, chave_idempotencia)   -- prevenção de ordem duplicada (RN08)
);

CREATE TABLE IF NOT EXISTS execucoes (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ordem_id       INTEGER NOT NULL REFERENCES ordens (id),
  quantidade     INTEGER NOT NULL CHECK (quantidade > 0),
  preco_centavos INTEGER NOT NULL CHECK (preco_centavos > 0),
  executada_em   TEXT    NOT NULL,
  id_externo     TEXT    CHECK (id_externo IS NULL OR length(id_externo) BETWEEN 1 AND 64),
  UNIQUE (ordem_id, id_externo)   -- a mesma execução informada duas vezes pela bolsa não é gravada de novo (RN17)
);

CREATE TABLE IF NOT EXISTS fila_ordens (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  ordem_id             INTEGER NOT NULL REFERENCES ordens (id),
  tipo                 TEXT    NOT NULL CHECK (tipo IN ('ENVIO', 'CANCELAMENTO')),
  estado               TEXT    NOT NULL DEFAULT 'PENDENTE' CHECK (estado IN ('PENDENTE', 'PROCESSANDO', 'CONCLUIDA')),
  tentativas           INTEGER NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
  proxima_tentativa_em TEXT    NOT NULL,
  criada_em            TEXT    NOT NULL,
  UNIQUE (ordem_id, tipo)
);

-- Reserva de cada ordem validada (RN09): quanto foi reservado (centavos na compra, quantidade na venda),
-- quanto já foi consumido pelas execuções e quanto foi devolvido. Permite liquidar e cancelar a ordem
-- de forma exata, inclusive a compra a mercado, cujo preço de referência não fica na tabela de ordens.
-- correlacao_id é o da criação da ordem, reaproveitado no processamento assíncrono (RNF19).
CREATE TABLE IF NOT EXISTS reservas (
  ordem_id        INTEGER PRIMARY KEY REFERENCES ordens (id),
  tipo            TEXT    NOT NULL CHECK (tipo IN ('SALDO', 'QUANTIDADE')),
  valor_reservado INTEGER NOT NULL CHECK (valor_reservado > 0),
  valor_consumido INTEGER NOT NULL DEFAULT 0 CHECK (valor_consumido >= 0),
  valor_liberado  INTEGER NOT NULL DEFAULT 0 CHECK (valor_liberado >= 0),
  correlacao_id   TEXT    NOT NULL CHECK (length(correlacao_id) BETWEEN 1 AND 64),
  CHECK (valor_consumido + valor_liberado <= valor_reservado)
);

-- Auditoria: somente inclusão. Cada registro guarda o hash do anterior (encadeamento).
CREATE TABLE IF NOT EXISTS auditoria (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ocorrido_em   TEXT NOT NULL,
  usuario_id    INTEGER,               -- vazio quando o evento é do próprio sistema
  acao          TEXT NOT NULL,
  resultado     TEXT NOT NULL,
  correlacao_id TEXT NOT NULL,
  detalhe       TEXT,
  hash_anterior TEXT,
  hash_registro TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS auditoria_sem_update BEFORE UPDATE ON auditoria
BEGIN
  SELECT RAISE(ABORT, 'auditoria é imutável');
END;

CREATE TRIGGER IF NOT EXISTS auditoria_sem_delete BEFORE DELETE ON auditoria
BEGIN
  SELECT RAISE(ABORT, 'auditoria é imutável');
END;

CREATE TABLE IF NOT EXISTS notificacoes (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  usuario_id INTEGER NOT NULL REFERENCES usuarios (id),
  tipo       TEXT    NOT NULL,
  mensagem   TEXT    NOT NULL,
  criada_em  TEXT    NOT NULL,
  enviada_em TEXT
);

-- Linha única que guarda o modo de operação (normal ou indisponibilidade segura, RN14).
CREATE TABLE IF NOT EXISTS estado_sistema (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  modo          TEXT NOT NULL CHECK (modo IN ('NORMAL', 'SEGURO')),
  atualizado_em TEXT NOT NULL
);
INSERT OR IGNORE INTO estado_sistema (id, modo, atualizado_em) VALUES (1, 'NORMAL', datetime('now'));

CREATE INDEX IF NOT EXISTS idx_ordens_investidor ON ordens (investidor_id, criada_em);
CREATE INDEX IF NOT EXISTS idx_ordens_status ON ordens (status);
CREATE INDEX IF NOT EXISTS idx_fila_estado ON fila_ordens (estado, proxima_tentativa_em);
CREATE INDEX IF NOT EXISTS idx_cotacoes_ticker ON cotacoes (ticker, cotado_em);
CREATE INDEX IF NOT EXISTS idx_auditoria_correlacao ON auditoria (correlacao_id);
