-- Dados fictícios de demonstração. Seguro rodar mais de uma vez.
-- Não há usuários nem senhas aqui: os usuários de demonstração são criados em tempo de
-- execução (com senha gerada na hora), para nenhum segredo ficar no repositório.
INSERT OR IGNORE INTO ativos (ticker, tipo, habilitado) VALUES
  ('PETR4', 'ACAO', 1),
  ('VALE3', 'ACAO', 1),
  ('ITUB4', 'ACAO', 1),
  ('BOVA11', 'ETF', 1),
  ('HGLG11', 'FII', 1);
