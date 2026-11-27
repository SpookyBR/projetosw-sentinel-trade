# Diagrama de classes

Classes do SentinelTrade como estão implementadas em `src/sentinel/` (levantadas do código por introspecção, não do planejamento). Os diagramas usam Mermaid e são desenhados automaticamente pelo GitHub. Para ficar legível, o modelo foi dividido em quatro vistas; os nomes são os do código.

Versões em imagem (geradas destes mesmos blocos com o mermaid-cli): [domínio](img/diagrama-classes-1.png), [serviços e portas](img/diagrama-classes-2.png), [integrações](img/diagrama-classes-3.png) e [infraestrutura](img/diagrama-classes-4.png).

Convenções: `<<abstract>>` = classe abstrata (ABC); `<<interface>>` = contrato de integração (classe abstrata sem estado); `<<protocol>>` = porta estrutural (`typing.Protocol`) usada pelo serviço de ordens; `<<enum>>` = enumeração. Atributos de domínio são privados e lidos por propriedades (`-` no diagrama), como pede o RNF06. Valores em centavos (`int`).

## 1. Domínio

```mermaid
classDiagram
    direction TB
    class Usuario {
        <<abstract>>
        -int id
        -str nome
        -str email
        -str hash_senha
        -int tentativas_falhas
        -datetime bloqueado_ate
        +perfil()* Perfil
        +permissoes()* frozenset~Permissao~
        +tem_permissao(permissao) bool
        +exigir_permissao(permissao)
        +esta_bloqueado(agora) bool
        +registrar_falha_login(agora)
        +registrar_sucesso_login(agora)
    }
    class Investidor
    class Administrador
    class AnalistaRisco
    class Auditor
    Usuario <|-- Investidor
    Usuario <|-- Administrador
    Usuario <|-- AnalistaRisco
    Usuario <|-- Auditor

    class Ordem {
        <<abstract>>
        -int investidor_id
        -str ticker
        -int quantidade
        -TipoOrdem tipo
        -int preco_centavos
        -str chave_idempotencia
        -StatusOrdem status
        +lado()* LadoOrdem
        +calcular_reserva(preco_referencia)* int
        +transicionar(novo_status)
    }
    class OrdemCompra
    class OrdemVenda
    Ordem <|-- OrdemCompra
    Ordem <|-- OrdemVenda

    class StatusOrdem {
        <<enum>>
        CRIADA
        VALIDADA
        ENVIADA
        PARCIALMENTE_EXECUTADA
        EXECUTADA
        REJEITADA
        CANCELADA
        +pode_ir_para(destino) bool
        +eh_final bool
    }
    Ordem --> StatusOrdem

    class Conta {
        -int investidor_id
        -int saldo_disponivel_centavos
        -int saldo_reservado_centavos
        +creditar(valor)
        +reservar(valor)
        +liberar(valor)
        +consumir_reserva(valor)
    }
    class Posicao {
        -int investidor_id
        -str ticker
        -int quantidade_disponivel
        -int quantidade_reservada
        -int preco_medio_centavos
        +adicionar(quantidade, preco)
        +reservar(quantidade)
        +liberar(quantidade)
        +consumir_reserva(quantidade)
    }
    class LimiteRisco {
        -int investidor_id
        -int max_por_operacao_centavos
        -int max_diario_centavos
        +verificar(valor, acumulado_dia)
    }
    class Ativo {
        -str ticker
        -TipoAtivo tipo
        -bool habilitado
        +habilitar()
        +desabilitar()
    }
    class Cotacao {
        <<valor imutável>>
        +str ticker
        +int preco_centavos
        +datetime horario
        +int variacao_bps
    }
    class RegistroAuditoria {
        <<valor imutável>>
        +int id
        +str acao
        +str resultado
        +str correlacao_id
        +str hash_anterior
        +str hash_registro
    }
    Investidor "1" --> "1" Conta
    Investidor "1" --> "0..*" Posicao
    Investidor "1" --> "0..1" LimiteRisco
    Investidor "1" --> "0..*" Ordem
    Posicao --> Ativo
    Ordem --> Ativo

    class SentinelError {
        +str codigo
        +str mensagem_usuario
        +str detalhe
    }
    SentinelError <|-- ValidacaoError
    SentinelError <|-- TransicaoInvalidaError
    SentinelError <|-- AutorizacaoError
    SentinelError <|-- AutenticacaoError
    SentinelError <|-- SaldoInsuficienteError
    SentinelError <|-- PosicaoInsuficienteError
    SentinelError <|-- LimiteRiscoError
    SentinelError <|-- OrdemDuplicadaError
    SentinelError <|-- OrdemRejeitadaError
    SentinelError <|-- IntegracaoIndisponivelError
    IntegracaoIndisponivelError <|-- TimeoutIntegracaoError
    IntegracaoIndisponivelError <|-- RetentativasEsgotadasError
```

