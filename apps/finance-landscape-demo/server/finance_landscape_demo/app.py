"""The finance-landscape demo's server: it serves the pages, and runs their models through the QWL service for them.

The service's key stays in this server's environment; the pages never see it. Anyone may simulate. Only the
presenter, signed in with a passphrase, may start a run on IBM hardware, and then only under the approval template of
the page's workload, which a person approved at a terminal on the service. The service and QWL check that template
(its machines, its inputs, its budget) before anything reaches IBM; this server adds no way round them, it only
decides whose request to pass on, works out the workload's inputs from the page's model (pages.py), and names the
machine: the one the presenter chose, or the least busy one now. A page follows only the runs this server started
for it, by a signed token.

Without the service's address and key, the pages replay the runs recorded with them (data/{page}.json).
"""

from __future__ import annotations

import collections
import hashlib
import hmac
import logging
import math
import re
import time

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, ValidationError

from . import passphrase
from .config import Config
from .pages import PAGES, Page, recorded_model

log = logging.getLogger("finance_landscape_demo")
COOKIE = "finance_presenter"
PRESENTER_HOURS = 12
TOKEN = re.compile(r"([a-z0-9][a-z0-9_-]{0,127})\.([a-z]{1,16})\.(s|h)\.([0-9a-f]{32})")
FINISHED = ("completed", "failed", "interrupted")
LEAST_BUSY = "least_busy"        # the presenter's choice; never sent on: a run names its machine
MACHINE = re.compile(r"[a-z][a-z0-9_]{1,63}")
MACHINES_FOR = 60                # seconds the list of machines is kept before IBM is asked again
MODELS_KEPT = 200                # the pages' models of the latest hardware runs, to give back to a reloaded page
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passphrase: str


class Window:
    """At most ``limit`` events per key in ``seconds``."""

    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds, self.seen = limit, seconds, collections.defaultdict(collections.deque)

    def wait(self, key) -> int:
        """Seconds until ``key`` may go again; 0 if it may now (which counts as one)."""
        now, seen = time.monotonic(), self.seen[key]
        while seen and now - seen[0] > self.seconds:
            seen.popleft()
        if len(seen) >= self.limit:
            return max(1, math.ceil(self.seconds - (now - seen[0])))
        seen.append(now)
        return 0

    def blocked(self, key) -> int:
        """Like wait, without counting."""
        now, seen = time.monotonic(), self.seen[key]
        while seen and now - seen[0] > self.seconds:
            seen.popleft()
        return max(1, math.ceil(self.seconds - (now - seen[0]))) if len(seen) >= self.limit else 0


def run_view(found: dict, hardware: bool, page: Page) -> dict:
    """What a page is shown of a run: no keys, codes, names or paths, and no message from the service."""
    status = found.get("status")
    view = {"status": status, "kind": "hardware" if hardware else "simulation",
            "backend": found.get("backend") if hardware else found.get("simulator") or "ideal",
            "jobs": [j.get("job_id") for j in found.get("jobs") or [] if j.get("job_id")]}
    for key in ("ahead", "started_at", "finished_at", "submitted_at", "expectations_passed"):
        if found.get(key) is not None:
            view[key] = found[key]
    if isinstance(found.get("outputs"), dict):
        view["outputs"] = {k: found["outputs"][k] for k in page.outputs if k in found["outputs"]}
    usage = found.get("usage")
    if isinstance(usage, dict) and usage.get("qpu_seconds") is not None:
        view["qpu_seconds"] = usage["qpu_seconds"]
    if status == "failed":
        view["error"] = "The run failed. Try again, or try another model."
    elif status == "interrupted":
        view["error"] = ("The run was interrupted when the service restarted." if not hardware else
                         "The run was interrupted; the presenter can have it continued.")
    return view


