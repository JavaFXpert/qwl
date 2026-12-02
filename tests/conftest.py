"""Shared set-up: the tests never use the IBM Quantum key of the machine they run on."""

import pytest


@pytest.fixture(autouse=True)
def no_ibm_key(monkeypatch):
    """Hide IBM credentials held in the environment; a test that needs a key sets a stand-in itself."""
    for name in ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE", "QISKIT_IBM_CHANNEL", "QISKIT_IBM_URL"):
        monkeypatch.delenv(name, raising=False)
