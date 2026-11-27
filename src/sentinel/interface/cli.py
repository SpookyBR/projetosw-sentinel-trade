"""Interface de linha de comando (CLI) do SentinelTrade, com menu por perfil (UC01).

Regras desta camada:
- só conversa com serviços (recebidos prontos na `Aplicacao`); nunca abre conexão nem escreve SQL;
- valida o formato da entrada na borda (o serviço e o domínio validam de novo);
- a permissão é conferida no servidor a cada comando (`AuthService.autorizar`), não só pelo que o menu mostra (RN15);
- senha e código MFA são lidos sem eco e nunca são exibidos nem registrados;
- erro esperado mostra a mensagem segura da exceção; erro inesperado mostra mensagem genérica com um código de
  correlação, e o detalhe técnico vai só para o log (RNF05).
"""
from __future__ import annotations

import getpass
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Callable

from sentinel.dominio.excecoes import AutenticacaoError, SentinelError
from sentinel.dominio.moeda import formatar_reais
from sentinel.dominio.ordem import QUANTIDADE_MAXIMA_POR_ORDEM
from sentinel.dominio.status_ordem import StatusOrdem
from sentinel.dominio.usuario import Perfil, Permissao, Usuario
from sentinel.dominio.validacao import normalizar_ticker
from sentinel.infra.composicao import Aplicacao
from sentinel.servicos.calendario_pregao import FUSO_BRASILIA

_log = logging.getLogger("sentinel.cli")
_INTEIRO = re.compile(r"^\d{1,9}$")
_DATA = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_STATUS = {
    StatusOrdem.CRIADA: "Criada", StatusOrdem.VALIDADA: "Validada (aguardando transmissão)",
    StatusOrdem.ENVIADA: "Enviada", StatusOrdem.PARCIALMENTE_EXECUTADA: "Parcialmente executada",
    StatusOrdem.EXECUTADA: "Executada", StatusOrdem.REJEITADA: "Rejeitada", StatusOrdem.CANCELADA: "Cancelada",
}
_DINHEIRO = re.compile(r"^(\d{1,9})(?:[.,](\d{1,2}))?$")
_NOMES_PERFIL = {
    Perfil.INVESTIDOR: "Investidor",
    Perfil.ADMINISTRADOR: "Administrador",
    Perfil.ANALISTA_RISCO: "Analista de Risco",
    Perfil.AUDITOR: "Auditor",
}
AVISO_SIMULADO = "Ambiente 100% simulado: não há dinheiro, corretora, bolsa nem cotações reais."


class EntradaInvalida(Exception):
    """Entrada fora do formato esperado (tratada na própria interface)."""


class SessaoEncerrada(Exception):
    """A sessão expirou ou foi encerrada: volta ao menu inicial."""


@dataclass(frozen=True)
class Opcao:
    rotulo: str
    acao: Callable[[], None]


