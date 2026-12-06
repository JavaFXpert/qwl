"""Shared set-up: the tests never use the IBM Quantum key of the machine they run on, and never reach IBM."""

import pytest


@pytest.fixture(autouse=True)
def no_ibm_key(monkeypatch):
    """Hide IBM credentials held in the environment; a test that needs a key sets a stand-in itself."""
    for name in ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE", "QISKIT_IBM_CHANNEL", "QISKIT_IBM_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Whatever a test or a process it starts tries to reach is sent to a port nobody listens on, so a mistake
    in a test cannot contact IBM. (A test with a stand-in key would otherwise try to sign in with it.)"""
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def own_wheel_cache(tmp_path_factory, monkeypatch):
    """Wheels a managed workflow would upload are kept in a folder of the test, and worked out afresh."""
    from qwl import wheels

    monkeypatch.setenv("QWL_WHEEL_CACHE", str(tmp_path_factory.mktemp("wheel-cache")))
    monkeypatch.delenv("QWL_WHEELHOUSE", raising=False)
    monkeypatch.delenv("QWL_IGNORE_CONFLICTS", raising=False)
    monkeypatch.setattr(wheels, "_MEMO", {})
