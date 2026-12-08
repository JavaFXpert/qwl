"""The demo's pages, as this server knows them: for each, the workload it runs, the qubits a machine needs for it,
the request its page sends, how that request is checked and turned into the workload's inputs, and the outputs the
page is shown. A request reaches the service only as the workload's inputs worked out here, within the page's bounds.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Callable, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, StrictFloat, StrictInt


def number(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


@dataclass(frozen=True)
class Page:
    name: str                  # in the page's address (price.html) and in its API (api/price/...)
    workload: str              # the workload the service runs for it
    qubits: int                # the fewest qubits a machine needs for its circuits
    request: type              # the body of api/{name}/simulations (pydantic)
    inputs: Callable           # request -> (the workload's inputs, the page's model, kept to give back to the page)
    belongs: Callable          # a run's inputs -> whether it is a run of this page (pages may share a workload)
    outputs: tuple             # the outputs the page is shown
    setting: str = "shots"     # what the page sets besides its model, an input of the workload: given back with a run


# ---------------------------------------------------------------------------------------------- Price
# The course notebook's option (unit 1, section 1.3): an asset worth $100 today and `down` or `up` on the payoff date,
# money growing by `rate`, and a call struck at `strike`. The page's bounds; its model.js works out the same inputs.
TODAY = 100
PRICE_BOUNDS = {"down": (40, 195), "up": (45, 200), "strike": (50, 200), "rate": (0, 0.1)}
SHOTS = (64, 128, 256, 512, 1024)             # per circuit point: the template allows 64 to 1024


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    down: StrictInt | StrictFloat
    up: StrictInt | StrictFloat
    rate: StrictInt | StrictFloat
    strike: StrictInt | StrictFloat


class PriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Option
    shots: StrictInt = 256


def option_inputs(option: dict) -> dict:
    """The workload's inputs for a call: the risk-neutral weights (the ones that price the asset itself correctly),
    each scenario's payoff, the bound (the notebook's $40, or the next $10 above the largest payoff) and the discount.
    The page's model.js: option(); the recorder's price_inputs()."""
    p = (TODAY * (1 + option["rate"]) - option["down"]) / (option["up"] - option["down"])
    payoffs = [max(option["down"] - option["strike"], 0), max(option["up"] - option["strike"], 0)]
    return {"scenario_qubits": 1, "probabilities": [round(1 - p, 12), round(p, 12)], "payoffs": payoffs,
            "bound": max(40, 10 * math.ceil(max(payoffs) / 10)), "discount": round(1 + option["rate"], 12)}


def price_inputs(body: PriceRequest) -> tuple[dict, dict]:
    """A down price of $40 to $195, an up price of $45 to $200, a strike of $50 to $200 and a rate of 0 to 10%, with no
    free money (down < 100 (1 + rate) < up); 64, 128, 256, 512 or 1024 shots per circuit."""
    option = body.model.model_dump()
    for name, (lo, hi) in PRICE_BOUNDS.items():
        if not number(option[name]) or not lo <= option[name] <= hi:
            raise HTTPException(422, "the down price is $40 to $195, the up price $45 to $200, the strike $50 to $200, "
                                     "and the rate 0 to 10%")
    grown = TODAY * (1 + option["rate"])
    if not option["down"] < grown < option["up"]:
        raise HTTPException(422, "no free money: the asset has to be able to do worse and better than money in the bank")
    check_shots(body.shots)
    return {**option_inputs(option), "shots": body.shots}, option


def check_shots(shots):
    if shots not in SHOTS:
        raise HTTPException(422, f"shots per circuit are one of {', '.join(map(str, SHOTS))}")


# ---------------------------------------------------------------------------------------------- Risk
# The course notebook's two loans (unit 1, section 1.4): $100 each, defaulting with probability pd% in a year, losing
# lgd1% and lgd2% when they do (so a loss in dollars is the LGD), and a dependence rho that mixes ordinary years (each
# defaults on its own) with shared-fate years (both or neither). The page's bounds; its model.js works out the same.
LOAN_BOUNDS = {"pd": (1, 30), "lgd1": (10, 100), "lgd2": (10, 100), "rho": (0, 1), "threshold": (0, 190)}


class Loans(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pd: StrictInt | StrictFloat
    lgd1: StrictInt | StrictFloat
    lgd2: StrictInt | StrictFloat
    rho: StrictInt | StrictFloat
    threshold: StrictInt | StrictFloat
    measure: Literal["tail", "expected"]


class RiskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Loans
    shots: StrictInt = 256


def loans_inputs(loans: dict) -> dict:
    """The workload's inputs for the two loans: the four joint outcomes' probabilities (neither, loan 1 only, loan 2
    only, both), and either 1 for a loss above the threshold and 0 otherwise (bound 1), or the loss itself (bound the
    largest loss). The page's model.js: loans(); the recorder's risk_inputs()."""
    p, r = loans["pd"] / 100, loans["rho"]
    q = 1 - p
    probabilities = [round(v, 12) for v in ((1 - r) * q * q + r * q, (1 - r) * p * q, (1 - r) * p * q,
                                            (1 - r) * p * p + r * p)]
    losses = [0, loans["lgd1"], loans["lgd2"], loans["lgd1"] + loans["lgd2"]]
    if loans["measure"] == "tail":
        return {"scenario_qubits": 2, "probabilities": probabilities,
                "payoffs": [1 if loss > loans["threshold"] else 0 for loss in losses], "bound": 1, "discount": 1}
    return {"scenario_qubits": 2, "probabilities": probabilities, "payoffs": losses,
            "bound": loans["lgd1"] + loans["lgd2"], "discount": 1}


def risk_inputs(body: RiskRequest) -> tuple[dict, dict]:
    """A chance of default of 1% to 30%, each loss given default 10% to 100%, a dependence of 0 to 1, a threshold of
    $0 to $190, the chance of a severe loss or the expected loss; 64, 128, 256, 512 or 1024 shots per circuit."""
    loans = body.model.model_dump()
    for name, (lo, hi) in LOAN_BOUNDS.items():
        if not number(loans[name]) or not lo <= loans[name] <= hi:
            raise HTTPException(422, "the chance of default is 1% to 30%, each loss given default 10% to 100%, the "
                                     "dependence 0 to 1, and the threshold $0 to $190")
    check_shots(body.shots)
    return {**loans_inputs(loans), "shots": body.shots}, loans


# ---------------------------------------------------------------------------------------------- Learn
# The course notebook's quantum features (unit 1, section 1.5): the page picks one of the workload's datasets, and
# the estimator's precision.
DATASETS = ("moons", "circles", "xor")
PRECISIONS = (0.05, 0.1)


class Dataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: Literal["moons", "circles", "xor"]


class LearnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Dataset
    precision: StrictFloat = 0.05


def learn_inputs(body: LearnRequest) -> tuple[dict, dict]:
    """One of the workload's datasets, and a precision of 0.05 or 0.1."""
    if body.precision not in PRECISIONS:
        raise HTTPException(422, "the precision is 0.05 or 0.1")
    model = body.model.model_dump()
    return {"dataset": model["dataset"], "precision": body.precision}, model


