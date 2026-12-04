"""Harness Python do Alfred.

Os subpacotes são carregados sob demanda; este inicializador não importa
módulos de outras tarefas para que o pacote seja importável em qualquer
estágio do backlog.
"""

__version__ = "0.1.0"
CONTRACT_VERSION = "1.1"
TRANSPORT_SCHEMA_VERSION = 2

__all__ = ["__version__", "CONTRACT_VERSION", "TRANSPORT_SCHEMA_VERSION"]