class CLI:
    def __init__(self, app: Aplicacao, entrada: Callable[[str], str] = input,
                 saida: Callable[[str], None] = print, ler_segredo: Callable[[str], str] = getpass.getpass) -> None:
        self.app = app
        self._entrada = entrada
        self._saida = saida
        self._ler_segredo = ler_segredo
        self._token: str | None = None

    # ================================================================== laço principal
    def executar(self) -> None:
        self._escrever("=" * 60)
        self._escrever("SentinelTrade — Orion Capital")
        self._escrever(AVISO_SIMULADO)
        self._escrever("=" * 60)
        try:
            while True:
                self._escrever("\n1 - Entrar\n0 - Sair")
                escolha = self._ler("Opção: ")
                if escolha == "0":
                    break
                if escolha == "1":
                    if self._login():
                        self._sessao()
                else:
                    self._escrever("Opção inválida.")
        except (EOFError, KeyboardInterrupt):
            self._escrever("")
        finally:
            self._sair_da_sessao()
        self._escrever("Até logo.")

    # ================================================================== autenticação (UC01)
    def _login(self) -> bool:
        email = self._ler("E-mail: ")
        senha = self._ler_segredo("Senha: ")
        try:
            pendente = self.app.auth.autenticar_senha(email, senha)
        except AutenticacaoError as erro:
            self._escrever(erro.mensagem_usuario)
            return False
        self._escrever("Senha aceita. Informe o código do seu app autenticador.")
        codigo = self._ler_segredo("Código MFA (6 dígitos): ").strip()
        try:
            sessao = self.app.auth.validar_mfa(pendente.token, codigo)
        except AutenticacaoError as erro:
            self._escrever(erro.mensagem_usuario)
            return False
        self._token = sessao.token
        usuario = self._usuario()
        self._escrever("\nBem-vindo(a), %s. Perfil: %s." % (usuario.nome, _NOMES_PERFIL[usuario.perfil]))
        return True

    def _usuario(self) -> Usuario:
        try:
            return self.app.auth.obter_usuario(self._token)
        except AutenticacaoError:
            raise SessaoEncerrada() from None

    def _autorizar(self, permissao: Permissao) -> Usuario:
        """Confere a sessão e a permissão no servidor a cada comando (RN15)."""
        try:
            return self.app.auth.autorizar(self._token, permissao)
        except AutenticacaoError:
            raise SessaoEncerrada() from None

    def _sair_da_sessao(self) -> None:
        if self._token is not None:
            self.app.auth.encerrar_sessao(self._token)
            self._token = None

    # ================================================================== menus
    def _sessao(self) -> None:
        try:
            usuario = self._usuario()
            opcoes = self._opcoes_do_perfil(usuario.perfil)
            self._menu("Menu do %s" % _NOMES_PERFIL[usuario.perfil], opcoes, rotulo_saida="Encerrar sessão")
        except SessaoEncerrada:
            self._escrever("Sua sessão expirou. Entre novamente.")
        finally:
            self._sair_da_sessao()

    def _opcoes_do_perfil(self, perfil: Perfil) -> list[Opcao]:
        """Cada perfil vê só as suas operações; o serviço confere de novo (RN15)."""
        montar = {
            Perfil.INVESTIDOR: self._opcoes_investidor,
            Perfil.ADMINISTRADOR: self._opcoes_administrador,
            Perfil.ANALISTA_RISCO: self._opcoes_analista,
            Perfil.AUDITOR: self._opcoes_auditor,
        }[perfil]
        return montar()

    def _opcoes_investidor(self) -> list[Opcao]:
        return [
            Opcao("Saldo e carteira", self._carteira),
            Opcao("Cotações", self._cotacoes),
            Opcao("Enviar ordem de compra", lambda: self._enviar_ordem("COMPRA")),
            Opcao("Enviar ordem de venda", lambda: self._enviar_ordem("VENDA")),
            Opcao("Minhas ordens (histórico)", self._historico),
            Opcao("Acompanhar uma ordem", self._acompanhar),
            Opcao("Cancelar uma ordem", self._cancelar),
            Opcao("Notificações", self._notificacoes),
        ]

    # ================================================================== comandos do Investidor
    def _carteira(self) -> None:
        usuario = self._autorizar(Permissao.CONSULTAR_CARTEIRA)
        r = self.app.carteira.resumo(usuario)
        self._escrever("\nSaldo disponível: %s" % formatar_reais(r.saldo_disponivel_centavos))
        self._escrever("Saldo reservado em ordens: %s" % formatar_reais(r.saldo_reservado_centavos))
        if not r.posicoes:
            self._escrever("Carteira vazia.")
            return
        self._escrever("\n%-7s %10s %10s %14s %14s %16s" % ("Ativo", "Disponível", "Reservada", "Preço médio",
                                                            "Último preço", "Valor estimado"))
        for p in r.posicoes:
            self._escrever("%-7s %10d %10d %14s %14s %16s" % (
                p.ticker, p.quantidade_disponivel, p.quantidade_reservada, formatar_reais(p.preco_medio_centavos),
                formatar_reais(p.ultimo_preco_centavos) if p.ultimo_preco_centavos is not None else "-",
                formatar_reais(p.valor_estimado_centavos) if p.valor_estimado_centavos is not None else "-"))
        self._escrever("Valor estimado das posições: %s" % formatar_reais(r.valor_estimado_posicoes_centavos))

    def _cotacoes(self) -> None:
        usuario = self._autorizar(Permissao.CONSULTAR_COTACOES)
        resultados = self.app.cotacoes.listar(usuario)
        if not resultados:
            self._escrever("Nenhuma cotação disponível no momento.")
            return
        self._escrever("\n%-7s %12s %10s  %s" % ("Ativo", "Preço", "Variação", "Horário (Brasília)"))
        for r in resultados:
            c = r.cotacao
            self._escrever("%-7s %12s %10s  %s%s" % (
                c.ticker, formatar_reais(c.preco_centavos), _variacao(c.variacao_bps),
                c.horario.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M:%S"),
                "" if r.atualizada else "  (provedor indisponível: última cotação conhecida)"))

    def _enviar_ordem(self, lado: str) -> None:
        usuario = self._autorizar(Permissao.ENVIAR_ORDEM)
        ticker = self._ler_ticker()
        cotacao = self.app.cotacoes.consultar(usuario, ticker)
        aviso = "" if cotacao.atualizada else " (provedor indisponível: última cotação conhecida)"
        self._escrever("Cotação de %s: %s%s" % (ticker, formatar_reais(cotacao.cotacao.preco_centavos), aviso))
        quantidade = self._ler_inteiro("Quantidade: ", 1, QUANTIDADE_MAXIMA_POR_ORDEM)
        tipo = self._ler_opcao("Tipo (L = limite, M = mercado): ", {"L": "LIMITE", "M": "MERCADO"})
        preco = self._ler_centavos("Preço limite (R$): ") if tipo == "LIMITE" else None
        resumo = "%s de %d %s %s" % ("Compra" if lado == "COMPRA" else "Venda", quantidade, ticker,
                                     "a %s" % formatar_reais(preco) if preco else "a mercado")
        if not self._confirmar("Confirmar %s?" % resumo):
            self._escrever("Ordem não enviada.")
            return
        chave = uuid.uuid4().hex  # uma chave por envio confirmado: reenvio da mesma tentativa não duplica (RN08)
        usuario = self._autorizar(Permissao.ENVIAR_ORDEM)
        self.app.cotacoes.consultar(usuario, ticker)  # cotação fresca para a validação (RN07: ordem a mercado)
        envio = self.app.ordens.criar(usuario, lado=lado, ticker=ticker, quantidade=quantidade, tipo=tipo,
                                      chave_idempotencia=chave, preco_centavos=preco)
        r = envio.criacao
        if r.motivo is not None:
            self._escrever("Ordem %d REJEITADA: %s" % (r.ordem_id, r.mensagem))
            return
        self._escrever("Ordem %d registrada: %s. Ela será transmitida à corretora; acompanhe em "
                       "'Acompanhar uma ordem'." % (r.ordem_id, _STATUS[r.status]))
        if envio.aviso:
            self._escrever("Aviso: %s" % envio.aviso)

    def _historico(self) -> None:
        usuario = self._autorizar(Permissao.CONSULTAR_HISTORICO)
        self._escrever("Filtros (deixe em branco para não filtrar).")
        status = self._ler_opcional_opcao("Status (VALIDADA, ENVIADA, PARCIALMENTE_EXECUTADA, EXECUTADA, REJEITADA, "
                                          "CANCELADA): ", {s.value: s for s in StatusOrdem})
        texto_ticker = self._ler("Ativo: ")
        ticker = self._validar_ticker(texto_ticker) if texto_ticker else None
        desde = self._ler_data_opcional("De (dd/mm/aaaa): ")
        ate = self._ler_data_opcional("Até (dd/mm/aaaa): ")
        ordens = self.app.carteira.historico(usuario, status=status, ticker=ticker, desde=desde, ate=ate)
        if not ordens:
            self._escrever("Nenhuma ordem encontrada.")
            return
        self._escrever("\n%5s %-16s %-7s %-6s %-7s %6s %6s %12s  %s" % (
            "Nº", "Data (Brasília)", "Ativo", "Lado", "Tipo", "Qtd", "Exec.", "Preço", "Status"))
        for o in ordens:
            self._escrever("%5d %-16s %-7s %-6s %-7s %6d %6d %12s  %s" % (
                o.id, o.criada_em.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M"), o.ticker, o.lado.value,
                o.tipo.value, o.quantidade, o.quantidade_executada,
                formatar_reais(o.preco_centavos) if o.preco_centavos else "mercado", _STATUS[o.status]))

    def _acompanhar(self) -> None:
        usuario = self._autorizar(Permissao.ACOMPANHAR_ORDEM)
        ordem_id = self._ler_inteiro("Número da ordem: ")
        d = self.app.carteira.detalhar_ordem(usuario, ordem_id)
        o = d.ordem
        self._escrever("\nOrdem %d: %s %d %s (%s%s)" % (
            o.id, "compra de" if o.lado.value == "COMPRA" else "venda de", o.quantidade, o.ticker,
            o.tipo.value.lower(), " a %s" % formatar_reais(o.preco_centavos) if o.preco_centavos else ""))
        self._escrever("Status: %s — executado %d de %d" % (_STATUS[o.status], o.quantidade_executada, o.quantidade))
        self._escrever("Atualizada em: %s" % o.atualizada_em.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M:%S"))
        for e in d.execucoes:
            self._escrever("  execução: %d a %s em %s" % (
                e.quantidade, formatar_reais(e.preco_centavos),
                e.executada_em.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M:%S")))

    def _cancelar(self) -> None:
        usuario = self._autorizar(Permissao.CANCELAR_ORDEM)
        ordem_id = self._ler_inteiro("Número da ordem a cancelar: ")
        if not self._confirmar("Confirmar o pedido de cancelamento da ordem %d?" % ordem_id):
            self._escrever("Nada foi alterado.")
            return
        r = self.app.execucao.solicitar_cancelamento(usuario, ordem_id)
        if r.ja_cancelada:
            self._escrever("A ordem %d já está cancelada." % ordem_id)
        else:
            self._escrever("Pedido de cancelamento da ordem %d registrado. A corretora confirma em instantes; "
                           "a reserva restante será liberada." % ordem_id)

    def _notificacoes(self) -> None:
        usuario = self._autorizar(Permissao.RECEBER_NOTIFICACOES)
        lista = self.app.notificacoes.listar(usuario)
        if not lista:
            self._escrever("Nenhuma notificação.")
            return
        for n in lista:
            self._escrever("[%s] %s" % (n.criada_em.astimezone(FUSO_BRASILIA).strftime("%d/%m %H:%M"), n.mensagem))

    def _opcoes_administrador(self) -> list[Opcao]:
        return [
            Opcao("Cadastrar usuário", self._cadastrar_usuario),
            Opcao("Listar investidores", self._listar_investidores),
            Opcao("Listar ativos", self._listar_ativos),
            Opcao("Cadastrar ativo", self._cadastrar_ativo),
            Opcao("Habilitar ou desabilitar ativo", self._habilitacao_ativo),
            Opcao("Consultar limite de risco", self._consultar_limite),
            Opcao("Definir limite de risco", self._definir_limite),
            Opcao("Modo de indisponibilidade segura", self._modo_seguro),
            Opcao("Simulação da corretora (demonstração)", self._simulacao),
        ]

    def _opcoes_analista(self) -> list[Opcao]:
        return [
            Opcao("Listar investidores", self._listar_investidores),
            Opcao("Consultar limite de risco", self._consultar_limite),
            Opcao("Ajustar limite de risco", self._definir_limite),
            Opcao("Ordens rejeitadas (com motivo)", self._ordens_rejeitadas),
            Opcao("Situação da fila e do modo seguro", self._painel),
        ]

    def _opcoes_auditor(self) -> list[Opcao]:
        return [
            Opcao("Consultar trilha de auditoria", self._consultar_auditoria),
            Opcao("Verificar integridade da trilha", self._verificar_auditoria),
        ]

    # ================================================================== comandos do Administrador
    def _cadastrar_usuario(self) -> None:
        admin = self._autorizar(Permissao.GERIR_INVESTIDORES)
        nome = self._ler("Nome: ")
        email = self._ler("E-mail: ")
        perfil = self._ler_opcao("Perfil (I = investidor, A = administrador, R = analista de risco, U = auditor): ",
                                 {"I": "INVESTIDOR", "A": "ADMINISTRADOR", "R": "ANALISTA_RISCO", "U": "AUDITOR"})
        senha = self._ler_segredo("Senha inicial (mín. 10 caracteres, letras e números): ")
        cadastro = self.app.auth.cadastrar_usuario(admin, nome, email, senha, perfil)
        self._escrever("Usuário %d cadastrado (%s)." % (cadastro.usuario.id, _NOMES_PERFIL[cadastro.usuario.perfil]))
        self._escrever("Entregue ao usuário, por canal seguro, o segredo de MFA abaixo. Ele NÃO será mostrado de novo:")
        self._escrever("  Segredo: %s" % cadastro.segredo_mfa)
        self._escrever("  URI (QR code): %s" % cadastro.uri_provisionamento)

    def _listar_investidores(self) -> None:
        usuario = self._usuario()
        investidores = self.app.administracao.listar_investidores(usuario)
        if not investidores:
            self._escrever("Nenhum investidor cadastrado.")
        for i in investidores:
            self._escrever("%5d  %-30s %s" % (i.id, i.nome, i.email))

    def _listar_ativos(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_ATIVOS)
        for a in self.app.administracao.listar_ativos(usuario):
            self._escrever("%-7s %-5s %s" % (a.ticker, a.tipo.value, "habilitado" if a.habilitado else "DESABILITADO"))

    def _cadastrar_ativo(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_ATIVOS)
        ticker = self._ler_ticker()
        tipo = self._ler_opcao("Tipo (ACAO, ETF, FII): ", {"ACAO": "ACAO", "ETF": "ETF", "FII": "FII"})
        preco = self._ler_centavos("Preço de referência inicial (R$): ")
        ativo = self.app.administracao.cadastrar_ativo(usuario, ticker, tipo, preco)
        self._escrever("Ativo %s cadastrado e habilitado." % ativo.ticker)

    def _habilitacao_ativo(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_ATIVOS)
        ticker = self._ler_ticker()
        habilitar = self._ler_opcao("H = habilitar, D = desabilitar: ", {"H": True, "D": False})
        ativo = self.app.administracao.alterar_habilitacao(usuario, ticker, habilitar)
        self._escrever("Ativo %s agora está %s." % (ativo.ticker, "habilitado" if ativo.habilitado else "desabilitado"))

    def _consultar_limite(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_LIMITES_RISCO)
        investidor_id = self._ler_inteiro("Número do investidor: ")
        limite = self.app.administracao.consultar_limite(usuario, investidor_id)
        if limite is None:
            self._escrever("Investidor sem limite definido (as ordens dele são rejeitadas até haver um).")
            return
        self._escrever("Por operação: %s | Diário: %s" % (formatar_reais(limite.max_por_operacao_centavos),
                                                         formatar_reais(limite.max_diario_centavos)))

    def _definir_limite(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_LIMITES_RISCO)
        investidor_id = self._ler_inteiro("Número do investidor: ")
        por_operacao = self._ler_centavos("Limite por operação (R$): ")
        diario = self._ler_centavos("Limite diário (R$): ")
        if not self._confirmar("Confirmar o novo limite?"):
            self._escrever("Nada foi alterado.")
            return
        self.app.administracao.definir_limite(usuario, investidor_id, por_operacao, diario)
        self._escrever("Limite do investidor %d atualizado." % investidor_id)

    def _modo_seguro(self) -> None:
        usuario = self._autorizar(Permissao.GERIR_PARAMETROS)
        painel = self.app.administracao.painel(usuario)
        self._escrever("Modo atual: %s (política: %s). Fila: %s" % (painel.modo, painel.politica, _fila(painel.fila)))
        acao = self._ler_opcao("A = ativar, D = desativar, V = voltar: ", {"A": "A", "D": "D", "V": "V"})
        if acao == "V":
            return
        mudou = self.app.modo_seguro.definir_pelo_administrador(usuario, ativar=acao == "A")
        self._escrever("Modo alterado." if mudou else "O sistema já estava nesse modo.")

    def _simulacao(self) -> None:
        """Controla a bolsa SIMULADA para demonstrar falhas (não existe em produção)."""
        self._autorizar(Permissao.GERIR_PARAMETROS)
        bolsa = self.app.simulacao.bolsa
        self._escrever("Bolsa simulada: %s; política de execução: %s." % (
            "FORA DO AR" if bolsa.comportamento.fora_do_ar else "no ar", bolsa.politica.value))
        acao = self._ler_opcao("F = derrubar, R = restabelecer, P = mudar política, V = voltar: ",
                               {"F": "F", "R": "R", "P": "P", "V": "V"})
        if acao == "F":
            bolsa.comportamento.derrubar()
        elif acao == "R":
            bolsa.comportamento.restabelecer()
        elif acao == "P":
            bolsa.configurar(politica=self._ler_opcao(
                "Política (TOTAL, PARCIAL, SEM_EXECUCAO, REJEITAR): ",
                {p: p for p in ("TOTAL", "PARCIAL", "SEM_EXECUCAO", "REJEITAR")}))
        if acao != "V":
            _log.info("simulacao da bolsa alterada acao=%s", acao)
            self._escrever("Simulação atualizada.")

    # ================================================================== comandos do Analista de Risco
    def _ordens_rejeitadas(self) -> None:
        usuario = self._autorizar(Permissao.ACOMPANHAR_ORDENS_RISCO)
        lista = self.app.administracao.ordens_rejeitadas(usuario)
        if not lista:
            self._escrever("Nenhuma ordem rejeitada.")
            return
        self._escrever("%5s %6s %-7s %-6s %6s  %s" % ("Nº", "Invest.", "Ativo", "Lado", "Qtd", "Motivo"))
        for r in lista:
            o = r.ordem
            self._escrever("%5d %6d %-7s %-6s %6d  %s" % (o.id, o.investidor_id, o.ticker, o.lado.value, o.quantidade,
                                                         r.descricao))

    def _painel(self) -> None:
        usuario = self._autorizar(Permissao.ACOMPANHAR_ORDENS_RISCO)
        painel = self.app.administracao.painel(usuario)
        self._escrever("Modo: %s (política: %s). Fila: %s" % (painel.modo, painel.politica, _fila(painel.fila)))

    # ================================================================== comandos do Auditor
    def _consultar_auditoria(self) -> None:
        usuario = self._autorizar(Permissao.CONSULTAR_AUDITORIA)
        correlacao = self._ler("ID de correlação (em branco = todos): ") or None
        registros = self.app.auditoria.consultar(usuario, correlacao_id=correlacao, limite=30)
        for r in registros:
            self._escrever("%5d %s %-24s %-8s usuário=%s corr=%s %s" % (
                r.id, r.ocorrido_em, r.acao, r.resultado, r.usuario_id if r.usuario_id is not None else "sistema",
                r.correlacao_id[:12], (r.detalhe or "")[:80]))
        if not registros:
            self._escrever("Nenhum registro encontrado.")

    def _verificar_auditoria(self) -> None:
        usuario = self._autorizar(Permissao.CONSULTAR_AUDITORIA)
        r = self.app.verificador_auditoria.verificar(usuario)
        if r.integra:
            self._escrever("Trilha íntegra: %d registros verificados." % r.total_verificados)
        else:
            self._escrever("ATENÇÃO: trilha adulterada a partir do registro %s (%s)." % (
                r.primeiro_registro_invalido, r.motivo))

    def _menu(self, titulo: str, opcoes: list[Opcao], rotulo_saida: str = "Voltar") -> None:
        while True:
            self._escrever("\n--- %s ---" % titulo)
            for numero, opcao in enumerate(opcoes, start=1):
                self._escrever("%d - %s" % (numero, opcao.rotulo))
            self._escrever("0 - %s" % rotulo_saida)
            escolha = self._ler("Opção: ")
            if escolha == "0":
                return
            if not _INTEIRO.match(escolha) or not 1 <= int(escolha) <= len(opcoes):
                self._escrever("Opção inválida.")
                continue
            self._executar_comando(opcoes[int(escolha) - 1].acao)

    def _executar_comando(self, acao: Callable[[], None]) -> None:
        try:
            acao()
        except SessaoEncerrada:
            raise
        except EntradaInvalida as erro:
            self._escrever(str(erro))
        except SentinelError as erro:
            self._escrever(erro.mensagem_usuario)
        except (EOFError, KeyboardInterrupt):
            raise
        except Exception:  # nada de stack trace na tela (RNF05)
            correlacao = uuid.uuid4().hex[:12]
            _log.exception("erro inesperado na interface correlacao=%s", correlacao)
            self._escrever("Não foi possível concluir a operação. Código para o suporte: %s" % correlacao)

    # ================================================================== entrada e saída
    def _escrever(self, texto: str) -> None:
        self._saida(texto)

    def _ler(self, rotulo: str) -> str:
        return self._entrada(rotulo).strip()

    def _ler_inteiro(self, rotulo: str, minimo: int = 1, maximo: int = 999_999_999) -> int:
        texto = self._ler(rotulo)
        if not _INTEIRO.match(texto) or not minimo <= int(texto) <= maximo:
            raise EntradaInvalida("Informe um número inteiro entre %d e %d." % (minimo, maximo))
        return int(texto)

    def _ler_centavos(self, rotulo: str) -> int:
        """'35,50' ou '35.50' -> 3550. Sem float e sem separador de milhar."""
        texto = self._ler(rotulo)
        casado = _DINHEIRO.match(texto)
        if not casado:
            raise EntradaInvalida("Valor inválido. Use o formato 35,50.")
        reais, centavos = casado.group(1), (casado.group(2) or "0").ljust(2, "0")
        valor = int(reais) * 100 + int(centavos)
        if valor <= 0:
            raise EntradaInvalida("O valor deve ser maior que zero.")
        return valor

    def _ler_opcao(self, rotulo: str, validas: dict[str, str]) -> str:
        """Lista de valores permitidos (allowlist): devolve o valor associado à opção digitada."""
        texto = self._ler(rotulo).upper()
        if texto not in validas:
            raise EntradaInvalida("Opção inválida. Use: %s." % ", ".join(validas))
        return validas[texto]

    def _confirmar(self, rotulo: str) -> bool:
        return self._ler(rotulo + " (s/n): ").lower() in ("s", "sim")

    def _validar_ticker(self, texto: str) -> str:
        try:
            return normalizar_ticker(texto)
        except SentinelError:
            raise EntradaInvalida("Código de ativo inválido (ex.: PETR4, BOVA11).") from None

    def _ler_ticker(self) -> str:
        return self._validar_ticker(self._ler("Ativo (ex.: PETR4): "))

    def _ler_opcional_opcao(self, rotulo: str, validas: dict) -> object:
        texto = self._ler(rotulo).upper()
        if not texto:
            return None
        if texto not in validas:
            raise EntradaInvalida("Opção inválida.")
        return validas[texto]

    def _ler_data_opcional(self, rotulo: str) -> date | None:
        texto = self._ler(rotulo)
        if not texto:
            return None
        casado = _DATA.match(texto)
        try:
            if not casado:
                raise ValueError
            return date(int(casado.group(3)), int(casado.group(2)), int(casado.group(1)))
        except ValueError:
            raise EntradaInvalida("Data inválida. Use dd/mm/aaaa.") from None


def _fila(contagem: dict[str, int]) -> str:
    return "%d pendente(s), %d em processamento, %d concluída(s)" % (
        contagem.get("PENDENTE", 0), contagem.get("PROCESSANDO", 0), contagem.get("CONCLUIDA", 0))


def _variacao(bps: int) -> str:
    sinal = "+" if bps > 0 else "-" if bps < 0 else ""
    inteiro, resto = divmod(abs(bps), 100)
    return "%s%d,%02d%%" % (sinal, inteiro, resto)
