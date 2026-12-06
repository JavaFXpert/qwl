"""An HTTP service that runs registered QWL workloads: on a simulator at once, on an IBM quantum computer only
with the approval code of a plan a person reviewed.

Start it with ``uvicorn --factory qwl_service.app:create_app`` (one worker), or ``python -m qwl_service``.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .config import PINS, Config, redact
from .engine import BACKEND, CliEngine, EngineError, public
from .store import FINISHED, Runs, Workloads, now

log = logging.getLogger("qwl_service")

HARDWARE_OFF = ("this service does not contact IBM: hardware is switched off. Whoever runs the service turns it on "
                "with QWL_SERVICE_HARDWARE=1. Simulations need no IBM account.")
NO_CODE = ("refused: a run on a quantum computer needs the approval_code of its plan. Ask for the plan with "
           "POST /workloads/{name}/plan with the same inputs and backend, have a person review it, and submit "
           "with the code it gives only once they approve. This service never makes or guesses a code.")
REFRESH_AFTER = 5.0       # seconds: a GET of a run asks IBM again only if the last look is older than this


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")     # a workload or code in a request is refused, never read
    inputs: dict[str, Any] = Field(default_factory=dict)


class SimulateBody(_Body):
    simulator: str = "ideal"
    seed: int | None = Field(default=None, ge=0, lt=2 ** 32)


class PlanBody(_Body):
    backend: str


class RunBody(_Body):
    backend: str
    approval_code: str | None = None


class Service:
    """What the endpoints share: the configuration, the engine, the workloads and the run records."""

    def __init__(self, config: Config, engine):
        self.config, self.engine = config, engine
        self.workloads, self.runs = Workloads(config.workloads), Runs(config.home)
        self._locks: dict[str, asyncio.Lock] = {}

    def workload(self, name: str):
        path = self.workloads.path(name)
        if path is None:
            raise HTTPException(404, f"no registered workload '{name}'")
        return path

    def hardware(self):
        if not self.config.hardware:
            raise HTTPException(403, HARDWARE_OFF)

    @staticmethod
    def backend(name: str) -> str:
        if name == "least_busy" or not BACKEND.fullmatch(name or ""):
            raise HTTPException(422, f"'{name}' is not a backend name: name the machine, such as ibm_chicago "
                                     "(least_busy is not accepted, because a plan approves one machine)")
        return name

    async def refresh(self, run_id: str) -> dict:
        """Ask QWL where a run stands (it asks IBM, fetches a finished job's result) and keep what it says.
        One look at a run at a time, so that two looks never both carry a run on."""
        lock = self._locks.setdefault(run_id, asyncio.Lock())
        async with lock:
            record = self.runs.load(run_id)
            if record is None or (record.get("state") or {}).get("status") in FINISHED:
                return record
            try:
                state = await self.engine.collect(run_id)
                record.update(state=public(state), last_error=None)
            except EngineError as e:
                record["last_error"] = str(e)
                log.warning("collect %s: %s", run_id, e)
            record["checked_at"], record["checked"] = now(), time.time()
            self.runs.save(record)
            if record["state"].get("status") in FINISHED:
                log.info("run %s %s", run_id, record["state"]["status"])
            return record

    async def collect_pending(self) -> int:
        """One pass of the collector: a look at every run that has not finished. -> how many were looked at."""
        pending = self.runs.pending()
        for record in pending:
            try:
                await self.refresh(record["run_id"])
            except Exception:                   # one bad record does not stop the others
                log.exception("collect %s", record.get("run_id"))
        return len(pending)

    async def collector(self):
        while True:
            await asyncio.sleep(self.config.collect_interval)
            await self.collect_pending()


def _view(record: dict) -> dict:
    state = {k: v for k, v in (record.get("state") or {}).items() if k != "next"}
    return {**state, "run_id": record["run_id"], "workload": record["workload"], "backend": record["backend"],
            "inputs": record.get("inputs"), "approval_code": record.get("approval_code"),
            "submitted_at": record.get("submitted_at"), "checked_at": record.get("checked_at"),
            **({"last_error": record["last_error"]} if record.get("last_error") else {})}


@contextlib.contextmanager
def _only_service(home):
    """One service per QWL home: two would look at the same runs at once."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / "service.lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"another QWL service is already using {home}") from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def create_app(config: Config | None = None, engine=None) -> FastAPI:
    config = config or Config.from_env()
    service = Service(config, engine or CliEngine(config))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        with _only_service(config.home):
            task = asyncio.create_task(service.collector()) if config.hardware else None
            log.info("QWL service %s: workloads in %s, home %s, hardware %s", __version__, config.workloads,
                     config.home, "on" if config.hardware else "off")
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(title="QWL workload service", version=__version__, lifespan=lifespan)
    app.state.service = service

    @app.exception_handler(EngineError)
    async def engine_error(request: Request, e: EngineError):
        return JSONResponse({"error": str(e), **({"detail": e.detail} if e.detail else {})}, status_code=e.status)

    @app.get("/health")
    async def health():
        """Whether the service can simulate and whether an IBM account is set up, without revealing it."""
        status = await service.engine.status()
        found = {"qwl": status.get("qwl"), **(status.get("packages") or {})}
        differ = {p: {"expected": v, "installed": found.get(p)} for p, v in PINS.items() if found.get(p) != v}
        body = {"ok": bool(status.get("can_simulate")), "service": __version__, "hardware_enabled": config.hardware,
                "can_simulate": status.get("can_simulate"), "ibm_set_up": status.get("ibm_set_up"),
                "ibm_account": status.get("ibm_account"), "qwl": status.get("qwl"), "packages": status.get("packages"),
                "pins_match": not differ, **({"pin_differences": differ} if differ else {}),
                "ibm_hosts": status.get("ibm_hosts"), "workloads": len(service.workloads.describe()),
                "runs_pending": len(service.runs.pending())}
        return JSONResponse(redact(body), status_code=200 if body["ok"] else 503)

    @app.get("/workloads")
    async def workloads():
        return {"workloads": service.workloads.describe()}

    @app.post("/workloads/{name}/validate")
    async def validate(name: str, body: _Body | None = None):
        body = body or _Body()
        return public(await service.engine.validate(service.workload(name), body.inputs))

    @app.post("/workloads/{name}/simulate")
    async def simulate(name: str, body: SimulateBody | None = None):
        body = body or SimulateBody()
        state = await service.engine.simulate(service.workload(name), body.inputs, body.simulator, body.seed)
        return {k: v for k, v in public(state).items() if k != "next"}

    @app.post("/workloads/{name}/plan")
    async def plan(name: str, body: PlanBody):
        path = service.workload(name)
        service.hardware()
        found = public(await service.engine.plan(path, body.inputs, service.backend(body.backend)))
        if found.get("approval_code"):
            found["next"] = (f"Show this plan to a person. Only once they approve it, POST /workloads/{name}/runs "
                             "with the same inputs and backend and this approval_code.")
            return found
        return JSONResponse(found, status_code=409 if "refused" in found else 422)

    @app.post("/workloads/{name}/runs", status_code=202)
    async def submit(name: str, body: RunBody):
        path = service.workload(name)
        service.hardware()
        if not body.approval_code:
            raise HTTPException(403, NO_CODE.replace("{name}", name))
        backend = service.backend(body.backend)
        # The machine as it is now, not as it was when the plan was made.
        machines = {b["name"]: b for b in await service.engine.backends()}
        machine = machines.get(backend)
        if machine is None:
            raise HTTPException(409, f"{backend} is not among the backends this IBM account can use now")
        if not machine.get("operational"):
            raise HTTPException(409, f"{backend} is not operational now (status '{machine.get('status')}'); "
                                     "nothing was submitted")
        state = await service.engine.submit(path, body.inputs, backend, body.approval_code)
        record = {"run_id": state["run_id"], "workload": name, "backend": backend, "inputs": body.inputs,
                  "approval_code": body.approval_code, "submitted_at": now(), "checked_at": now(),
                  "checked": time.time(), "state": public(state),
                  "queue_at_submit": {k: machine.get(k) for k in ("pending_jobs", "status")}}
        service.runs.save(record)
        log.info("submitted %s: workload %s on %s, status %s", state["run_id"], name, backend, state.get("status"))
        return _view(record)

    @app.get("/runs")
    async def runs():
        return {"runs": [{k: v for k, v in _view(r).items() if k not in ("outputs", "expectations")}
                         for r in service.runs.all()]}

    @app.get("/runs/{run_id}")
    async def run(run_id: str):
        record = service.runs.load(run_id)
        if record is None:
            raise HTTPException(404, f"no run '{run_id}' was submitted by this service")
        unfinished = (record.get("state") or {}).get("status") not in FINISHED
        if unfinished and config.hardware and time.time() - (record.get("checked") or 0) > REFRESH_AFTER:
            record = await service.refresh(run_id)
        view = _view(record)
        if unfinished and not config.hardware:
            view["note"] = "not checked: " + HARDWARE_OFF
        return redact(view)

    @app.get("/backends")
    async def backends():
        service.hardware()
        return {"backends": await service.engine.backends()}

    return app
