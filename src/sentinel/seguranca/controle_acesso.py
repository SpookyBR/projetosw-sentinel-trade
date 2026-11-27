"""Controle de acesso por perfil (RN15, RNF01, RNF08).

A verificação é feita nos serviços, no servidor, e não só no menu da interface. Regra de falha segura:
se não for possível provar que o solicitante tem permissão, o acesso é negado.
"""
from __future__ import annotations

import functools
from typing import Callable, TypeVar

from sentinel.dominio.excecoes import AutorizacaoError
from sentinel.dominio.usuario import Perfil, Permissao, Usuario

F = TypeVar("F", bound=Callable)


def exigir_permissao(solicitante: object, permissao: Permissao) -> Usuario:
    """Devolve o solicitante se ele tem a permissão; senão levanta AutorizacaoError."""
    if not isinstance(solicitante, Usuario):
        raise AutorizacaoError("solicitante ausente ou inválido")
    solicitante.exigir_permissao(permissao)
    return solicitante


def exigir_proprio_investidor(solicitante: object, investidor_id: int) -> Usuario:
    """O investidor só acessa os próprios dados (RNF08): o id do solicitante precisa ser o do dono."""
    if not isinstance(solicitante, Usuario):
        raise AutorizacaoError("solicitante ausente ou inválido")
    if solicitante.perfil is not Perfil.INVESTIDOR or solicitante.id != investidor_id:
        raise AutorizacaoError("acesso a dados de outro investidor")
    return solicitante


def requer_permissao(permissao: Permissao) -> Callable[[F], F]:
    """Decorador para métodos de serviço cujo primeiro argumento (depois de `self`) é o solicitante.

    Uso:
        @requer_permissao(Permissao.ENVIAR_ORDEM)
        def enviar_ordem(self, solicitante, ...): ...
    """
    def decorador(funcao: F) -> F:
        @functools.wraps(funcao)
        def envolvido(self, solicitante, *args, **kwargs):
            exigir_permissao(solicitante, permissao)
            return funcao(self, solicitante, *args, **kwargs)
        return envolvido  # type: ignore[return-value]
    return decorador