`Perfil`, `Permissao`, `LadoOrdem`, `TipoOrdem`, `TipoAtivo`, `MotivoRejeicao`, `AcaoAuditoria` e `ResultadoAuditoria` são enumerações do domínio, omitidas do desenho. As exceções `SistemaIndisponivelError` (modo seguro) e `ConflitoIdempotenciaError` (reenvio com conteúdo diferente) também derivam de `SentinelError`, mas são definidas nos módulos de serviço que as levantam.

## 2. Serviços e portas

```mermaid
classDiagram
    direction LR
    class OrdemService {
        +criar(usuario, lado, ticker, quantidade, tipo, chave_idempotencia, preco_centavos) ResultadoCriacao
    }
    class ValidadorOrdem {
        +validar(ordem, ativo, conta, posicao, limite, cotacao, acumulado_dia, agora) ResultadoValidacao
    }
    class RiscoService {
        +valor_da_operacao(ordem, preco_referencia) int
        +verificar_limites(ordem, limite, acumulado, preco) int
        +definir_limite(usuario, investidor_id, por_operacao, diario) LimiteRisco
    }
    class CalendarioPregao {
        +esta_aberto(agora) bool
    }
    OrdemService --> ValidadorOrdem
    ValidadorOrdem --> RiscoService
    ValidadorOrdem --> CalendarioPregao

    class RepositorioOrdens { <<protocol>> }
    class RepositorioContas { <<protocol>> }
    class RepositorioPosicoes { <<protocol>> }
    class RepositorioLimites { <<protocol>> }
    class RepositorioAtivos { <<protocol>> }
    class ProvedorCotacoes { <<protocol>> }
    class Auditoria { <<protocol>> }
    class Notificador { <<protocol>> }
    class FilaOrdens { <<protocol>> }
    class UnidadeDeTrabalho { <<protocol>> }
    class Relogio { <<protocol>> }
    OrdemService ..> RepositorioOrdens
    OrdemService ..> RepositorioContas
    OrdemService ..> RepositorioPosicoes
    OrdemService ..> RepositorioLimites
    OrdemService ..> RepositorioAtivos
    OrdemService ..> ProvedorCotacoes
    OrdemService ..> Auditoria
    OrdemService ..> Notificador
    OrdemService ..> FilaOrdens
    OrdemService ..> UnidadeDeTrabalho
    OrdemService ..> Relogio

    class EnvioOrdemService {
        +criar(usuario, dados) ResultadoEnvio
    }
    class ModoSeguroService {
        +modo_atual() ModoOperacao
        +ativar(motivo)
        +desativar(motivo)
        +definir_pelo_administrador(usuario, ativar)
        +tentar_restabelecer(verificar_saude) bool
        +verificar_entrada_de_ordem(usuario) str
    }
    EnvioOrdemService --> OrdemService : decora
    EnvioOrdemService --> ModoSeguroService

    class ExecucaoOrdemService {
        +solicitar_cancelamento(usuario, ordem_id) ResultadoCancelamento
        +ordem_para_bolsa(registro) OrdemBolsa
        +aplicar_resposta(ordem_id, resposta) RegistroOrdem
        +rejeitar_por_indisponibilidade(ordem_id)
        +registrar_falha_transmissao(ordem_id, tipo, notificar)
    }
    class NotificacaoService {
        +enviar(usuario_id, tipo, mensagem)
        +despachar_pendentes() int
        +listar(usuario) list
    }
    Notificador <|.. NotificacaoService
    ExecucaoOrdemService --> Notificador

    class AuthService {
        +cadastrar_usuario(solicitante, nome, email, senha, perfil)
        +autenticar_senha(email, senha) SessaoPendente
        +validar_mfa(token, codigo) Sessao
        +autorizar(token, permissao) Usuario
        +encerrar_sessao(token)
    }
    class AuditoriaService {
        +registrar(acao, resultado, correlacao_id, usuario_id, detalhe)
        +consultar(solicitante, filtros) list
    }
    class VerificadorAuditoria {
        +verificar(solicitante) ResultadoVerificacao
    }
    class CotacaoService {
        +consultar(usuario, ticker) ResultadoCotacao
        +listar(usuario) list
    }
    class CarteiraService {
        +resumo(usuario) ResumoCarteira
        +historico(usuario, status, ticker, desde, ate) list
        +detalhar_ordem(usuario, ordem_id) DetalheOrdem
    }
    class AdministracaoService {
        +listar_investidores(usuario)
        +cadastrar_ativo(usuario, ticker, tipo, preco)
        +alterar_habilitacao(usuario, ticker, habilitado)
        +consultar_limite(usuario, investidor_id)
        +definir_limite(usuario, investidor_id, por_operacao, diario)
        +ordens_rejeitadas(usuario) list
        +painel(usuario) PainelOperacao
    }
    AuthService --> AuditoriaService
    ExecucaoOrdemService --> AuditoriaService
    NotificacaoService --> AuditoriaService
    ModoSeguroService --> AuditoriaService
    AdministracaoService --> AuditoriaService
    AdministracaoService --> RiscoService
    AdministracaoService --> ModoSeguroService
    VerificadorAuditoria --> AuditoriaService
```

