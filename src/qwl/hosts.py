"""The hosts QWL's features reach at IBM, and what to say when one of them cannot be reached.

A network that limits which sites a machine can reach has to allow these. IBM's clients often
report a host that is blocked as a problem with the credentials ("Credentials couldn't be
verified", "Unable to retrieve instances"), which sends people to repair a key that is fine.
``network_hint`` reads an error for the host that was not reached and says that instead.

``network_hint`` is copied into the generated scripts (as ``refs.number_expr`` is), so keep it
self-contained: the standard library only, and nothing from this module.
"""

from __future__ import annotations

import os

# Running on a backend, listing backends, dry runs: the service, sign-in, and the two lookups IBM's client
# uses to find the account's instances.
JOB_SERVICE = ("quantum.cloud.ibm.com", "iam.cloud.ibm.com", "api.global-search-tagging.cloud.ibm.com",
               "globalcatalog.cloud.ibm.com")
SERVERLESS = "qiskit-serverless.quantum.ibm.com"                    # managed workflows and the Functions catalog
STORAGE = "s3.<region>.cloud-object-storage.appdomain.cloud"       # where their jobs' results are downloaded from


def serverless_host() -> str:
    """The host of managed workflows and the Functions catalog: IBM's, or the one the client was pointed at."""
    from urllib.parse import urlparse

    given = os.environ.get("IBM_SERVERLESS_HOST_URL_OVERRIDE")
    return (urlparse(given).hostname if given else None) or SERVERLESS


def region() -> str | None:
    """The region of the IBM instance named in the environment, when it is written as a CRN; None otherwise.
    Only the region is read out of it (such as ``us-east``); the name itself is never shown."""
    parts = (os.environ.get("QISKIT_IBM_INSTANCE") or "").split(":")
    if len(parts) > 5 and parts[0] == "crn" and parts[5] and parts[5] != "global":
        return parts[5]
    return None


def by_feature() -> dict:
    """What each feature of QWL has to reach, for a network that allows only named hosts."""
    functions = [serverless_host(), *JOB_SERVICE]
    here = region()
    storage = {"what": "downloading the result of a managed workflow job or a catalog function job",
               "hosts": [STORAGE.replace("<region>", here) if here else STORAGE],
               "note": ("The host is IBM Cloud Object Storage in the region the results are kept in, so it differs "
                        "from one account to another. "
                        + (f"The one listed is for {here}, the region of the instance set in QISKIT_IBM_INSTANCE; it "
                           "is a likely host, not a certain one. " if here else
                           "The region could not be read here: replace <region> (us-east, eu-de, ...). ")
                        + "If a download fails, the error names the host that was not reached.")}
    return {
        "job_service": {"what": "running on a backend, dry runs, plans and listing backends "
                                "(qwl run, qwl submit, qwl plan, qwl backends)", "hosts": list(JOB_SERVICE)},
        "managed_workflows": {"what": "uploading and running a managed workflow, and reading its job's status "
                                      "(runtime: managed_workflow)", "hosts": functions},
        "functions_catalog": {"what": "calling a function of the IBM Quantum Functions catalog, or an uploaded "
                                      "managed workflow (invoke)", "hosts": functions},
        "result_storage": storage,
    }


def network_hint(error):
    """If ``error`` (an exception, or the text of one) reads like a host that could not be reached, say which
    host and that it has to be allowed; otherwise ''. IBM's clients report a blocked host as a problem with
    the credentials, which it is not."""
    import re

    text, seen = "", set()
    while error is not None and not isinstance(error, str) and id(error) not in seen:
        seen.add(id(error))                     # the error, and the errors that caused it
        text += f" {type(error).__name__}: {error}"
        error = error.__cause__ or error.__context__
    if isinstance(error, str):
        text += " " + error
    blocked = ("ProxyError", "Tunnel connection failed", "Max retries exceeded", "ConnectionError", "ConnectTimeout",
               "Connection refused", "Name or service not known", "NameResolutionError", "timed out",
               "Temporary failure in name resolution", "Could not reach")
    job_service = ("quantum.cloud.ibm.com", "iam.cloud.ibm.com", "api.global-search-tagging.cloud.ibm.com",
                   "globalcatalog.cloud.ibm.com")
    if not any(sign in text for sign in blocked):
        if "Unable to retrieve instances" in text:      # IBM's client says this for a blocked host and for a bad key
            return ("This has two common causes. If this machine limits which sites it can reach, IBM's client needs "
                    "all of these allowed: " + ", ".join(job_service) + ". Otherwise the key or the instance is "
                    "wrong. Either way it is for the person to fix; do not read or repair the key yourself.")
        return ""
    named = re.findall(r"host='([^']+)'", text) + re.findall(r"https?://([A-Za-z0-9.-]+)", text)
    hosts = [h for h in named if h.endswith((".ibm.com", ".appdomain.cloud", ".cloud.ibm.com"))]
    host = hosts[0] if hosts else ("qiskit-serverless.quantum.ibm.com" if "Functions service" in text else None)
    if host is None:
        return ("IBM could not be reached from here. This is a matter of the network, not of the key. If this "
                "machine limits which sites it can reach, these have to be allowed: " + ", ".join(job_service)
                + "; for managed workflows and the Functions catalog also qiskit-serverless.quantum.ibm.com and "
                "the storage host their results are downloaded from "
                "(s3.<region>.cloud-object-storage.appdomain.cloud).")
    if "cloud-object-storage" in host:
        what = ("the results of managed workflow and catalog function jobs are downloaded from it; it is IBM Cloud "
                "Object Storage, and the host depends on the region")
    elif "serverless" in host:
        what = "managed workflows and the Functions catalog are reached through it"
    else:
        what = "IBM's client uses it to sign in and to reach the job service"
    return (f"{host} could not be reached from here ({what}). This is a matter of the network, not of the key: "
            f"nothing here shows the credentials were refused. If this machine limits which sites it can reach, "
            f"have {host} allowed.")


EMBEDDED = (network_hint,)
