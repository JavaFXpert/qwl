"""The demo server's settings, from its environment. Secrets (the service's key, the presenter's passphrase hash,
the signing secret) are read here and are never logged, returned or written anywhere."""

from __future__ import annotations

import os
import pathlib
import secrets
from dataclasses import dataclass, field

WEB = pathlib.Path(__file__).resolve().parents[2] / "web"
# The approval templates hardware runs go under, one per workload, and the setting each code is given in.
TEMPLATES = {"amplitude-estimation": "FINANCE_LANDSCAPE_DEMO_ESTIMATION_TEMPLATE",
             "quantum-features": "FINANCE_LANDSCAPE_DEMO_FEATURES_TEMPLATE",
             "trade-settlement": "FINANCE_LANDSCAPE_DEMO_SETTLEMENT_TEMPLATE"}


@dataclass
class Config:
    service_url: str | None = None       # the QWL service, e.g. https://qwl-service.onrender.com
    service_key: str | None = field(default=None, repr=False)   # a planner key of the service, for this demo
    presenter: str | None = field(default=None, repr=False)     # the passphrase's hash: 'scrypt$...' (passphrase.py)
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)   # signs cookies and run tokens
    templates: dict = field(default_factory=dict)   # workload -> the code of its approved template
    web: pathlib.Path = WEB
    secure_cookies: bool = True          # the presenter's cookie is sent over HTTPS only
    behind_proxy: bool = False           # a client's address is the last one in X-Forwarded-For (on a host's proxy)
    simulations_per_window: int = 20     # per client address, every 10 minutes, all pages together
    timeout: float = 30.0                # seconds to wait for the service to answer
    submit_timeout: float = 300.0        # for a hardware run, which the service answers only once it is going

    @property
    def live(self) -> bool:
        """Whether the pages can run models: without the service, they replay the recorded runs."""
        return bool(self.service_url and self.service_key)

    def template(self, workload: str) -> str | None:
        return self.templates.get(workload) or None

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        flag = lambda name, default: (env.get(name) or default).strip().lower() in ("1", "true", "yes")  # noqa: E731
        secret = env.get("FINANCE_LANDSCAPE_DEMO_SECRET")
        return cls(service_url=(env.get("FINANCE_LANDSCAPE_DEMO_SERVICE_URL") or "").rstrip("/") or None,
                   service_key=env.get("FINANCE_LANDSCAPE_DEMO_SERVICE_KEY") or None,
                   presenter=env.get("FINANCE_LANDSCAPE_DEMO_PRESENTER") or None,
                   secret=secret.encode() if secret else secrets.token_bytes(32),
                   templates={w: env[name] for w, name in TEMPLATES.items() if env.get(name)},
                   secure_cookies=flag("FINANCE_LANDSCAPE_DEMO_SECURE_COOKIES", "1"),
                   behind_proxy=flag("FINANCE_LANDSCAPE_DEMO_BEHIND_PROXY", "0"),
                   simulations_per_window=int(env.get("FINANCE_LANDSCAPE_DEMO_SIMULATIONS") or 20))

    def describe(self) -> str:
        """For the start-up log: what is set, never a value."""
        templates = ", ".join(f"{w} {self.template(w) or 'not set'}" for w in TEMPLATES)
        return (f"service {'set' if self.live else 'not set: the pages replay recorded runs'}, presenter "
                f"{'set' if self.presenter else 'not set: no hardware runs'}, templates: {templates}")
