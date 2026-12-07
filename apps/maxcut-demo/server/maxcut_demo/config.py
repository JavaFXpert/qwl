"""The demo server's settings, from its environment. Secrets (the service's key, the presenter's passphrase hash,
the signing secret) are read here and are never logged, returned or written anywhere."""

from __future__ import annotations

import os
import pathlib
import secrets
from dataclasses import dataclass, field

WEB = pathlib.Path(__file__).resolve().parents[2] / "web"


@dataclass
class Config:
    service_url: str | None = None       # the QWL service, e.g. https://qwl-service.onrender.com
    service_key: str | None = field(default=None, repr=False)   # a planner key of the service, for this demo
    presenter: str | None = field(default=None, repr=False)     # the passphrase's hash: 'scrypt$...' (passphrase.py)
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)   # signs cookies and run tokens
    template: str | None = None          # the code of the approval template hardware runs go under
    backend: str = "ibm_kingston"
    workload: str = "maxcut-vqe"
    web: pathlib.Path = WEB
    secure_cookies: bool = True          # the presenter's cookie is sent over HTTPS only
    behind_proxy: bool = False           # a client's address is the last one in X-Forwarded-For (on a host's proxy)
    simulations_per_window: int = 20     # per client address, every 10 minutes
    timeout: float = 30.0                # seconds to wait for the service to answer
    submit_timeout: float = 300.0        # for a hardware run, which the service answers only once it is going

    @property
    def live(self) -> bool:
        """Whether the page can run graphs: without the service, it replays the recorded runs."""
        return bool(self.service_url and self.service_key)

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        flag = lambda name, default: (env.get(name) or default).strip().lower() in ("1", "true", "yes")  # noqa: E731
        secret = env.get("MAXCUT_DEMO_SECRET")
        return cls(service_url=(env.get("MAXCUT_DEMO_SERVICE_URL") or "").rstrip("/") or None,
                   service_key=env.get("MAXCUT_DEMO_SERVICE_KEY") or None,
                   presenter=env.get("MAXCUT_DEMO_PRESENTER") or None,
                   secret=secret.encode() if secret else secrets.token_bytes(32),
                   template=env.get("MAXCUT_DEMO_TEMPLATE") or None,
                   backend=env.get("MAXCUT_DEMO_BACKEND") or "ibm_kingston",
                   secure_cookies=flag("MAXCUT_DEMO_SECURE_COOKIES", "1"),
                   behind_proxy=flag("MAXCUT_DEMO_BEHIND_PROXY", "0"),
                   simulations_per_window=int(env.get("MAXCUT_DEMO_SIMULATIONS") or 20))

    def describe(self) -> str:
        """For the start-up log: what is set, never a value."""
        return (f"service {'set' if self.live else 'not set: the page replays recorded runs'}, presenter "
                f"{'set' if self.presenter else 'not set: no hardware runs'}, template "
                f"{self.template or 'not set: no hardware runs'}, backend {self.backend}")
