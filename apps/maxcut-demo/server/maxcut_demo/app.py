"""The MaxCut demo's server: it serves the page, and runs MaxCut through the QWL service for it.

The service's key stays in this server's environment; the page never sees it. Anyone may simulate a graph. Only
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
from pydantic import BaseModel, ConfigDict, StrictInt

from . import passphrase
from .config import Config

log = logging.getLogger("maxcut_demo")
MIN_NODES, MAX_NODES, MAX_WEIGHT = 3, 8, 10
COOKIE = "maxcut_presenter"
PRESENTER_HOURS = 12
TOKEN = re.compile(r"([a-z0-9][a-z0-9_-]{0,127})\.(s|h)\.([0-9a-f]{32})")
FINISHED = ("completed", "failed", "interrupted")
LEAST_BUSY = "least_busy"        # the presenter's choice; never sent on: a run names its machine
MACHINE = re.compile(r"[a-z][a-z0-9_]{1,63}")
MACHINES_FOR = 60                # seconds the list of machines is kept before IBM is asked again
OUTPUTS = ("cut", "partition", "largest_cut", "mean_cut", "share_on_largest", "energy", "evaluations", "bitstring")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


class Graph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nodes: StrictInt
    graph: list


class HardwareRun(Graph):
    backend: str | None = None       # a machine of the list, or least_busy (the default)


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passphrase: str


def checked_graph(body: Graph) -> dict:
    """The inputs of a run, checked here so a stranger's request reaches the service only in the workload's shape:
    3 to 8 nodes, edges [i, j] or [i, j, weight] between two different nodes, each pair once, weights above 0."""
    n = body.nodes
    if not MIN_NODES <= n <= MAX_NODES:
        raise HTTPException(422, f"a graph here has {MIN_NODES} to {MAX_NODES} nodes")
    if not body.graph or len(body.graph) > n * (n - 1) // 2:
        raise HTTPException(422, "a graph here has at least one edge, and each pair of nodes at most once")
    edges, seen = [], set()
    for edge in body.graph:
        if not isinstance(edge, list) or len(edge) not in (2, 3):
            raise HTTPException(422, "an edge is [i, j] or [i, j, weight]")
        i, j = edge[0], edge[1]
        if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < n for v in (i, j)) or i == j:
            raise HTTPException(422, f"an edge joins two different nodes, numbered 0 to {n - 1}")
        pair = (min(i, j), max(i, j))
        if pair in seen:
            raise HTTPException(422, f"the edge {list(pair)} is given twice")
        seen.add(pair)
        if len(edge) == 3:
            w = edge[2]
            if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or not 0 < w <= MAX_WEIGHT:
                raise HTTPException(422, f"a weight is a number above 0 and at most {MAX_WEIGHT}")
            edges.append([i, j, w])
        else:
            edges.append([i, j])
    return {"nodes": n, "graph": edges}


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
    loop = (found.get("minimize") or {}).get("search") or {}
    status = found.get("status")
    view = {"status": status, "kind": "hardware" if hardware else "simulation",
            "backend": found.get("backend") if hardware else found.get("simulator") or "ideal",
            "jobs": [j.get("job_id") for j in found.get("jobs") or [] if j.get("job_id")],
            "evaluations": loop.get("evaluations") or 0,
            "steps": [{"x": s.get("x"), "value": s.get("value"), **({"job_id": s["job_id"]} if s.get("job_id") else {})}
                      for s in loop.get("steps") or [] if isinstance(s, dict)]}
    for key in ("ahead", "started_at", "finished_at", "submitted_at", "expectations_passed"):
        if found.get(key) is not None:
            view[key] = found[key]
    if isinstance(found.get("outputs"), dict):
        view["outputs"] = {k: found["outputs"][k] for k in OUTPUTS if k in found["outputs"]}
    usage = found.get("usage")
    if isinstance(usage, dict) and usage.get("qpu_seconds") is not None:
        view["qpu_seconds"] = usage["qpu_seconds"]
    if status == "failed":
        view["error"] = "The run failed. Try again, or try another graph."
    elif status == "interrupted":
        view["error"] = ("The run was interrupted when the service restarted." if not hardware else
                         "The run was interrupted; the presenter can have it continued.")
    return view


def create_app(config: Config | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    config = config or Config.from_env()
    app = FastAPI(title="MaxCut demo", docs_url=None, redoc_url=None, openapi_url=None)
    simulations = Window(config.simulations_per_window, 600)
    me = {}                                  # the name of the demo's key, as the service records it
    listed = {"at": None, "machines": None}  # the machines a run may use now, and when IBM was last asked
    failures, all_failures = Window(5, 900), Window(30, 900)
    log.info("MaxCut demo: %s", config.describe())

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
    async def simulate(body: Graph, request: Request, _=Depends(need_live)):
        inputs = checked_graph(body)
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
                and MACHINE.fullmatch(m["name"]) and m.get("ready") is True and (m.get("qubits") or 0) >= MAX_NODES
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
        inputs = checked_graph(body)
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
