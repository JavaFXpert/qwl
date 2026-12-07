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
(SERVICE,) = BLUEPRINT["services"]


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


def test_the_deployed_service_simulates_only_and_needs_keys():
    env = {v["key"]: v for v in SERVICE["envVars"]}
    assert env["QWL_SERVICE_HARDWARE"]["value"] == "0"
    assert env["QWL_SERVICE_REQUIRE_KEYS"]["value"] == "1" and env_of_image()["QWL_SERVICE_REQUIRE_KEYS"] == "1"
    assert env["QWL_SERVICE_PLANNER_KEYS"].get("sync") is False                    # set in the dashboard, never here
    assert not any(k.startswith("QISKIT_IBM") for k in env)                         # no IBM account in phase 1
    assert env_of_image()["QWL_SERVICE_HOST"] == "0.0.0.0"


def test_every_workload_baked_in_is_registered_under_its_own_name():
    baked = {destination.rsplit("/", 1)[-1]: sources for sources, destination in copied()
             if destination.endswith(".qwl.yaml")}
    assert set(baked) == {"maxcut-vqe.qwl.yaml"}
    (source,) = baked["maxcut-vqe.qwl.yaml"]
    assert yaml.safe_load((ROOT / source).read_text())["name"] == "maxcut-vqe"
    lib = [sources for sources, destination in copied() if destination == "/app/workloads/lib/"]
    assert lib == [["examples/lib/__init__.py", "examples/lib/maxcut.py"]]


def test_the_entrypoint_drops_root_before_starting_the_service():
    script = (ROOT / "service" / "docker-entrypoint.sh").read_text()
    assert script.startswith("#!/bin/sh") and "setpriv --reuid=qwl --regid=qwl" in script
    assert re.search(r"^ENTRYPOINT \[\"qwl-service-entrypoint\"\]$", DOCKERFILE, re.M)
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert {".git", "**/.qwl", "tests", "service/tests"} <= set(ignored)
