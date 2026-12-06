"""What a job of the QWL managed-workflow stand-in may reach over the network.

Copied into the stand-in's directory as ``job-lib/sitecustomize.py``, which Python runs at start-up in every
process of a job (the job's ``PYTHONPATH`` names that folder). It does nothing outside a job.

Without a QPU (the default) a job reaches this machine only: it has no IBM credentials, and a QPU cannot be
used by mistake, a saved account included. With ``--qpu`` it also reaches IBM's job service, directly or
through the proxy this machine uses.
"""

import os
import socket

_JOB_SERVICE = @JOB_SERVICE@


def _allowed():
    names = {"localhost"}
    if os.environ.get("QWL_STANDIN_QPU"):
        names |= set(_JOB_SERVICE)
        from urllib.parse import urlsplit

        for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            if os.environ.get(var):
                host = urlsplit(os.environ[var]).hostname
                if host:
                    names.add(host.lower())
    return names


def _local(host):
    host = str(host).strip("[]").lower()
    return host in ("localhost", "::1") or host.startswith("127.") or host == "0.0.0.0" or host.endswith(".localhost")


def _install():
    names = _allowed()
    addresses = set()
    real_getaddrinfo, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def refuse(host):
        return OSError(f"the QWL managed-workflow stand-in does not let a job reach {host}"
                       + ("" if os.environ.get("QWL_STANDIN_QPU") else
                          ": it was set up without a QPU, so a job reaches this machine only"))

    def getaddrinfo(host, *args, **kw):
        if host is None or _local(host):
            return real_getaddrinfo(host, *args, **kw)
        name = (host.decode() if isinstance(host, bytes) else str(host)).lower()
        if name not in names and not any(name.endswith("." + n) for n in names if n in _JOB_SERVICE):
            raise refuse(name)
        found = real_getaddrinfo(host, *args, **kw)
        addresses.update(entry[4][0] for entry in found)
        return found

    def check(address):
        if isinstance(address, tuple) and address and not _local(address[0]) and address[0] not in addresses \
                and str(address[0]).lower() not in names:
            raise refuse(address[0])

    def connect(self, address):
        check(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(address)
        return real_connect_ex(self, address)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex


if os.environ.get("QWL_STANDIN_JOB"):
    _install()
