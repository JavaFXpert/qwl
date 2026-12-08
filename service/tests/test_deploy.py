"""The files that deploy the service (service/Dockerfile, its entrypoint, render.yaml, .dockerignore) agree with each
other and with the code. Nothing is built or deployed here; the image itself is built and run by hand (README)."""

import pathlib
import re

import yaml

from qwl_service.app import create_app
from qwl_service.config import Config

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "service" / "Dockerfile").read_text()
BLUEPRINT = yaml.safe_load((ROOT / "render.yaml").read_text())
(SERVICE,) = [s for s in BLUEPRINT["services"] if s["name"] == "qwl-service"]   # the demo is beside it


def env_of_image() -> dict:
    found = {}
    for line in re.findall(r"^ENV (.+)$", DOCKERFILE, re.M):
        found.update(dict(pair.split("=", 1) for pair in line.split()))
    return found


def copied() -> list:
    """(sources, destination) of every COPY in the Dockerfile."""
    return [(words[:-1], words[-1]) for words in (line.split() for line in re.findall(r"^COPY (.+)$", DOCKERFILE, re.M))]


def test_the_blueprint_builds_this_dockerfile_from_the_root_of_the_repository():
    assert SERVICE["type"] == "web" and SERVICE["runtime"] == "docker"
    assert (ROOT / SERVICE["dockerfilePath"]).resolve() == ROOT / "service" / "Dockerfile"
    assert (ROOT / SERVICE["dockerContext"]).resolve() == ROOT
    for sources, _ in copied():
        for source in sources:
            assert (ROOT / source).exists(), f"the Dockerfile copies {source}, which is not in the repository"


def test_qwl_home_is_on_the_disk_and_one_instance_uses_it():
    assert SERVICE["disk"]["mountPath"] == env_of_image()["QWL_HOME"]
    assert SERVICE["numInstances"] == 1           # one service per QWL home: a second refuses to start


def test_the_health_check_is_a_route_that_needs_no_key():
    paths = {route.path for route in create_app(Config(workloads=ROOT, home=ROOT / ".qwl-unused"),
                                                engine=object()).routes}
    assert SERVICE["healthCheckPath"] == "/live" and {"/live", "/health"} <= paths


def test_the_deployed_service_needs_keys_and_keeps_secrets_out_of_the_repository():
    env = {v["key"]: v for v in SERVICE["envVars"]}
    assert env["QWL_SERVICE_HARDWARE"]["value"] == "1"
    assert env["QWL_SERVICE_REQUIRE_KEYS"]["value"] == "1" and env_of_image()["QWL_SERVICE_REQUIRE_KEYS"] == "1"
    assert env["QWL_SERVICE_PLANNER_KEYS"].get("sync") is False                    # set in the dashboard, never here
    for secret in ("QISKIT_IBM_TOKEN", "QISKIT_IBM_INSTANCE", "QWL_SERVICE_APPROVER_KEYS"):
        assert "value" not in env.get(secret, {}), secret                          # the dashboard holds them
    text = (ROOT / "render.yaml").read_text()
    assert "QWL_SERVICE_APPROVER_KEYS" in text and "QISKIT_IBM_TOKEN" in text     # named, so a reader knows to set them
    assert env_of_image()["QWL_SERVICE_HOST"] == "0.0.0.0"


def test_every_workload_baked_in_is_registered_under_its_own_name():
    baked = {destination.rsplit("/", 1)[-1]: sources for sources, destination in copied()
             if destination.endswith(".qwl.yaml")}
    assert set(baked) == {"maxcut-vqe.qwl.yaml", "portfolio-selection.qwl.yaml", "amplitude-estimation.qwl.yaml",
                          "quantum-features.qwl.yaml", "trade-settlement.qwl.yaml", "portfolio-allocation.qwl.yaml"}
    for name, (source,) in baked.items():
        assert yaml.safe_load((ROOT / source).read_text())["name"] == name[:-len(".qwl.yaml")]
    lib = [sources for sources, destination in copied() if destination == "/app/workloads/lib/"]
    assert lib == [["examples/lib/__init__.py", "examples/lib/maxcut.py", "examples/lib/portfolio_selection.py",
                    "examples/lib/amplitude_estimation.py", "examples/lib/quantum_features.py",
                    "examples/lib/feature_data.json", "examples/lib/trade_settlement.py",
                    "examples/lib/portfolio_allocation.py"]]


def test_the_entrypoint_drops_root_before_starting_the_service():
    script = (ROOT / "service" / "docker-entrypoint.sh").read_text()
    assert script.startswith("#!/bin/sh") and "setpriv --reuid=qwl --regid=qwl" in script
    assert re.search(r"^ENTRYPOINT \[\"qwl-service-entrypoint\"\]$", DOCKERFILE, re.M)
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert {".git", "**/.qwl", "tests", "service/tests"} <= set(ignored)


