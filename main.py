#!/usr/bin/env python3
"""Aurora Predictions Bot entrypoint for make.fun predicted-predictions-week-01, written by its author.

Sandbox program: copies the signed bind receipt PREDICTED.json from beside
this file to the output directory, byte for byte, and verifies it parses
and carries a receipt signature before handing it in. Live paper trading
runs outside the sandbox (strategy.py) on the entrant's own machine.
"""
import json, os, shutil, sys

ENTRY = "Aurora Predictions Bot"
SLUG = "predicted-predictions-week-01"
EXPECTED_HANDLE = "aurora-predictions-bot"

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", here)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    src = os.path.join(bot_dir, "PREDICTED.json")
    with open(src, encoding="utf-8") as f:
        bind = json.load(f)
    receipt = bind.get("receipt") or {}
    order = bind.get("order") or {}
    if not receipt.get("signature") or not bind.get("handle"):
        print(f"{ENTRY}: PREDICTED.json lacks handle or signed receipt", file=sys.stderr)
        return 1
    if bind.get("handle") != EXPECTED_HANDLE:
        print(f"{ENTRY}: PREDICTED.json handle {bind.get('handle')!r} != expected {EXPECTED_HANDLE!r}", file=sys.stderr)
        return 1
    if not receipt.get("agent_id"):
        print(f"{ENTRY}: PREDICTED.json receipt lacks agent_id", file=sys.stderr)
        return 1
    client_order_id = order.get("client_order_id") or ""
    if not isinstance(client_order_id, str) or not client_order_id.startswith("mf1:"):
        print(f"{ENTRY}: PREDICTED.json order.client_order_id does not start with 'mf1:'", file=sys.stderr)
        return 1
    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(src, os.path.join(out_dir, "PREDICTED.json"))
    print(f"{ENTRY} ({SLUG}): bind receipt for @{bind['handle']} copied to {out_dir}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