## 3. Integrações simuladas

```mermaid
classDiagram
    direction LR
    class CotacaoProvider {
        <<interface>>
        +obter_cotacao(ticker)* Cotacao
        +tickers_cobertos()* frozenset
    }
    class BolsaGateway {
        <<interface>>
        +enviar_ordem(ordem: OrdemBolsa)* RespostaBolsa
        +cancelar_ordem(ordem_id)* RespostaBolsa
        +verificar_disponibilidade()*
    }
    class NotificadorExterno {
        <<interface>>
        +entregar(notificacao_id, usuario_id, tipo, mensagem)* Entrega
    }
    class ProvedorCotacoesSimulado {
        +definir_referencia(ticker, preco)
    }
    class BolsaGatewaySimulada {
        +configurar(politica, fracao_parcial_percentual)
        +ordens_recebidas int
    }
    class NotificadorSimulado {
        +entregas(usuario_id) list
    }
    class ComportamentoSimulado {
        -float latencia_segundos
        -float taxa_falha
        -bool fora_do_ar
        +falhar_proximas(n)
        +derrubar()
        +restabelecer()
        +aplicar(servico)
    }
    class PoliticaExecucao {
        <<enum>>
        TOTAL
        PARCIAL
        SEM_EXECUCAO
        REJEITAR
    }
    CotacaoProvider <|-- ProvedorCotacoesSimulado
    BolsaGateway <|-- BolsaGatewaySimulada
    NotificadorExterno <|-- NotificadorSimulado
    ProvedorCotacoesSimulado --> ComportamentoSimulado
    BolsaGatewaySimulada --> ComportamentoSimulado
    NotificadorSimulado --> ComportamentoSimulado
    BolsaGatewaySimulada --> PoliticaExecucao
    BolsaGateway ..> OrdemBolsa
    BolsaGateway ..> RespostaBolsa

    CotacaoService --> CotacaoProvider
    NotificacaoService --> NotificadorExterno
    WorkerFila --> BolsaGateway
```

