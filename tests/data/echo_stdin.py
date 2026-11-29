"""A worker that reads one JSON value on standard input and prints one JSON value."""
import json
import sys
import time

request = json.load(sys.stdin)
time.sleep(request.get("sleep", 0))
print(json.dumps({"total": sum(request["counts"].values()), "label": request["label"]}))
