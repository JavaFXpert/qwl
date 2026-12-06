"""Who is calling: API keys for two roles.

* A **planner** (an application, an agent) may simulate, ask for plans, submit approved plans and follow runs.
* An **approver** is a person. An approver may do all of that, and is the only one who may approve a plan.

Each key belongs to a name, which the service records with what the key was used for. The service is given
the SHA-256 of each key, never the key: ``QWL_SERVICE_PLANNER_KEYS`` and ``QWL_SERVICE_APPROVER_KEYS`` hold
entries ``NAME=SHA256`` separated by commas. ``python -m qwl_service new-key NAME`` makes a key and its entry.
With no keys at all, the service is open, and it will not start with hardware on.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import re
import secrets

NAME = re.compile(r"[A-Za-z0-9_.@-]{1,64}")
DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclasses.dataclass(frozen=True)
class Caller:
    name: str
    role: str                   # "planner", "approver", or "open" when the service has no keys


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return "qwl_" + secrets.token_urlsafe(32)


def parse(text: str | None, variable: str) -> dict:
    """``NAME=SHA256, ...`` -> {name: digest}. A malformed entry stops the service from starting."""
    out = {}
    for entry in re.split(r"[,\s]+", (text or "").strip()):
        if not entry:
            continue
        name, _, digest = entry.partition("=")
        digest = digest.strip().lower()
        if not NAME.fullmatch(name) or not DIGEST.fullmatch(digest):
            raise ValueError(f"{variable}: each entry is NAME=SHA256 of the key (64 hexadecimal digits); "
                             f"the entry for '{name[:64]}' is not")
        if name in out:
            raise ValueError(f"{variable}: '{name}' is given twice")
        out[name] = digest
    return out


class Keys:
    def __init__(self, planners: dict, approvers: dict):
        both = sorted(set(planners) & set(approvers))
        if both:
            raise ValueError(f"{', '.join(both)} cannot be both planner and approver: an approver may plan already")
        self.planners, self.approvers = dict(planners), dict(approvers)

    @property
    def enabled(self) -> bool:
        return bool(self.planners or self.approvers)

    def identify(self, key: str | None) -> Caller | None:
        if not key:
            return None
        digest, found = hash_key(key), None
        for role, table in (("approver", self.approvers), ("planner", self.planners)):
            for name, known in table.items():       # every entry is compared, whatever matches
                if hmac.compare_digest(digest, known) and found is None:
                    found = Caller(name, role)
        return found