## 4. Infraestrutura, persistência e interface

```mermaid
classDiagram
    direction LR
    class CLI {
        +executar()
    }
    class Aplicacao {
        +iniciar_processamento() RelatorioRecuperacao
        +processar_fila() list
        +encerrar()
    }
    CLI --> Aplicacao : usa só os serviços

    class WorkerFila {
        +processar_um() ResultadoItem
        +processar_pendentes() list
    }
    class WorkerEmSegundoPlano {
        +iniciar()
        +parar()
    }
    class PoliticaRetentativa {
        +int max_tentativas
        +float espera_inicial_segundos
        +float fator
        +espera_apos_falha(n) float
    }
    class Configuracao {
        +politica_retentativa() PoliticaRetentativa
    }
    Aplicacao --> WorkerEmSegundoPlano
    WorkerEmSegundoPlano ..> WorkerFila : cria na thread
    WorkerFila --> ExecucaoOrdemService
    WorkerFila --> ModoSeguroService
    WorkerFila --> PoliticaRetentativa
    WorkerFila --> FilaRepositorio
    Configuracao ..> PoliticaRetentativa

    class OrdensSQLite
    class CotacoesSQLite
    class AuditoriaOrdens
    class FilaOrdensSQLite
    RepositorioOrdens <|.. OrdensSQLite
    ProvedorCotacoes <|.. CotacoesSQLite
    Auditoria <|.. AuditoriaOrdens
    FilaOrdens <|.. FilaOrdensSQLite
    OrdensSQLite --> OrdemRepositorio
    CotacoesSQLite --> CotacaoRepositorio
    AuditoriaOrdens --> AuditoriaService
    FilaOrdensSQLite --> ReservaRepositorio
    FilaOrdensSQLite --> FilaRepositorio

    class OrdemRepositorio
    class FilaRepositorio
    class ReservaRepositorio
    class ExecucaoRepositorio
    class EstadoSistemaRepositorio
    class CotacaoRepositorio
    ExecucaoOrdemService --> OrdemRepositorio
    ExecucaoOrdemService --> ReservaRepositorio
    ExecucaoOrdemService --> ExecucaoRepositorio
    ModoSeguroService --> EstadoSistemaRepositorio
```

Os repositórios `UsuarioRepositorio`, `ContaRepositorio`, `PosicaoRepositorio`, `AtivoRepositorio`, `LimiteRiscoRepositorio`, `NotificacaoRepositorio` e `AuditoriaRepositorio` também são usados pelos serviços; foram omitidos das setas para não poluir o desenho. Só a camada `repositorios` (e `infra/banco.py`) contém SQL, sempre parametrizado.

## Onde estão os conceitos de orientação a objetos

| Conceito | Onde |
|---|---|
| Classe abstrata e herança | `Usuario` → `Investidor`, `Administrador`, `AnalistaRisco`, `Auditor`; `Ordem` → `OrdemCompra`, `OrdemVenda`; `CalendarioPregao` → `CalendarioDemonstracao` |
| Interface (contrato) | `CotacaoProvider`, `BolsaGateway`, `NotificadorExterno` (ABC) e as portas `typing.Protocol` de `servicos/portas.py` |
| Polimorfismo | `Ordem.calcular_reserva` (centavos na compra, quantidade na venda); `Usuario.permissoes` por perfil; integrações simuladas trocáveis por dublês nos testes |
| Encapsulamento | atributos privados (`self.__...`) com propriedades somente de leitura; saldo, posição e status só mudam por métodos |
| Composição e injeção de dependência | serviços recebem repositórios, integrações e relógio no construtor; `infra/composicao.py` monta tudo |
| Decorador (padrão) | `EnvioOrdemService` envolve `OrdemService` para aplicar o modo seguro sem alterá-lo |
| Adaptador (padrão) | `infra/adaptadores.py` liga as portas do `OrdemService` aos repositórios SQLite |
