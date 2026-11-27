"""Apoio aos testes da CLI: aplicação real em memória, usuários com MFA e entrada roteirizada."""
from sentinel.dominio.limite_risco import LimiteRisco
from sentinel.dominio.posicao import Posicao
from sentinel.infra.banco import transacao
from sentinel.infra.composicao import montar_aplicacao
from sentinel.infra.configuracao import Configuracao
from sentinel.repositorios.conta_repositorio import ContaRepositorio
from sentinel.repositorios.cotacao_repositorio import CotacaoRepositorio
from sentinel.repositorios.limite_risco_repositorio import LimiteRiscoRepositorio
from sentinel.repositorios.posicao_repositorio import PosicaoRepositorio
from sentinel.interface.cli import CLI
from sentinel.seguranca.mfa import codigo_totp

from ._ambiente import PREGAO
from ._fabricas import Relogio

SENHA = "Senha-de-teste-123"
PERFIS = {"investidor": "INVESTIDOR", "admin": "ADMINISTRADOR", "analista": "ANALISTA_RISCO", "auditor": "AUDITOR"}


class Sessao:
    """Monta a aplicação e roda a CLI com entradas pré-definidas; guarda tudo o que foi escrito na tela."""

    def __init__(self, configuracao=None, relogio=None):
        self.relogio = relogio or Relogio(PREGAO)
        self.app = montar_aplicacao(":memory:", configuracao or Configuracao(semente_simulacao=1), relogio=self.relogio)
        self.usuarios = {}
        for apelido, perfil in PERFIS.items():
            cadastro = self.app.auth.criar_usuario_inicial(apelido.title(), "%s@orion.example" % apelido, SENHA, perfil)
            self.usuarios[apelido] = (cadastro.usuario, cadastro.segredo_mfa)
        self.preparar_investidor(self.id("investidor"))
        self.tela = []

    def preparar_investidor(self, investidor_id, saldo=1_000_000):
        """Saldo de R$ 10.000, limite, 100 PETR4 e cotações (como o criar_banco --demo faz)."""
        conn = self.app.conn
        with transacao(conn):
            conta = ContaRepositorio(conn).obter(investidor_id)
            conta.creditar(saldo)
            ContaRepositorio(conn).salvar(conta)
            LimiteRiscoRepositorio(conn).salvar(LimiteRisco(investidor_id, 1_000_000, 3_000_000))
            PosicaoRepositorio(conn).salvar(Posicao(investidor_id, "PETR4", 100, 0, 3000))
            for ticker, preco in (("PETR4", 3500), ("VALE3", 6120)):
                if CotacaoRepositorio(conn).ultima(ticker) is None:
                    CotacaoRepositorio(conn).inserir(ticker, preco, self.relogio())
                    self.app.simulacao.provedor_cotacoes.definir_referencia(ticker, preco)

    def codigo(self, apelido):
        return codigo_totp(self.usuarios[apelido][1], self.relogio().timestamp())

    def cli(self, entradas, segredos):
        """CLI ligada a um roteiro de entradas (texto comum) e de segredos (senha e código MFA)."""
        entradas, segredos = iter(entradas), iter(segredos)

        def ler(rotulo):
            self.tela.append(rotulo)
            return next(entradas)  # StopIteration aqui = roteiro mal escrito no teste

        def ler_segredo(rotulo):
            self.tela.append(rotulo)
            return next(segredos)

        return CLI(self.app, entrada=ler, saida=self.tela.append, ler_segredo=ler_segredo)

    def rodar(self, entradas, segredos):
        self.cli(entradas, segredos).executar()
        return "\n".join(self.tela)

    def login(self, apelido, senha=SENHA, codigo=None):
        """Entradas e segredos para entrar com o usuário (o código é calculado na hora)."""
        return ["1", "%s@orion.example" % apelido], [senha, codigo or self.codigo(apelido)]

    def investidor(self):
        return self.usuarios["investidor"][0]

    def id(self, apelido):
        return self.usuarios[apelido][0].id
