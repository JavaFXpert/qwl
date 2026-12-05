"""python -m qwl_service: serve on QWL_SERVICE_HOST:QWL_SERVICE_PORT (127.0.0.1:8000 by default), one worker."""

import logging
import os

import uvicorn

from .app import create_app

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(), host=os.environ.get("QWL_SERVICE_HOST", "127.0.0.1"),
                port=int(os.environ.get("QWL_SERVICE_PORT", "8000")), workers=1)