def planned(tmp_path, monkeypatch, template):
    """Lay out /app/workloads as the image does, and plan a template there as of the day it was written."""
    import datetime
    import shutil

    from qwl import templates

    for sources, destination in copied():
        if destination.startswith("/app/workloads"):
            target = tmp_path / destination[len("/app/workloads"):].lstrip("/")
            for source in sources:
                path = ROOT / source
                if path.is_dir():
                    shutil.copytree(path, tmp_path, dirs_exist_ok=True)
                else:
                    (target if destination.endswith("/") or len(sources) > 1 else target.parent).mkdir(
                        parents=True, exist_ok=True)
                    shutil.copyfile(path, target / path.name if destination.endswith("/") else target)
    monkeypatch.setenv("QWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(templates, "_today", lambda: datetime.date(2026, 12, 7))
    return templates.plan(tmp_path / template)


def test_the_maxcut_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """Laid out as the image lays out /app/workloads, the MaxCut template plans: nodes 3 to 8 (each a circuit of its
    own, all built), any graph, any machine the account can use, 600 s a run, 1800 s and 6 runs a UTC day. Planning approves
    nothing; a person approves it at a terminal on the service's instance."""
    found = planned(tmp_path, monkeypatch, "maxcut-vqe.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {"nodes": ("structural", {"type": "integer", "min": 3, "max": 8}), "graph": ("run", "any")}
    assert len(found["saved"]) == 6 and found["backends"] == "any"
    assert found["budget"] == {"per_run_seconds": 600, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-06" and found["jobs"] == 31


def test_the_portfolio_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """The portfolio-selection template plans: 4 to 10 assets (each a circuit of its own, all seven built), any menu
    (it reaches only the training, the circuit's parameter values and the scoring), 16 to 128 shots per weight, the
    three confidence levels, a CVaR limit of 0 to 100, any machine, and the MaxCut template's budget. A run is one
    job. Planning approves nothing."""
    found = planned(tmp_path, monkeypatch, "portfolio-selection.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {"assets": ("structural", {"type": "integer", "min": 4, "max": 10}), "menu": ("run", "any"),
                     "shots": ("run", {"type": "integer", "min": 16, "max": 128}),
                     "confidence": ("run", {"one_of": [0.9, 0.95, 0.99]}),
                     "cvar_limit": ("run", {"type": "number", "min": 0, "max": 100})}
    assert len(found["saved"]) == 7 and found["backends"] == "any" and found["jobs"] == 1
    assert found["budget"] == {"per_run_seconds": 600, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-06"


def test_the_amplitude_estimation_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """The amplitude-estimation template plans: one or two scenario qubits (each its own four circuits, all eight
    built), any probabilities and payoffs (they reach only the circuits' parameter values and the classical estimate),
    a bound of 0.01 to 10000, a discount of 1 to 1.5, 64 to 1024 shots per circuit, any machine, 300 s a run and the
    other templates' day. A run is one job. Planning approves nothing."""
    found = planned(tmp_path, monkeypatch, "amplitude-estimation.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {"scenario_qubits": ("structural", {"one_of": [1, 2]}),
                     "probabilities": ("run", "any"), "payoffs": ("run", "any"),
                     "bound": ("run", {"type": "number", "min": 0.01, "max": 10000}),
                     "discount": ("run", {"type": "number", "min": 1, "max": 1.5}),
                     "shots": ("run", {"type": "integer", "min": 64, "max": 1024})}
    assert len(found["saved"]) == 2 and found["backends"] == "any" and found["jobs"] == 1   # one set per shape
    assert found["budget"] == {"per_run_seconds": 300, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-07"


def test_the_quantum_features_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """The quantum-features template plans: the three datasets, a precision of 0.05 or 0.1, any machine, 600 s a run and
    the other templates' day. A run is one job; its one circuit is built and checked once. Planning approves nothing."""
    found = planned(tmp_path, monkeypatch, "quantum-features.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {"dataset": ("run", {"one_of": ["moons", "circles", "xor"]}),
                     "precision": ("run", {"one_of": [0.05, 0.1]})}
    assert len(found["saved"]) == 1 and found["backends"] == "any" and found["jobs"] == 1
    assert found["budget"] == {"per_run_seconds": 600, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-07"


def test_the_trade_settlement_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """The trade-settlement template plans: 3 to 8 trades (each its own circuit, all six built and checked), any ledger,
    16 to 128 shots per strength, any machine, 300 s a run and the other templates' day. Planning approves nothing."""
    found = planned(tmp_path, monkeypatch, "trade-settlement.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {"trade_count": ("structural", {"type": "integer", "min": 3, "max": 8}), "accounts": ("run", "any"),
                     "trades": ("run", "any"), "shots": ("run", {"type": "integer", "min": 16, "max": 128})}
    assert len(found["saved"]) == 6 and found["backends"] == "any" and found["jobs"] == 1
    assert found["budget"] == {"per_run_seconds": 300, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-07"


def test_the_portfolio_allocation_template_covers_what_its_owner_agreed_to(tmp_path, monkeypatch):
    """The portfolio-allocation template plans: one circuit of eight qubits for every case, the case's rules within
    the demo's bounds (the menu, the switches and the scenarios checked by the workload), 256 to 1024 shots per
    circuit, any machine, 600 s a run and the other templates' day. Planning approves nothing."""
    found = planned(tmp_path, monkeypatch, "portfolio-allocation.template.yaml")
    assert found["valid"], found["errors"]
    rules = {i["name"]: (i["kind"], i["rule"]) for i in found["inputs"]}
    assert rules == {
        "menu": ("run", "any"), "sector_cap": ("run", {"type": "integer", "min": 0, "max": 6}),
        "held_cap": ("run", {"type": "integer", "min": 0, "max": 4}), "rebalance": ("run", "any"),
        "fee_rate": ("run", {"type": "number", "min": 0, "max": 0.2}),
        "fixed_fee": ("run", {"type": "number", "min": 0, "max": 10}),
        "risk_model": ("run", {"one_of": ["gaussian", "scenario"]}),
        "confidence": ("run", {"one_of": [0.9, 0.95, 0.99]}), "limit_risk": ("run", "any"),
        "cvar_limit": ("run", {"type": "number", "min": 0, "max": 100}), "scenarios": ("run", "any"),
        "shots": ("run", {"type": "integer", "min": 256, "max": 1024})}
    assert len(found["saved"]) == 1 and found["backends"] == "any" and found["jobs"] == 1
    assert found["budget"] == {"per_run_seconds": 600, "per_day_seconds": 1800, "per_day_runs": 6}
    assert found["expires"] == "2027-01-07"
