"""The demo's entry in render.yaml agrees with the server: its commands, its health check and its settings."""

import pathlib
import re

import pytest

from finance_landscape_demo.config import TEMPLATES, Config

yaml = pytest.importorskip("yaml")
ROOT = pathlib.Path(__file__).resolve().parents[4]
(DEMO,) = [s for s in yaml.safe_load((ROOT / "render.yaml").read_text())["services"]
           if s["name"] == "finance-landscape-demo"]


def test_the_blueprint_builds_and_starts_this_server():
    assert DEMO["type"] == "web" and DEMO["runtime"] == "python"
    requirements = re.search(r"pip install -r (\S+)", DEMO["buildCommand"]).group(1)
    assert (ROOT / requirements).resolve() == ROOT / "apps" / "finance-landscape-demo" / "server" / "requirements.txt"
    folder = re.search(r"cd (\S+) && python -m finance_landscape_demo$", DEMO["startCommand"]).group(1)
    assert (ROOT / folder / "finance_landscape_demo" / "__main__.py").exists()
    assert (ROOT / folder / "finance_landscape_demo").resolve() == \
        pathlib.Path(__file__).resolve().parents[1] / "finance_landscape_demo"
    assert DEMO["healthCheckPath"] == "/api/live"


def test_its_settings_are_the_servers_and_secrets_stay_out_of_the_file():
    named = {v["key"]: v for v in DEMO["envVars"]}
    source = (ROOT / "apps/finance-landscape-demo/server/finance_landscape_demo/config.py").read_text()
    read = set(re.findall(r'"(FINANCE_LANDSCAPE_DEMO_[A-Z_]+)"', source))
    assert set(named) - {"PYTHON_VERSION"} <= read
    for secret in ("FINANCE_LANDSCAPE_DEMO_SERVICE_KEY", "FINANCE_LANDSCAPE_DEMO_PRESENTER", *TEMPLATES.values()):
        assert named[secret] == {"key": secret, "sync": False}
    assert named["FINANCE_LANDSCAPE_DEMO_SECRET"].get("generateValue") is True
    assert "value" not in named["FINANCE_LANDSCAPE_DEMO_SECRET"]
    config = Config.from_env({v["key"]: v["value"] for v in DEMO["envVars"] if "value" in v})
    assert config.service_url.startswith("https://") and config.behind_proxy and config.secure_cookies
    assert not config.live and config.templates == {}   # until its key and template are set: the recorded runs
