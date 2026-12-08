"""The demo's pages, as this server knows them: for each, the workload it runs, the qubits a machine needs for it,
the request its page sends, how that request is checked and turned into the workload's inputs, and the outputs the
page is shown. A request reaches the service only as the workload's inputs worked out here, within the page's bounds.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Callable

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


# ---------------------------------------------------------------------------------------------- Price
# The course notebook's option (unit 1, section 1.3): an asset worth $100 today and `down` or `up` on the payoff date,
# money growing by `rate`, and a call struck at `strike`. The page's bounds; its model.js works out the same inputs.
TODAY = 100
PRICE_BOUNDS = {"down": (40, 195), "up": (45, 200), "strike": (50, 200), "rate": (0, 0.1)}
PRICE_SHOTS = (64, 128, 256, 512, 1024)       # per circuit point: the template allows 64 to 1024


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    down: StrictInt | StrictFloat
    up: StrictInt | StrictFloat
    rate: StrictInt | StrictFloat
    strike: StrictInt | StrictFloat


class PriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    option: Option
    shots: StrictInt = 256


def option_inputs(option: dict) -> dict:
    """The workload's inputs for a call: the risk-neutral weights (the ones that price the asset itself correctly),
    each scenario's payoff, the bound (the notebook's $40, or the next $10 above the largest payoff) and the discount.
    The page's model.js: option(); the recorder's inputs()."""
    p = (TODAY * (1 + option["rate"]) - option["down"]) / (option["up"] - option["down"])
    payoffs = [max(option["down"] - option["strike"], 0), max(option["up"] - option["strike"], 0)]
    return {"scenario_qubits": 1, "probabilities": [round(1 - p, 12), round(p, 12)], "payoffs": payoffs,
            "bound": max(40, 10 * math.ceil(max(payoffs) / 10)), "discount": round(1 + option["rate"], 12)}


def price_inputs(body: PriceRequest) -> tuple[dict, dict]:
    """A down price of $40 to $195, an up price of $45 to $200, a strike of $50 to $200 and a rate of 0 to 10%, with no
    free money (down < 100 (1 + rate) < up); 64, 128, 256, 512 or 1024 shots per circuit."""
    option = body.option.model_dump()
    for name, (lo, hi) in PRICE_BOUNDS.items():
        if not number(option[name]) or not lo <= option[name] <= hi:
            raise HTTPException(422, "the down price is $40 to $195, the up price $45 to $200, the strike $50 to $200, "
                                     "and the rate 0 to 10%")
    grown = TODAY * (1 + option["rate"])
    if not option["down"] < grown < option["up"]:
        raise HTTPException(422, "no free money: the asset has to be able to do worse and better than money in the bank")
    if body.shots not in PRICE_SHOTS:
        raise HTTPException(422, f"shots per circuit are one of {', '.join(map(str, PRICE_SHOTS))}")
    return {**option_inputs(option), "shots": body.shots}, option


PAGES = {page.name: page for page in [
    Page(name="price", workload="amplitude-estimation", qubits=2, request=PriceRequest, inputs=price_inputs,
         belongs=lambda inputs: isinstance(inputs, dict) and inputs.get("scenario_qubits", 1) == 1,
         outputs=("estimate", "exact", "error", "amplitude", "trace", "ordinary", "monte_carlo", "work")),
]}


def recorded_model(page: Page, web, inputs: dict) -> dict | None:
    """The page's model for a run's inputs, from the page's recordings (data/{page}.json): for a run whose model this
    server no longer holds (it was restarted), when the run is one of the presets."""
    try:
        presets = json.loads((web / "data" / f"{page.name}.json").read_text())
    except (OSError, ValueError):
        return None
    given = {k: v for k, v in (inputs or {}).items() if k != "shots"}
    for preset in presets:
        if isinstance(preset, dict) and preset.get("inputs") == given:
            return preset.get("option")
    return None
