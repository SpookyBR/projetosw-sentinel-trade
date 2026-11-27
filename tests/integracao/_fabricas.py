"""Apoio aos testes de integração: relógio controlado e criação rápida de dados."""
from datetime import datetime, timedelta, timezone

from sentinel.dominio.ordem import OrdemCompra
from sentinel.repositorios.usuario_repositorio import UsuarioRepositorio

AGORA = datetime(2026, 11, 10, 12, 0, 0, tzinfo=timezone.utc)
HASH_FALSO = "scrypt$teste"  # só para testes de repositório; os testes de autenticação usam hash de verdade


class Relogio:
    """Relógio que só anda quando o teste manda. É chamável, como o `relogio` dos serviços."""

    def __init__(self, inicio: datetime = AGORA) -> None:
        self.agora = inicio

    def __call__(self) -> datetime:
        return self.agora

    def avancar(self, **tempo) -> None:
        self.agora += timedelta(**tempo)


def novo_usuario(conn, email="ana@orion.example", perfil="INVESTIDOR", nome="Ana"):
    return UsuarioRepositorio(conn).inserir(nome, email, HASH_FALSO, perfil, AGORA)


def nova_ordem_compra(investidor_id, chave="k1", ticker="PETR4", quantidade=100, preco=3500):
    return OrdemCompra(investidor_id, ticker, quantidade, "LIMITE", chave, preco)
