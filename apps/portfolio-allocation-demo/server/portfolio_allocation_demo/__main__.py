"""python -m portfolio_allocation_demo                 serve the demo (PORT, default 8000)
python -m portfolio_allocation_demo passphrase      make the presenter's PORTFOLIO_ALLOCATION_DEMO_PRESENTER entry; asks for the passphrase
                                      at a terminal and prints only its hash"""

import getpass
import logging
import os
import sys


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["passphrase"]:
        from .passphrase import hash_passphrase

        if not sys.stdin.isatty():
            print("error: run this at a terminal: it asks for the passphrase without showing it", file=sys.stderr)
            return 2
        first = getpass.getpass("Presenter passphrase (at least 12 characters): ")
        if len(first) < 12:
            print("error: use at least 12 characters", file=sys.stderr)
            return 2
        if getpass.getpass("Again: ") != first:
            print("error: the two did not match", file=sys.stderr)
            return 2
        print(hash_passphrase(first))
        print("Put that line in PORTFOLIO_ALLOCATION_DEMO_PRESENTER (a secret of the demo's host).", file=sys.stderr)
        return 0
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    import uvicorn

    from .app import create_app

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), proxy_headers=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