# ---------------------------------------------------------------------------------------------- Decide
# The course notebook's settlement (unit 1, section 1.2): accounts holding cash and shares, and trades between them,
# each [buyer, seller, cash, shares, priority] with accounts numbered from 0. The page's bounds; the workload checks
# the same rules again.
LEDGER_BOUNDS = {"accounts": (2, 4), "trades": (3, 8), "cash": (0, 200), "shares": (0, 5), "trade_cash": (0, 200),
                 "trade_shares": (0, 3), "priority": (1, 20)}
SETTLE_SHOTS = (16, 32, 64, 128)              # per strength of the penalty: the template allows 16 to 128


class Ledger(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accounts: list[list[StrictInt]]
    trades: list[list[StrictInt]]


class DecideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Ledger
    shots: StrictInt = 32


def within(v, name) -> bool:
    lo, hi = LEDGER_BOUNDS[name]
    return lo <= v <= hi


def decide_inputs(body: DecideRequest) -> tuple[dict, dict]:
    """2 to 4 accounts of $0 to $200 and 0 to 5 shares; 3 to 8 trades between two different accounts, each of $0 to
    $200 and 0 to 3 shares (not both 0) with a priority of 1 to 20; 16, 32, 64 or 128 shots per strength."""
    ledger = body.model.model_dump()
    accounts, trades = ledger["accounts"], ledger["trades"]
    rule = ("2 to 4 accounts of $0 to $200 and 0 to 5 shares, and 3 to 8 trades: [buyer, seller, cash, shares, "
            "priority], between two different accounts, $0 to $200 and 0 to 3 shares (not both 0), priority 1 to 20")
    ok = within(len(accounts), "accounts") and within(len(trades), "trades")
    ok = ok and all(len(a) == 2 and within(a[0], "cash") and within(a[1], "shares") for a in accounts)
    ok = ok and all(len(t) == 5 and 0 <= t[0] < len(accounts) and 0 <= t[1] < len(accounts) and t[0] != t[1]
                    and within(t[2], "trade_cash") and within(t[3], "trade_shares") and t[2] + t[3] > 0
                    and within(t[4], "priority") for t in trades)
    if not ok:
        raise HTTPException(422, rule)
    if body.shots not in SETTLE_SHOTS:
        raise HTTPException(422, f"shots per strength are one of {', '.join(map(str, SETTLE_SHOTS))}")
    return {**ledger_inputs(ledger), "shots": body.shots}, ledger


def ledger_inputs(ledger: dict) -> dict:
    """The workload's inputs for a ledger (the page's settlement.js and the recorder's decide_inputs())."""
    return {"trade_count": len(ledger["trades"]), "accounts": ledger["accounts"], "trades": ledger["trades"]}


ESTIMATES = ("estimate", "exact", "error", "amplitude", "trace", "ordinary", "monte_carlo", "work")
COMPARISON = ("results", "quantum_log_loss", "constant_log_loss", "exact_quantum_log_loss", "feature_error", "sizes")
SETTLEMENT = ("choice", "exact_best", "found_best", "gap", "archive", "per_strength", "feasible_share",
              "feasible_by_chance", "beats_guessing", "batches")
PAGES = {page.name: page for page in [
    Page(name="decide", workload="trade-settlement", qubits=8, request=DecideRequest, inputs=decide_inputs,
         belongs=lambda inputs: isinstance(inputs, dict), outputs=SETTLEMENT),
    Page(name="price", workload="amplitude-estimation", qubits=2, request=PriceRequest, inputs=price_inputs,
         belongs=lambda inputs: isinstance(inputs, dict) and inputs.get("scenario_qubits", 1) == 1, outputs=ESTIMATES),
    Page(name="risk", workload="amplitude-estimation", qubits=3, request=RiskRequest, inputs=risk_inputs,
         belongs=lambda inputs: isinstance(inputs, dict) and inputs.get("scenario_qubits") == 2, outputs=ESTIMATES),
    Page(name="learn", workload="quantum-features", qubits=2, request=LearnRequest, inputs=learn_inputs,
         belongs=lambda inputs: isinstance(inputs, dict), outputs=COMPARISON, setting="precision"),
]}


def recorded_model(page: Page, web, inputs: dict) -> dict | None:
    """The page's model for a run's inputs, from the page's recordings (data/{page}.json): for a run whose model this
    server no longer holds (it was restarted), when the run is one of the presets."""
    try:
        presets = json.loads((web / "data" / f"{page.name}.json").read_text())
    except (OSError, ValueError):
        return None
    given = {k: v for k, v in (inputs or {}).items() if k != page.setting}
    for preset in presets:
        if isinstance(preset, dict) and preset.get("inputs") == given:
            return preset.get("model")
    return None
