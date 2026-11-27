import pytest

from sentinel.infra.banco import carregar_seed, conectar, criar_schema


@pytest.fixture
def conn():
    """Banco novo em memória, com esquema e dados de demonstração, para cada teste."""
    c = conectar()
    criar_schema(c)
    carregar_seed(c)
    yield c
    c.close()
