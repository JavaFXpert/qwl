"""An HTTP service that runs registered QWL workloads: on a simulator (at once, or queued and followed by its
run ID), on an IBM quantum computer only with a plan that a named approver approved, once.

Start it with ``uvicorn --factory qwl_service.app:create_app`` (one worker), or ``python -m qwl_service``.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import fcntl
import logging
import secrets
import time
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .auth import Caller, Keys
from .config import PINS, Config, redact
from .engine import APPROVAL_CODE, BACKEND, SIMULATOR, CliEngine, EngineError, public, set_arguments
from .store import FINISHED, SIMULATION, Approvals, Runs, Workloads, now

log = logging.getLogger("qwl_service")

HARDWARE_OFF = ("this service does not contact IBM: hardware is switched off. Whoever runs the service turns it on "
                "with QWL_SERVICE_HARDWARE=1. Simulations need no IBM account.")
NO_CODE = ("refused: a run on a quantum computer needs the approval_code of its plan, or the code of a template a "
           "person approved (template). Ask for the plan with POST /workloads/{name}/plan with the same inputs and "
           "backend; a person with an approver key reviews it and approves it with POST /plans/CODE/approve; then "
           "submit with that code. GET /templates lists the approved templates. This service never makes or "
           "guesses a code.")
BUSY = ("this service runs one hardware run at a time, and run {run_id} is still going ({status}). Try again once it "
        "has finished: GET /runs/{run_id} follows it.")
INTERRUPTED = ("the run's script stopped before the run ended (most likely a restart or a deploy of the service). "
               "Jobs already at IBM finish there. The service does not continue it on its own: a person can, from a "
               "shell on the service, with: qwl collect {run_id} --resume --home $QWL_HOME")
NO_APPROVERS = ("QWL_SERVICE_HARDWARE=1 needs at least one approver key in QWL_SERVICE_APPROVER_KEYS: a run on a "
                "quantum computer is approved by a named person. Make a key with: python -m qwl_service new-key NAME")
REFRESH_AFTER = 5.0       # seconds: a GET of a run asks IBM again only if the last look is older than this
SPENT = ("used", "submitting")
NO_KEYS = ("QWL_SERVICE_REQUIRE_KEYS=1 needs at least one key in QWL_SERVICE_PLANNER_KEYS or "
           "QWL_SERVICE_APPROVER_KEYS: a service on a public address is not left open. Make a key with: "
           "python -m qwl_service new-key NAME")
# What QWL's record of a simulation says that the service's own record says already, or that is always empty.
SAID_ALREADY = ("name", "backend", "started", "finished")
RESTARTED = ("the service stopped (a restart or a deploy) while this simulation was running, and nothing of it was "
             "kept: ask for it again")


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
    template: str | None = None         # instead of approval_code: the code of a template a person approved


class RevokeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cancel: bool = False                # also cancel the jobs of its runs still at IBM


class Service:
    """What the endpoints share: the configuration, the engine, the workloads, plans and run records."""

    def __init__(self, config: Config, engine):
        self.config, self.engine = config, engine
        self.workloads, self.runs, self.approvals = Workloads(config.workloads), Runs(config.home), Approvals(config.home)
        self._locks: dict[str, asyncio.Lock] = {}
        self.queue: asyncio.Queue | None = None       # simulations waiting their turn; made in the event loop
        self.waiting: list[str] = []                  # their run IDs, in order
        self.simulator_task: asyncio.Task | None = None  # the worker that runs them

    # ------------------------------------------------------------------ queued simulations
    def start_queue(self) -> None:
        """Make the queue, and take up the simulations a stopped service left: one still waiting is queued again
        (nothing of it had started); one that was running is marked interrupted, and not started again, in case
        it was what stopped the service."""
        self.queue, self.waiting = asyncio.Queue(), []
        for record in self.runs.simulations():
            if record["state"].get("status") == "queued":
                self.enqueue(record)
            else:
                record["state"] = {"status": "interrupted", "error": RESTARTED}
                record["finished_at"] = now()
                self.runs.save(record)
                log.warning("simulation %s interrupted by a restart", record["run_id"])

    def enqueue(self, record: dict) -> None:
        self.waiting.append(record["run_id"])
        self.queue.put_nowait(record["run_id"])

    async def simulate_one(self, run_id: str) -> None:
        record = self.runs.load(run_id)
        if record is None or record["state"].get("status") != "queued":
            return
        record.update(state={"status": "running"}, started_at=now())
        self.runs.save(record)
        try:
            path = self.workload(record["workload"])
            found = await self.engine.simulate(path, record["inputs"], record["simulator"], record.get("seed"))
            state = {k: v for k, v in public(found).items()
                     if k not in ("next", "run_id", *SAID_ALREADY) and not (k == "jobs" and not v)}
            record.update(state=state, qwl_run_id=found.get("run_id"))
        except HTTPException as e:                   # the workload was taken off the service meanwhile
            record["state"] = {"status": "failed", "error": e.detail}
        except EngineError as e:
            record["state"] = {"status": "failed", "error": str(e), **({"detail": e.detail} if e.detail else {})}
        record["finished_at"] = now()
        self.runs.save(record)
        log.info("simulation %s of %s %s", run_id, record["workload"], record["state"].get("status"))

    async def simulator(self):
        """Runs the queued simulations, one at a time (QWL simulates one workload at a time here anyway)."""
        while True:
            run_id = await self.queue.get()
            try:
                await self.simulate_one(run_id)
            except Exception:                   # one bad record does not stop the queue
                log.exception("simulation %s", run_id)
            finally:
                with contextlib.suppress(ValueError):
                    self.waiting.remove(run_id)

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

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

    def expired(self, record: dict) -> bool:
        return record.get("state") == "approved" and time.time() - record.get("approved", 0) \
            > self.config.approval_hours * 3600

    def approval(self, code: str) -> dict:
        record = self.approvals.load(code) if APPROVAL_CODE.fullmatch(code or "") else None
        if record is None:
            raise HTTPException(404, f"no plan with approval code '{code}': ask for the plan first")
        return record

    async def refresh(self, run_id: str) -> dict:
        """Ask QWL where a run stands (it asks IBM, fetches a finished job's result) and keep what it says.
        One look at a run at a time, so that two looks never both carry a run on."""
        async with self.lock("run:" + run_id):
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

    async def nothing_running(self) -> None:
        """One hardware run at a time: refuse while a run this service submitted has not finished. A run is looked
        at again first, so one that ended since the collector's last look does not hold the next back. Called with
        the 'hardware' lock held, so two submissions cannot both find the service idle."""
        for record in self.runs.pending():
            record = await self.refresh(record["run_id"]) or record
            status = (record.get("state") or {}).get("status")
            if status not in FINISHED:
                raise HTTPException(409, BUSY.format(run_id=record["run_id"], status=status),
                                    headers={"Retry-After": "60"})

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


async def _queue_advice(found: dict, listing: asyncio.Task) -> dict | None:
    """When the planned machine has jobs waiting (or is not ready), say what that means for the wait, and which
    ready machines with enough qubits have fewer jobs waiting now. ``listing`` is the list of backends, asked for
    while the plan was being made; it is not waited for when there is nothing to advise."""
    queue = found.get("queue") or {}
    waiting = queue.get("pending_jobs")
    if not queue.get("checked") or waiting is None or (waiting == 0 and queue.get("ready", True)):
        listing.cancel()
        return None
    name, needed = queue.get("backend"), max([c.get("qubits") or 0 for c in (found.get("circuit_details") or {}).values()]
                                             or [0])
    try:
        machines = await listing
    except EngineError:
        machines = None
    quieter = [{"name": m["name"], "qubits": m.get("qubits"), "pending_jobs": m.get("pending_jobs")}
               for m in machines or [] if m.get("ready") and m.get("name") != name
               and (m.get("qubits") or 0) >= needed and (m.get("pending_jobs") or 0) < waiting][:4]
    note = (f"{name} had {waiting} job(s) waiting when this plan was made"
            + ("" if queue.get("ready", True) else f", and its status is '{queue.get('status')}'")
            + ". IBM reports a job as running while it waits at the machine, so the result can take minutes even "
              "when the circuits run for seconds. ")
    if quieter:
        note += ("Ready machines with fewer jobs waiting now: "
                 + ", ".join(f"{m['name']} ({m['pending_jobs']} waiting)" for m in quieter)
                 + ". An approval is for one machine: to use another, ask for a plan for it.")
    else:
        note += ("No ready machine with enough qubits had fewer jobs waiting." if machines is not None
                 else "The other machines could not be listed.")
    return {"backend": name, "pending_jobs": waiting, "status": queue.get("status"), "note": note, "quieter": quieter}


def _approval_view(record: dict) -> dict:
    keys = ("approval_code", "state", "workload", "backend", "inputs", "planned_by", "planned_at", "approved_by",
            "approved_at", "expires_at", "used_by_run", "used_at")
    return {k: record[k] for k in keys if record.get(k) is not None}


def _simulation_view(record: dict, waiting: list) -> dict:
    state = {k: v for k, v in (record.get("state") or {}).items() if k != "next"}
    view = {**state, "run_id": record["run_id"], "kind": SIMULATION, "workload": record["workload"],
            "simulator": record["simulator"], "inputs": record.get("inputs"),
            **({"seed": record["seed"]} if record.get("seed") is not None and "seed" not in state else {}),
            **{k: record[k] for k in ("submitted_by", "submitted_at", "started_at", "finished_at") if record.get(k)}}
    asked, used = record.get("seed"), state.get("seed")
    if asked is not None and used is not None and used != asked:
        view["seed_note"] = (f"the workload fixes its seed (target.seed: {used}), which every run of it uses: the seed "
                             f"{asked} asked for was not used")
    if state.get("status") == "queued" and record["run_id"] in waiting:
        view["ahead"] = waiting.index(record["run_id"])     # simulations to run before this one
    return view


def _view(record: dict, waiting: list = ()) -> dict:
    if record.get("kind") == SIMULATION:
        return _simulation_view(record, list(waiting))
    state = {k: v for k, v in (record.get("state") or {}).items() if k != "next"}
    view = {**state, "run_id": record["run_id"], "workload": record["workload"], "backend": record["backend"],
            "inputs": record.get("inputs"), "approval_code": record.get("approval_code"),
            **{k: record[k] for k in ("planned_by", "approved_by", "approved_at", "submitted_by") if record.get(k)},
            "submitted_at": record.get("submitted_at"), "checked_at": record.get("checked_at"),
            **({"last_error": record["last_error"]} if record.get("last_error") else {})}
    if record.get("template"):          # QWL's own account of it (budget reserved, settled), with the code
        view["template"] = {**(state.get("template") or {}), "code": record["template"]}
    if state.get("status") == "interrupted":
        view["note"] = INTERRUPTED.format(run_id=record["run_id"])
    return view


def _brief(view: dict) -> dict:
    """A run as GET /runs lists it: without its outputs, expectations and optimizer steps (GET /runs/{id} has them)."""
    out = {k: v for k, v in view.items() if k not in ("outputs", "expectations")}
    if isinstance(out.get("minimize"), dict):
        out["minimize"] = {task: {k: v for k, v in (loop or {}).items() if k != "steps"}
                           for task, loop in out["minimize"].items()}
    return out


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
    keys = Keys(config.planner_keys, config.approver_keys)
    if config.hardware and not keys.approvers:
        raise RuntimeError(NO_APPROVERS)
    if config.require_keys and not keys.enabled:
        raise RuntimeError(NO_KEYS)
    service = Service(config, engine or CliEngine(config))

    def caller(authorization: str | None = Header(default=None)) -> Caller:
        """The caller, from 'Authorization: Bearer KEY'. A service without keys is open (and simulates only)."""
        if not keys.enabled:
            return Caller("anonymous", "open")
        scheme, _, key = (authorization or "").partition(" ")
        found = keys.identify(key.strip()) if scheme.lower() == "bearer" else None
        if found is None:
            raise HTTPException(401, "a valid API key is needed: send 'Authorization: Bearer KEY'",
                                headers={"WWW-Authenticate": "Bearer"})
        return found

    def approver(who: Caller = Depends(caller)) -> Caller:
        if who.role != "approver":
            raise HTTPException(403, "only a person with an approver key may approve a plan")
        return who

    @contextlib.asynccontextmanager
    async def lifespan(app):
        with _only_service(config.home):
            service.start_queue()
            simulator = service.simulator_task = asyncio.create_task(service.simulator())
            task = asyncio.create_task(service.collector()) if config.hardware else None
            log.info("QWL service %s: workloads in %s, home %s, hardware %s, %d planner and %d approver key(s)",
                     __version__, config.workloads, config.home, "on" if config.hardware else "off",
                     len(keys.planners), len(keys.approvers))
            try:
                yield
            finally:
                for each in (simulator, task):
                    if each:
                        each.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await each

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
                "keys_required": keys.enabled, "can_simulate": status.get("can_simulate"),
                "ibm_set_up": status.get("ibm_set_up"),
                "ibm_account": status.get("ibm_account"), "qwl": status.get("qwl"), "packages": status.get("packages"),
                "pins_match": not differ, **({"pin_differences": differ} if differ else {}),
                "ibm_hosts": status.get("ibm_hosts"), "workloads": len(service.workloads.describe()),
                "runs_pending": len(service.runs.pending()), "simulations_waiting": len(service.waiting)}
        return JSONResponse(redact(body), status_code=200 if body["ok"] else 503)

    @app.get("/whoami")
    async def whoami(who: Caller = Depends(caller)):
        """The name and role of the key that asked: for a person checking their keys. Does nothing else."""
        return {"name": who.name, "role": who.role}

    @app.get("/live")
    async def live():
        """For a host's frequent health check: the service answers and its simulation queue is running. Starts no
        qwl process and contacts nobody (GET /health asks qwl about versions and the account, about 1 s)."""
        task = service.simulator_task
        if task is None or task.done():
            return JSONResponse({"ok": False, "error": "the simulation queue is not running: restart the service"},
                                status_code=503)
        return {"ok": True, "simulations_waiting": len(service.waiting)}

    @app.get("/workloads")
    async def workloads(who: Caller = Depends(caller)):
        return {"workloads": service.workloads.describe()}

    @app.post("/workloads/{name}/validate")
    async def validate(name: str, body: _Body | None = None, who: Caller = Depends(caller)):
        body = body or _Body()
        return public(await service.engine.validate(service.workload(name), body.inputs))

    @app.post("/workloads/{name}/simulate")
    async def simulate(name: str, body: SimulateBody | None = None, who: Caller = Depends(caller)):
        body = body or SimulateBody()
        state = await service.engine.simulate(service.workload(name), body.inputs, body.simulator, body.seed)
        return {k: v for k, v in public(state).items() if k != "next"}

    @app.post("/workloads/{name}/simulations", status_code=202)
    async def queue_simulation(name: str, body: SimulateBody | None = None, who: Caller = Depends(caller)):
        """Queue a simulation and answer at once with its run ID; GET /runs/{run_id} follows it to its result.
        For a client that should not hold a request open while a workload runs (a web app behind a proxy)."""
        body = body or SimulateBody()
        service.workload(name)
        if not SIMULATOR.fullmatch(body.simulator or ""):
            raise HTTPException(422, f"'{body.simulator}' is not a simulator: use ideal, aer, or a fake backend "
                                     "such as FakeManilaV2")
        set_arguments(body.inputs)                    # inputs qwl cannot be given are refused now, not later
        if len(service.waiting) >= config.queue_limit:
            raise HTTPException(429, f"{len(service.waiting)} simulations are queued or running already, the most "
                                     "this service takes at once (QWL_SERVICE_QUEUE_LIMIT): ask again later",
                                headers={"Retry-After": "30"})
        record = {"run_id": f"sim-{secrets.token_hex(8)}", "kind": SIMULATION, "workload": name,
                  "inputs": body.inputs, "simulator": body.simulator, "seed": body.seed, "submitted_by": who.name,
                  "submitted_at": now(), "queued": time.time(), "state": {"status": "queued"}}
        service.runs.save(record)
        service.enqueue(record)
        return {**_view(record, service.waiting),
                "next": f"GET /runs/{record['run_id']} until its status is completed, failed or interrupted"}

    @app.post("/workloads/{name}/plan")
    async def plan(name: str, body: PlanBody, who: Caller = Depends(caller)):
        path = service.workload(name)
        service.hardware()
        backend = service.backend(body.backend)
        listing = asyncio.create_task(service.engine.backends())     # for advice about the queue, if needed
        try:
            found = public(await service.engine.plan(path, body.inputs, backend))
        except BaseException:
            listing.cancel()
            raise
        code = found.get("approval_code")
        if not code:
            listing.cancel()
            return JSONResponse(found, status_code=409 if "refused" in found else 422)
        advice = await _queue_advice(found, listing)
        if advice:
            found["queue_advice"] = advice
        async with service.lock("code:" + code):
            record = service.approvals.load(code)
            if record is None or record["state"] in SPENT or service.expired(record):
                earlier = (record.get("history") or []) + [_approval_view(record)] if record else []
                record = {"approval_code": code, "workload": name, "backend": backend, "inputs": body.inputs,
                          "state": "planned", "planned_by": who.name, "planned_at": now(), "history": earlier}
            record["plan"] = found              # the same code: the same document, inputs, backend and circuits
            service.approvals.save(record)
        found["approval"] = _approval_view(record)
        found["next"] = (
            f"Show this plan to a person with an approver key (GET /plans/{code}). Only they can approve it, with "
            f"POST /plans/{code}/approve. Then POST /workloads/{name}/runs with the same inputs and backend and "
            f"this approval_code. An approval allows one run, within {config.approval_hours:g} hours."
            + (" Before approving, read queue_advice: the machine has a queue." if advice else "")
            if record["state"] == "planned" else
            f"This plan is approved already; POST /workloads/{name}/runs with the same inputs and backend and this "
            "approval_code to run it, once.")
        return found

    @app.get("/plans")
    async def plans(who: Caller = Depends(caller)):
        service.hardware()
        return {"plans": [_approval_view(r) for r in service.approvals.all()]}

    @app.get("/plans/{code}")
    async def show_plan(code: str, who: Caller = Depends(caller)):
        service.hardware()
        record = service.approval(code)
        return {**_approval_view(record), "expired": service.expired(record), "plan": record.get("plan"),
                "history": record.get("history") or []}

    @app.post("/plans/{code}/approve")
    async def approve(code: str, who: Caller = Depends(approver)):
        service.hardware()
        async with service.lock("code:" + code):
            record = service.approval(code)
            if record["state"] in SPENT:
                raise HTTPException(409, f"this approval was used already (run {record.get('used_by_run')}): "
                                         "ask for the plan again, and approve the new one")
            if record["state"] != "approved" or service.expired(record):
                at = time.time()
                record.update(state="approved", approved_by=who.name, approved_at=now(), approved=at,
                              expires_at=datetime.datetime.fromtimestamp(at + config.approval_hours * 3600)
                              .astimezone().isoformat(timespec="seconds"))
                service.approvals.save(record)
                log.info("plan %s (%s on %s) approved by %s", code, record["workload"], record["backend"], who.name)
        return {**_approval_view(record),
                "next": f"POST /workloads/{record['workload']}/runs with backend {record['backend']}, the same "
                        "inputs and this approval_code. The approval allows one run."}

    @app.post("/workloads/{name}/runs", status_code=202)
    async def submit(name: str, body: RunBody, who: Caller = Depends(caller)):
        path = service.workload(name)
        service.hardware()
        if body.approval_code and body.template:
            raise HTTPException(422, "give an approval_code or a template, not both")
        if body.template:
            return await submit_templated(name, path, body, who)
        if not body.approval_code:
            raise HTTPException(403, NO_CODE.replace("{name}", name))
        if not APPROVAL_CODE.fullmatch(body.approval_code):
            raise HTTPException(403, "an approval code is twelve hexadecimal digits, as the plan gives it")
        backend, code = service.backend(body.backend), body.approval_code
        async with service.lock("hardware"), service.lock("code:" + code):   # one submission at a time
            record = service.approvals.load(code)
            if record is None or record["state"] == "planned":
                raise HTTPException(403, f"refused: plan {code} has not been approved. A person with an approver "
                                         f"key reviews it (GET /plans/{code}) and approves it with "
                                         f"POST /plans/{code}/approve.")
            if record["state"] in SPENT:
                raise HTTPException(409, f"refused: the approval of plan {code} was used already (run "
                                         f"{record.get('used_by_run') or 'of unknown outcome'}). Each approval allows "
                                         "one run: ask for the plan again and have it approved again.")
            if service.expired(record):
                raise HTTPException(403, f"refused: the approval of plan {code} expired at {record.get('expires_at')}."
                                         " Ask for the plan again and have it approved again.")
            if (record["workload"], record["backend"], record["inputs"]) != (name, backend, body.inputs):
                raise HTTPException(409, f"refused: plan {code} was approved for workload {record['workload']} on "
                                         f"{record['backend']} with inputs {record['inputs']}, not for this request")
            await service.nothing_running()     # the approval is still good if this refuses
            # The machine as it is now, not as it was when the plan was made: one question about that machine.
            machine = await service.engine.backend(backend)
            if not machine.get("operational"):
                raise HTTPException(409, f"{backend} is not operational now (status '{machine.get('status')}'); "
                                         "nothing was submitted")
            record.update(state="submitting", submitting_by=who.name, submitting_at=now())
            service.approvals.save(record)      # from here on the approval cannot be used again, whatever happens
            try:
                state = await service.engine.submit(path, body.inputs, backend, code)
            except EngineError as e:
                if e.status != 504:             # QWL refused before submitting: the approval is still good
                    record.update(state="approved", submitting_by=None, submitting_at=None)
                    service.approvals.save(record)
                raise
            record.update(state="used", used_by_run=state["run_id"], used_at=now())
            service.approvals.save(record)
            run = {"run_id": state["run_id"], "workload": name, "backend": backend, "inputs": body.inputs,
                   "approval_code": code, "planned_by": record.get("planned_by"),
                   "approved_by": record["approved_by"], "approved_at": record["approved_at"],
                   "submitted_by": who.name, "submitted_at": now(), "checked_at": now(), "checked": time.time(),
                   "state": public(state), "queue_at_submit": {k: machine.get(k) for k in ("pending_jobs", "status")}}
            service.runs.save(run)
        log.info("submitted %s: workload %s on %s by %s, approved by %s, status %s", state["run_id"], name, backend,
                 who.name, record["approved_by"], state.get("status"))
        return _view(run)

    async def submit_templated(name: str, path, body: RunBody, who: Caller):
        """A run under a template a person approved at a terminal: QWL checks the template covers this workload,
        backend and these inputs, and reserves its budget, before anything reaches IBM. The planner's key is
        enough: the template is the person's approval."""
        if not APPROVAL_CODE.fullmatch(body.template):
            raise HTTPException(403, "a template's code is twelve hexadecimal digits, as 'qwl template plan' gives it")
        backend = service.backend(body.backend)
        async with service.lock("hardware"):
            await service.nothing_running()
            machine = await service.engine.backend(backend)
            if not machine.get("operational"):
                raise HTTPException(409, f"{backend} is not operational now (status '{machine.get('status')}'); "
                                         "nothing was submitted")
            state = await service.engine.submit_templated(path, body.inputs, backend, body.template, who.name)
            run = {"run_id": state["run_id"], "workload": name, "backend": backend, "inputs": body.inputs,
                   "template": body.template, "submitted_by": who.name, "submitted_at": now(),
                   "checked_at": now(), "checked": time.time(), "state": public(state),
                   "queue_at_submit": {k: machine.get(k) for k in ("pending_jobs", "status")}}
            service.runs.save(run)
        log.info("submitted %s: workload %s on %s by %s, under template %s, status %s", state["run_id"], name, backend,
                 who.name, body.template, state.get("status"))
        return _view(run)

    @app.get("/templates")
    async def list_templates(who: Caller = Depends(caller)):
        """The templates a person approved here: state, expiry, machines, input rules, budget and today's use."""
        service.hardware()
        return {"templates": await service.engine.templates()}

    @app.get("/templates/{code}")
    async def show_template(code: str, who: Caller = Depends(caller)):
        service.hardware()
        return await service.engine.template(code)

    @app.post("/templates/{code}/revoke")
    async def revoke_template(code: str, body: RevokeBody | None = None, who: Caller = Depends(approver)):
        """Stop a template now, from anywhere, with an approver's key: nothing more is submitted under it. It only
        takes permission away; approving a template, or resuming one, takes a person at a terminal."""
        service.hardware()
        cancel = bool(body and body.cancel)
        found = await service.engine.revoke_template(code, cancel)
        log.warning("template %s revoked by %s%s", code, who.name, " (its runs' jobs cancelled)" if cancel else "")
        return {**found, "revoked_by": who.name}

    @app.get("/runs")
    async def runs(who: Caller = Depends(caller)):
        return {"runs": [_brief(_view(r, service.waiting)) for r in service.runs.all()]}

    @app.get("/runs/{run_id}")
    async def run(run_id: str, who: Caller = Depends(caller)):
        record = service.runs.load(run_id)
        if record is None:
            raise HTTPException(404, f"no run '{run_id}' was submitted by this service")
        if record.get("kind") == SIMULATION:
            return redact(_view(record, service.waiting))
        unfinished = (record.get("state") or {}).get("status") not in FINISHED
        if unfinished and config.hardware and time.time() - (record.get("checked") or 0) > REFRESH_AFTER:
            record = await service.refresh(run_id)
        view = _view(record)
        if unfinished and not config.hardware:
            view["note"] = "not checked: " + HARDWARE_OFF
        return redact(view)

    @app.get("/backends")
    async def backends(who: Caller = Depends(caller)):
        service.hardware()
        return {"backends": await service.engine.backends()}

    return app
