"""The portfolio-allocation demo's server: it serves the page, and runs cases through the QWL service for it.

The service's key stays in this server's environment; the page never sees it. Anyone may simulate a case. Only
the presenter, signed in with a passphrase, may start a run on IBM hardware, and then only under the approval
template a person approved at a terminal on the service. The service and QWL check that template (its machines,
its inputs, its budget) before anything reaches IBM; this server adds no way round them, it only decides whose
request to pass on, and which machine it names: the one the presenter chose, or the least busy one now. A page
follows only the runs this server started for it, by a signed token.

Without the service's address and key, the page replays the runs recorded with it (data/recorded.json).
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
from pydantic import BaseModel, ConfigDict, StrictBool, StrictFloat, StrictInt, StrictStr

from . import passphrase
from .config import Config

log = logging.getLogger("portfolio_allocation_demo")
ASSETS, QUBITS = 4, 8              # two qubits an asset: the approved template's one circuit
MAX_PROFIT, MAX_FACTOR, MIN_OWN, MAX_OWN = 15, 10, 0.5, 10      # an asset's bounds, in dollars
SHOTS = (256, 512, 1024)        # per circuit: six circuits in one job
CONFIDENCE = (0.9, 0.95, 0.99)
RISK_MODELS = ("gaussian", "scenario")
MAX_LIMIT, MAX_RATE, MAX_FIXED, MAX_SCENARIOS, MAX_SCENARIO_PROFIT = 100, 0.2, 10, 8, 100
SCENARIOS = [[0.6, 6, 11, 5, 1], [0.25, 3, 4, 3, 2], [0.1, -7, -20, -4, 6], [0.05, -10, -25, -6, -3]]   # the notebook's
COOKIE = "portfolio_presenter"
PRESENTER_HOURS = 12
TOKEN = re.compile(r"([a-z0-9][a-z0-9_-]{0,127})\.(s|h)\.([0-9a-f]{32})")
FINISHED = ("completed", "failed", "interrupted")
LEAST_BUSY = "least_busy"        # the presenter's choice; never sent on: a run names its machine
MACHINE = re.compile(r"[a-z][a-z0-9_]{1,63}")
MACHINES_FOR = 60                # seconds the list of machines is kept before IBM is asked again
OUTPUTS = ("exact", "methods", "per_circuit", "archive", "strengths", "beats_guessing", "budget_share",
           "budget_by_chance")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menu: list
    sector_cap: StrictInt = 6
    held_cap: StrictInt = 4
    rebalance: StrictBool = False
    fee_rate: StrictInt | StrictFloat = 0
    fixed_fee: StrictInt | StrictFloat = 0
    risk_model: StrictStr = "gaussian"
    confidence: StrictFloat = 0.95
    limit_risk: StrictBool = False
    cvar_limit: StrictInt | StrictFloat = 10
    scenarios: list = SCENARIOS
    shots: StrictInt = 1024


class HardwareRun(Case):
    backend: str | None = None       # a machine of the list, or least_busy (the default)


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passphrase: str


def number(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def checked_case(body: Case) -> dict:
    """The inputs of a run, checked here so a stranger's request reaches the service only in the workload's shape and
    within the page's bounds: four assets, each [profit $0 to $15, economy and rates -10 to 10, own risk $0.50 to
    $10], at least one profit above $0; a sector cap of 0 to 6 units, a cap of 1 to 4 assets held; fees of 0 to 20%
    and $0 to $10, and only when rebalancing; either risk model, a confidence of 90, 95 or 99%, a CVaR limit of $0 to
    $100; 1 to 8 scenarios, each a probability and four profits of -$100 to $100, the probabilities adding up to 1;
    256, 512 or 1024 shots per circuit."""
    if len(body.menu) != ASSETS:
        raise HTTPException(422, f"the menu has one row per asset: {ASSETS} rows")
    rows = []
    for row in body.menu:
        if not isinstance(row, list) or len(row) != 4 or not all(number(v) for v in row):
            raise HTTPException(422, "a menu row is four numbers: [profit, economy, rates, own risk]")
        profit, economy, rates, own = row
        if not (0 <= profit <= MAX_PROFIT and -MAX_FACTOR <= economy <= MAX_FACTOR and -MAX_FACTOR <= rates <= MAX_FACTOR
                and MIN_OWN <= own <= MAX_OWN):
            raise HTTPException(422, f"a profit is $0 to ${MAX_PROFIT}, a response to a factor -{MAX_FACTOR} to "
                                     f"{MAX_FACTOR}, and an own risk ${MIN_OWN} to ${MAX_OWN}")
        rows.append([profit, economy, rates, own])
    if not any(r[0] > 0 for r in rows):
        raise HTTPException(422, "at least one asset has a profit above $0")
    if not 0 <= body.sector_cap <= 6:
        raise HTTPException(422, "the sector cap is 0 to 6 units (6: no cap)")
    if not 1 <= body.held_cap <= ASSETS:
        raise HTTPException(422, f"the cap on assets held is 1 to {ASSETS} ({ASSETS}: no cap)")
    if not (number(body.fee_rate) and 0 <= body.fee_rate <= MAX_RATE and number(body.fixed_fee)
            and 0 <= body.fixed_fee <= MAX_FIXED):
        raise HTTPException(422, f"fees are 0 to {MAX_RATE:.0%} of traded dollars and $0 to ${MAX_FIXED} per asset")
    if not body.rebalance and (body.fee_rate or body.fixed_fee):
        raise HTTPException(422, "fees are charged only when rebalancing")
    if body.risk_model not in RISK_MODELS:
        raise HTTPException(422, "the risk model is gaussian or scenario")
    if body.confidence not in CONFIDENCE:
        raise HTTPException(422, "the confidence is 0.9, 0.95 or 0.99")
    if not number(body.cvar_limit) or not 0 <= body.cvar_limit <= MAX_LIMIT:
        raise HTTPException(422, f"the CVaR limit is $0 to ${MAX_LIMIT}")
    if not 1 <= len(body.scenarios) <= MAX_SCENARIOS:
        raise HTTPException(422, f"there are 1 to {MAX_SCENARIOS} scenarios")
    scenarios = []
    for row in body.scenarios:
        if not isinstance(row, list) or len(row) != 1 + ASSETS or not all(number(v) for v in row) or row[0] < 0 \
                or not all(-MAX_SCENARIO_PROFIT <= v <= MAX_SCENARIO_PROFIT for v in row[1:]):
            raise HTTPException(422, f"a scenario is a probability and {ASSETS} profits of "
                                     f"-${MAX_SCENARIO_PROFIT} to ${MAX_SCENARIO_PROFIT}")
        scenarios.append(list(row))
    if abs(sum(row[0] for row in scenarios) - 1) > 1e-9:
        raise HTTPException(422, "the scenarios' probabilities add up to 1")
    if body.shots not in SHOTS:
        raise HTTPException(422, f"shots per circuit are one of {', '.join(map(str, SHOTS))}")
    return {"menu": rows, "sector_cap": body.sector_cap, "held_cap": body.held_cap, "rebalance": body.rebalance,
            "fee_rate": body.fee_rate, "fixed_fee": body.fixed_fee, "risk_model": body.risk_model,
            "confidence": body.confidence, "limit_risk": body.limit_risk, "cvar_limit": body.cvar_limit,
            "scenarios": scenarios, "shots": body.shots}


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


def run_view(found: dict, hardware: bool) -> dict:
    """What the page is shown of a run: no keys, codes, names or paths, and no message from the service."""
    status = found.get("status")
    view = {"status": status, "kind": "hardware" if hardware else "simulation",
            "backend": found.get("backend") if hardware else found.get("simulator") or "ideal",
            "jobs": [j.get("job_id") for j in found.get("jobs") or [] if j.get("job_id")]}
    for key in ("ahead", "started_at", "finished_at", "submitted_at", "expectations_passed"):
        if found.get(key) is not None:
            view[key] = found[key]
    if isinstance(found.get("outputs"), dict):
        view["outputs"] = {k: found["outputs"][k] for k in OUTPUTS if k in found["outputs"]}
    usage = found.get("usage")
    if isinstance(usage, dict) and usage.get("qpu_seconds") is not None:
        view["qpu_seconds"] = usage["qpu_seconds"]
    if status == "failed":
        view["error"] = "The run failed. Try again, or try another case."
    elif status == "interrupted":
        view["error"] = ("The run was interrupted when the service restarted." if not hardware else
                         "The run was interrupted; the presenter can have it continued.")
    return view


def create_app(config: Config | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    config = config or Config.from_env()
    app = FastAPI(title="Portfolio allocation demo", docs_url=None, redoc_url=None, openapi_url=None)
    simulations = Window(config.simulations_per_window, 600)
    me = {}                                  # the name of the demo's key, as the service records it
    listed = {"at": None, "machines": None}  # the machines a run may use now, and when IBM was last asked
    failures, all_failures = Window(5, 900), Window(30, 900)
    log.info("Portfolio allocation demo: %s", config.describe())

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

    def token(run_id: str, hardware: bool) -> str:
        kind = "h" if hardware else "s"
        return f"{run_id}.{kind}.{sign(f'run.{run_id}.{kind}')[:32]}"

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
        on = presenter(request)
        return {"live": config.live, "presenter": on,
                "hardware": bool(config.live and config.template and config.presenter)}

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

    async def started(r: httpx.Response, hardware: bool) -> dict:
        said = _json(r)
        if r.status_code in (200, 202) and isinstance(said, dict) and said.get("run_id"):
            view = run_view(said, hardware)
            return {"run": token(said["run_id"], hardware), "status": view["status"], "ahead": view.get("ahead")}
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

    @app.post("/api/simulations", status_code=202)
    async def simulate(body: Case, request: Request, _=Depends(need_live)):
        inputs = checked_case(body)
        who = address(request)
        wait = simulations.wait(who)
        if wait:
            log.info("simulations limited for %s", who)     # to check which address the host's proxy gives
            raise HTTPException(429, "That is a lot of simulations: wait a few minutes.",
                                headers={"Retry-After": str(wait)})
        r = await ask("POST", f"/workloads/{config.workload}/simulations", json={"inputs": inputs})
        return await started(r, hardware=False)

    async def current() -> dict | None:
        """The hardware run of this demo that has not finished, if there is one: the service runs one at a time.
        Found by the name of the demo's key among the service's runs."""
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
                and run.get("submitted_by") == me["name"] and run.get("workload") == config.workload
                and run.get("status") not in FINISHED]
        return max(mine, key=lambda run: str(run.get("submitted_at") or "")) if mine else None

    def adopted(run: dict) -> dict:
        return {"run": token(run["run_id"], True), "status": run.get("status"), "inputs": run.get("inputs"),
                "backend": run.get("backend")}

    async def machines(fresh: bool = False) -> list:
        """The machines a hardware run may use now, least busy first: those the template allows (its list, or every
        machine the account can use), that IBM says will run a job now, with enough qubits. Kept a minute."""
        if not fresh and listed["at"] is not None and time.monotonic() - listed["at"] < MACHINES_FOR:
            return listed["machines"]
        r = await ask("GET", f"/templates/{config.template}")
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
                and MACHINE.fullmatch(m["name"]) and m.get("ready") is True and (m.get("qubits") or 0) >= QUBITS
                and (allowed == "any" or (isinstance(allowed, list) and m["name"] in allowed))]
        rows.sort(key=lambda m: (m.get("pending_jobs") if isinstance(m.get("pending_jobs"), int) else 10 ** 9,
                                 m["name"]))
        listed.update(at=time.monotonic(), machines=[{"name": m["name"], "pending_jobs": m.get("pending_jobs"),
                                                      "qubits": m.get("qubits")} for m in rows])
        return listed["machines"]

    @app.get("/api/machines")
    async def machine_list(_=Depends(need_live), __=Depends(need_presenter)):
        """The machines the presenter may choose, least busy first."""
        if not config.template:
            raise HTTPException(503, "Hardware runs are not set up for this page.")
        found = await machines()
        return {"machines": found, "least_busy": found[0]["name"] if found else None}

    async def chosen(choice: str | None) -> str:
        """The machine a run names: the least busy now, or the one the presenter chose if it is still usable."""
        choice = choice or LEAST_BUSY
        if choice == LEAST_BUSY:
            found = await machines()
            if not found:
                found = await machines(fresh=True)
            if not found:
                raise HTTPException(503, "No IBM Quantum machine is taking jobs now. Try again later.")
            return found[0]["name"]
        if not MACHINE.fullmatch(choice):
            raise HTTPException(422, "Choose a machine from the list.")
        if not any(m["name"] == choice for m in await machines()) and \
                not any(m["name"] == choice for m in await machines(fresh=True)):
            raise HTTPException(409, f"{choice} is not taking jobs now, or is not one this page may use. "
                                     "Choose another, or the least busy.")
        return choice

    @app.post("/api/hardware-runs", status_code=202)
    async def hardware(body: HardwareRun, _=Depends(need_live), __=Depends(need_presenter)):
        if not config.template:
            raise HTTPException(503, "Hardware runs are not set up for this page.")
        inputs = checked_case(body)
        machine = await chosen(body.backend)
        try:
            r = await ask("POST", f"/workloads/{config.workload}/runs", timeout=config.submit_timeout,
                          json={"template": config.template, "backend": machine, "inputs": inputs})
        except httpx.TimeoutException:
            # The service may have started the run and not answered yet: look for it rather than lose it.
            log.warning("the service took more than %.0f s to answer a hardware run; looking for it", config.submit_timeout)
            run = await current()
            if run is None:
                raise HTTPException(504, "The service has not said whether the run started. Wait a minute, then "
                                         "reload the page: a run that started is found again.") from None
            log.info("the presenter's hardware run was found after the wait: %s", run["run_id"])
            return adopted(run)
        found = await started(r, hardware=True)
        listed["at"] = None                  # the queues have changed: ask again next time
        log.info("the presenter started a hardware run on %s", machine)
        return {**found, "backend": machine}

    @app.get("/api/hardware-runs/current")
    async def current_hardware(_=Depends(need_live), __=Depends(need_presenter)):
        """The demo's hardware run that is still going, for a page that lost it or was reloaded."""
        run = await current()
        if run is None:
            raise HTTPException(404, "No hardware run of this page is going.")
        return adopted(run)

    @app.get("/api/runs/{run}")
    async def follow(run: str, _=Depends(need_live)):
        m = TOKEN.fullmatch(run)
        if not m or not hmac.compare_digest(m.group(3), sign(f"run.{m.group(1)}.{m.group(2)}")[:32]):
            raise HTTPException(404, "This page did not start that run.")
        r = await ask("GET", f"/runs/{m.group(1)}")
        said = _json(r)
        if r.status_code == 404:
            raise HTTPException(404, "The service no longer has that run.")
        if r.status_code != 200 or not isinstance(said, dict):
            raise HTTPException(502, "The service could not say how the run stands. Trying again.")
        return run_view(said, m.group(2) == "h")

    @app.get("/api/budget")
    async def budget(_=Depends(need_live), __=Depends(need_presenter)):
        """Today's use of the hardware template (UTC), for the presenter."""
        if not config.template:
            raise HTTPException(503, "Hardware runs are not set up for this page.")
        r = await ask("GET", f"/templates/{config.template}")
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
