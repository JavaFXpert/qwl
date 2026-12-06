"""python -m qwl_service             serve on QWL_SERVICE_HOST:QWL_SERVICE_PORT (127.0.0.1:8000), one worker;
                                    the port is PORT when only that is set, as a host such as Render sets it
python -m qwl_service new-key NAME  make an API key for NAME, and the entry the service is given for it"""

import logging
import os
import sys

from .auth import NAME, hash_key, new_key


def address(env) -> tuple:
    """Where to listen: QWL_SERVICE_HOST and QWL_SERVICE_PORT, else the PORT a host gives, else 8000."""
    return env.get("QWL_SERVICE_HOST", "127.0.0.1"), int(env.get("QWL_SERVICE_PORT") or env.get("PORT") or "8000")


def main(argv):
    if argv[:1] == ["new-key"]:
        if len(argv) != 2 or not NAME.fullmatch(argv[1]):
            print("usage: python -m qwl_service new-key NAME   (NAME: letters, digits, . _ @ -)", file=sys.stderr)
            return 2
        key = new_key()
        print(f"key for {argv[1]} (give it to them; it is not kept anywhere and is shown only now):\n  {key}\n"
              f"entry for QWL_SERVICE_APPROVER_KEYS (a person who approves plans) or QWL_SERVICE_PLANNER_KEYS:\n"
              f"  {argv[1]}={hash_key(key)}")
        return 0
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    import uvicorn

    from .app import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host, port = address(os.environ)
    uvicorn.run(create_app(), host=host, port=port, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