def create_app(config: Config | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    config = config or Config.from_env()
    app = FastAPI(title="Finance landscape demo", docs_url=None, redoc_url=None, openapi_url=None)
    simulations = Window(config.simulations_per_window, 600)
    me = {}                                  # the name of the demo's key, as the service records it
    listed = {}                              # template -> {"at", "machines"}: the machines a run may use now
    models = collections.OrderedDict()       # run ID -> the page's model it was started from
    failures, all_failures = Window(5, 900), Window(30, 900)
    log.info("Finance landscape demo: %s", config.describe())

    def client() -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=config.service_url or "http://not-set", transport=transport,
                                 timeout=config.timeout,
                                 headers={"Authorization": f"Bearer {config.service_key or ''}"})

    def sign(text: str) -> str:
        return hmac.new(config.secret, text.encode(), hashlib.sha256).hexdigest()

    def fingerprint() -> str:          # a new passphrase signs every presenter out
        return hashlib.sha256((config.presenter or "").encode()).hexdigest()[:16]

    def address(request: Request) -> str:
        if config.behind_proxy:
            forwarded = [a.strip() for a in request.headers.get("x-forwarded-for", "").split(",") if a.strip()]
            if forwarded:
                return forwarded[-1]           # the one the host's proxy added: the others a client can write
        return request.client.host if request.client else "unknown"

    def presenter(request: Request) -> bool:
        value = request.cookies.get(COOKIE) or ""
        expires, _, mac = value.partition(".")
        if not config.presenter or not expires.isdigit() or int(expires) < time.time():
            return False
        return hmac.compare_digest(mac, sign(f"presenter.{expires}.{fingerprint()}"))

    def need_presenter(request: Request):
        if not presenter(request):
            raise HTTPException(403, "Only the presenter can run on IBM hardware. Simulate instead.")

    def need_live():
        if not config.live:
            raise HTTPException(503, "This page is not connected to the service: it replays recorded runs.")

    def the(page: str) -> Page:
        if page not in PAGES:
            raise HTTPException(404, "There is no such page.")
        return PAGES[page]

    def template(page: Page) -> str:
        code = config.template(page.workload)
        if not code:
            raise HTTPException(503, "Hardware runs are not set up for this page.")
        return code

    def token(run_id: str, page: Page, hardware: bool) -> str:
        kind = "h" if hardware else "s"
        return f"{run_id}.{page.name}.{kind}.{sign(f'run.{run_id}.{page.name}.{kind}')[:32]}"

    async def checked(page: Page, request: Request, hardware: bool = False) -> tuple[dict, dict, str | None]:
        """The page's request, checked: -> (the workload's inputs, the page's model, the machine asked for). Only a
        hardware run names a machine."""
        try:
            raw = await request.json()
        except ValueError:
            raise HTTPException(422, "The request is not JSON.") from None
        backend = None
        if hardware and isinstance(raw, dict) and "backend" in raw:
            raw = dict(raw)
            backend = raw.pop("backend")
            if backend is not None and not isinstance(backend, str):
                raise HTTPException(422, "Choose a machine from the list.")
        try:
            body = page.request.model_validate(raw)
        except ValidationError as e:
            raise HTTPException(422, f"The request is not one this page sends: {e.errors()[0]['msg']}") from None
        inputs, model = page.inputs(body)
        return inputs, model, backend

    async def ask(method: str, path: str, **kw) -> httpx.Response:
        try:
            async with client() as c:
                return await c.request(method, path, **kw)
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as e:
            log.warning("the service did not answer %s %s: %s", method, path, type(e).__name__)
            raise HTTPException(502, "The service did not answer. Try again in a minute.") from None

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/live")
    async def live():
        """For the host's health check. Asks nothing of the service."""
        return {"ok": True}

    @app.get("/api/session")
    async def session(request: Request):
        """Whether the pages can run models, whether the presenter is signed in, and the pages hardware is set up for."""
        on = presenter(request)
        ready = config.live and config.presenter
        return {"live": config.live, "presenter": on,
                "hardware": [p.name for p in PAGES.values() if ready and config.template(p.workload)]}

    @app.post("/api/presenter", status_code=204)
    async def sign_in(body: SignIn, request: Request, response: Response):
        if not config.presenter:
            raise HTTPException(503, "No presenter is set up for this page.")
        who = address(request)
        wait = failures.blocked(who) or all_failures.blocked("all")
        if wait:
            raise HTTPException(429, "Too many tries. Wait a while.", headers={"Retry-After": str(wait)})
        if len(body.passphrase) > 256 or not await run_in_threadpool(passphrase.check, body.passphrase,
                                                                      config.presenter):
            failures.wait(who)
            all_failures.wait("all")
            log.warning("a presenter sign-in failed")
            raise HTTPException(401, "That is not the presenter’s passphrase.")
        expires = str(int(time.time()) + PRESENTER_HOURS * 3600)
        response.set_cookie(COOKIE, f"{expires}.{sign(f'presenter.{expires}.{fingerprint()}')}",
                            max_age=PRESENTER_HOURS * 3600, httponly=True, secure=config.secure_cookies,
                            samesite="strict", path="/api")
        log.info("the presenter signed in")

    @app.delete("/api/presenter", status_code=204)
    async def sign_out(response: Response):
        response.delete_cookie(COOKIE, path="/api", secure=config.secure_cookies, httponly=True, samesite="strict")

    async def started(r: httpx.Response, page: Page, hardware: bool) -> dict:
        said = _json(r)
        if r.status_code in (200, 202) and isinstance(said, dict) and said.get("run_id"):
            view = run_view(said, hardware, page)
            return {"run": token(said["run_id"], page, hardware), "status": view["status"], "ahead": view.get("ahead"),
                    "run_id": said["run_id"]}
        detail = str((said or {}).get("detail") or "")[:300] if isinstance(said, dict) else ""
        log.warning("the service refused a %s run: %s %s", "hardware" if hardware else "simulated", r.status_code,
                    detail)
        retry = r.headers.get("retry-after")
        if r.status_code == 429:
            raise HTTPException(429, "The simulator is busy. Try again shortly.",
                                headers={"Retry-After": retry or "30"})
        if hardware and r.status_code == 409:
            raise HTTPException(409, "Another hardware run is going. Try again in a few minutes.",
                                headers={"Retry-After": retry or "60"})
        if hardware and r.status_code == 403:      # the template's reason, unless it speaks of the service's own tools
            if detail and "qwl" not in detail.lower():
                raise HTTPException(403, f"The approved template refused this run: {detail}")
            raise HTTPException(403, "The service refused this run; its log says why.")
        raise HTTPException(502, "The service could not start the run. Try again in a minute.")

    @app.post("/api/{name}/simulations", status_code=202)
    async def simulate(name: str, request: Request, _=Depends(need_live)):
        page = the(name)
        inputs, _model, _backend = await checked(page, request)
        who = address(request)
        wait = simulations.wait(who)
        if wait:
            log.info("simulations limited for %s", who)     # to check which address the host's proxy gives
            raise HTTPException(429, "That is a lot of simulations: wait a few minutes.",
                                headers={"Retry-After": str(wait)})
        r = await ask("POST", f"/workloads/{page.workload}/simulations", json={"inputs": inputs})
        found = await started(r, page, hardware=False)
        found.pop("run_id")
        return found

    async def current(page: Page) -> dict | None:
        """The hardware run of this page that has not finished, if there is one: the service runs one at a time.
        Found by the name of the demo's key among the service's runs, its workload and its inputs."""
        if "name" not in me:
            r = await ask("GET", "/whoami")
            said = _json(r)
            if r.status_code != 200 or not isinstance(said, dict) or not said.get("name"):
                raise HTTPException(502, "The service could not say which runs are this page's.")
            me["name"] = said["name"]
        r = await ask("GET", "/runs")
        said = _json(r)
        if r.status_code != 200 or not isinstance(said, dict):
            raise HTTPException(502, "The service could not list its runs.")
        mine = [run for run in said.get("runs") or [] if isinstance(run, dict) and run.get("kind") != "simulation"
                and run.get("submitted_by") == me["name"] and run.get("workload") == page.workload
                and page.belongs(run.get("inputs")) and run.get("status") not in FINISHED]
        return max(mine, key=lambda run: str(run.get("submitted_at") or "")) if mine else None

    def remember(run_id: str, model: dict):
        models[run_id] = model
        while len(models) > MODELS_KEPT:
            models.popitem(last=False)

    def adopted(page: Page, run: dict) -> dict:
        inputs = run.get("inputs") if isinstance(run.get("inputs"), dict) else {}
        model = models.get(run["run_id"]) or recorded_model(page, config.web, inputs)
        return {"run": token(run["run_id"], page, True), "status": run.get("status"), "backend": run.get("backend"),
                page.setting: inputs.get(page.setting), "model": model}

    async def machines(page: Page, fresh: bool = False) -> list:
        """The machines a hardware run of the page may use now, least busy first: those its template allows (its list,
        or every machine the account can use), that IBM says will run a job now, with enough qubits. Kept a minute."""
        code = template(page)
        kept = listed.get(code)
        if not fresh and kept and time.monotonic() - kept["at"] < MACHINES_FOR:
            return [m for m in kept["machines"] if (m.get("qubits") or 0) >= page.qubits]
        r = await ask("GET", f"/templates/{code}")
        said = _json(r)
        if r.status_code != 200 or not isinstance(said, dict):
            raise HTTPException(502, "The service could not say which machines the template allows.")
        allowed = said.get("backends")
        try:
            r = await ask("GET", "/backends", timeout=config.submit_timeout)
        except httpx.TimeoutException:
            raise HTTPException(504, "IBM Quantum did not list its machines in time. Try again in a minute.") from None
        found = _json(r)
        if r.status_code != 200 or not isinstance(found, dict) or not isinstance(found.get("backends"), list):
            raise HTTPException(502, "The service could not list the machines. Try again in a minute.")
        rows = [m for m in found["backends"] if isinstance(m, dict) and isinstance(m.get("name"), str)
                and MACHINE.fullmatch(m["name"]) and m.get("ready") is True
                and (allowed == "any" or (isinstance(allowed, list) and m["name"] in allowed))]
        rows.sort(key=lambda m: (m.get("pending_jobs") if isinstance(m.get("pending_jobs"), int) else 10 ** 9,
                                 m["name"]))
        listed[code] = {"at": time.monotonic(), "machines": [{"name": m["name"], "pending_jobs": m.get("pending_jobs"),
                                                             "qubits": m.get("qubits")} for m in rows]}
        return [m for m in listed[code]["machines"] if (m.get("qubits") or 0) >= page.qubits]

    @app.get("/api/{name}/machines")
    async def machine_list(name: str, _=Depends(need_live), __=Depends(need_presenter)):
        """The machines the presenter may choose for the page, least busy first."""
        found = await machines(the(name))
        return {"machines": found, "least_busy": found[0]["name"] if found else None}

    async def chosen(page: Page, choice: str | None) -> str:
        """The machine a run names: the least busy now, or the one the presenter chose if it is still usable."""
        choice = choice or LEAST_BUSY
        if choice == LEAST_BUSY:
            found = await machines(page)
            if not found:
                found = await machines(page, fresh=True)
            if not found:
                raise HTTPException(503, "No IBM Quantum machine is taking jobs now. Try again later.")
            return found[0]["name"]
        if not MACHINE.fullmatch(choice):
            raise HTTPException(422, "Choose a machine from the list.")
        if not any(m["name"] == choice for m in await machines(page)) and \
                not any(m["name"] == choice for m in await machines(page, fresh=True)):
            raise HTTPException(409, f"{choice} is not taking jobs now, or is not one this page may use. "
                                     "Choose another, or the least busy.")
        return choice

    @app.post("/api/{name}/hardware-runs", status_code=202)
    async def hardware(name: str, request: Request, _=Depends(need_live), __=Depends(need_presenter)):
        page = the(name)
        code = template(page)
        inputs, model, backend = await checked(page, request, hardware=True)
        machine = await chosen(page, backend)
        try:
            r = await ask("POST", f"/workloads/{page.workload}/runs", timeout=config.submit_timeout,
                          json={"template": code, "backend": machine, "inputs": inputs})
        except httpx.TimeoutException:
            # The service may have started the run and not answered yet: look for it rather than lose it.
            log.warning("the service took more than %.0f s to answer a hardware run; looking for it", config.submit_timeout)
            run = await current(page)
            if run is None:
                raise HTTPException(504, "The service has not said whether the run started. Wait a minute, then "
                                         "reload the page: a run that started is found again.") from None
            remember(run["run_id"], model)
            log.info("the presenter's hardware run was found after the wait: %s", run["run_id"])
            return adopted(page, run)
        found = await started(r, page, hardware=True)
        remember(found.pop("run_id"), model)
        listed.pop(code, None)               # the queues have changed: ask again next time
        log.info("the presenter started a hardware run of the %s page on %s", page.name, machine)
        return {**found, "backend": machine}

    @app.get("/api/{name}/hardware-runs/current")
    async def current_hardware(name: str, _=Depends(need_live), __=Depends(need_presenter)):
        """The page's hardware run that is still going, for a page that lost it or was reloaded."""
        page = the(name)
        run = await current(page)
        if run is None:
            raise HTTPException(404, "No hardware run of this page is going.")
        return adopted(page, run)

    @app.get("/api/runs/{run}")
    async def follow(run: str, _=Depends(need_live)):
        m = TOKEN.fullmatch(run)
        if not m or m.group(2) not in PAGES or not hmac.compare_digest(
                m.group(4), sign(f"run.{m.group(1)}.{m.group(2)}.{m.group(3)}")[:32]):
            raise HTTPException(404, "This page did not start that run.")
        r = await ask("GET", f"/runs/{m.group(1)}")
        said = _json(r)
        if r.status_code == 404:
            raise HTTPException(404, "The service no longer has that run.")
        if r.status_code != 200 or not isinstance(said, dict):
            raise HTTPException(502, "The service could not say how the run stands. Trying again.")
        return run_view(said, m.group(3) == "h", PAGES[m.group(2)])

    @app.get("/api/{name}/budget")
    async def budget(name: str, _=Depends(need_live), __=Depends(need_presenter)):
        """Today's use of the page's hardware template (UTC), for the presenter."""
        code = template(the(name))
        r = await ask("GET", f"/templates/{code}")
        said = _json(r)
        if r.status_code != 200 or not isinstance(said, dict):
            raise HTTPException(502, "The service could not give the budget.")
        limits, today = said.get("budget") or {}, said.get("today") or {}
        return {"state": said.get("state"), "expires": said.get("expires"), "runs": today.get("runs"),
                "seconds": today.get("seconds"), "per_day_runs": limits.get("per_day_runs"),
                "per_day_seconds": limits.get("per_day_seconds"), "per_run_seconds": limits.get("per_run_seconds")}

    app.mount("/", StaticFiles(directory=config.web, html=True), name="page")
    return app


def _json(r: httpx.Response):
    try:
        return r.json()
    except ValueError:
        return None
