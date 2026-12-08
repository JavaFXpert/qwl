"""The demo's entry in render.yaml agrees with the server: its commands, its health check and its settings."""

import pathlib
import re

import pytest

from portfolio_allocation_demo.config import Config

yaml = pytest.importorskip("yaml")
ROOT = pathlib.Path(__file__).resolve().parents[4]
(DEMO,) = [s for s in yaml.safe_load((ROOT / "render.yaml").read_text())["services"]
           if s["name"] == "portfolio-allocation-demo"]


def test_the_blueprint_builds_and_starts_this_server():
    assert DEMO["type"] == "web" and DEMO["runtime"] == "python"
    requirements = re.search(r"pip install -r (\S+)", DEMO["buildCommand"]).group(1)
    assert (ROOT / requirements).resolve() == ROOT / "apps" / "portfolio-allocation-demo" / "server" / "requirements.txt"
    folder = re.search(r"cd (\S+) && python -m portfolio_allocation_demo$", DEMO["startCommand"]).group(1)
    assert (ROOT / folder / "portfolio_allocation_demo" / "__main__.py").exists()
    assert (ROOT / folder / "portfolio_allocation_demo").resolve() == pathlib.Path(__file__).resolve().parents[1] / "portfolio_allocation_demo"
    assert DEMO["healthCheckPath"] == "/api/live"


def test_its_settings_are_the_servers_and_secrets_stay_out_of_the_file():
    named = {v["key"]: v for v in DEMO["envVars"]}
    read = set(re.findall(r'"(PORTFOLIO_ALLOCATION_DEMO_[A-Z_]+)"', (ROOT / "apps/portfolio-allocation-demo/server/portfolio_allocation_demo/config.py").read_text()))
    assert set(named) - {"PYTHON_VERSION"} <= read
    for secret in ("PORTFOLIO_ALLOCATION_DEMO_SERVICE_KEY", "PORTFOLIO_ALLOCATION_DEMO_PRESENTER"):
        assert named[secret] == {"key": secret, "sync": False}
    assert named["PORTFOLIO_ALLOCATION_DEMO_SECRET"].get("generateValue") is True and "value" not in named["PORTFOLIO_ALLOCATION_DEMO_SECRET"]
    config = Config.from_env({v["key"]: v["value"] for v in DEMO["envVars"] if "value" in v})
    assert config.service_url.startswith("https://") and config.behind_proxy and config.secure_cookies
    assert not config.live                       # until its key is set in the dashboard: the recorded runs
