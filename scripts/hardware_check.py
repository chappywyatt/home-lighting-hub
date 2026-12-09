#!/usr/bin/env python3
"""Run the hub's hardware check and print one PASS/FAIL line per device. Stdlib only."""
import argparse
import json
import sys
import urllib.error
import urllib.request


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:8080", help="hub base URL")
    p.add_argument("--pin", help="hub PIN, if one is set")
    p.add_argument("--timeout", type=float, default=600,
                   help="seconds to wait for the hub (offline devices are retried; default 600)")
    args = p.parse_args(argv)

    req = urllib.request.Request(args.url.rstrip("/") + "/api/hardware-check", data=b"",
                                 method="POST")
    if args.pin:
        req.add_header("X-Hub-Pin", args.pin)
    try:
        with urllib.request.urlopen(req, timeout=args.timeout) as resp:
            results = json.load(resp)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"FAIL hardware check request: {e}", file=sys.stderr)
        return 1

    failed = False
    for r in results:
        if r.get("ok"):
            print(f"PASS {r['name']}")
        else:
            failed = True
            print(f"FAIL {r['name']}: {r.get('detail', 'unknown')}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
