"""Check the configured model endpoint without sending an image."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from forma.settings import MODEL_VARS, load_env
load_env(MODEL_VARS)
from forma.brain import Brain, MODEL, credential


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inference", action="store_true",
        help="Send a billable text probe outside the scene usage ledger.",
    )
    args = parser.parse_args()

    if MODEL == "unconfigured":
        parser.error("Set FORMA_MODEL before checking access")
    if not args.inference:
        # Use the same TLS and model checks as a scene request, then stop before POST.
        connection, transport = Brain.ready(credential())
        connection.close()
        print(json.dumps({"model": MODEL, "status": "ready", **transport}))
        return

    payload = {
        "model": MODEL,
        "input": "Reply with READY.",
        "store": False,
        "max_output_tokens": 128,
    }
    response = Brain.request(json.dumps(payload).encode("utf-8"))
    status = response.get("status")
    print(json.dumps({
        "model": response.get("model"),
        "status": status,
        "output_tokens": (response.get("usage") or {}).get("output_tokens"),
    }))
    if status != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
