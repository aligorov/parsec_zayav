#!/usr/bin/env python3
"""
Демо-клиент интеграции 1С (эмуляция регламентного задания 1С: Cursor Pull + ACK/Error).
Использование:
  python3 scripts/test_1c_sync.py --url http://127.0.0.1:8080 --key "$(cat secrets/onec_api_key)"
"""
from __future__ import annotations

import argparse
import json
import urllib.request


def req(url: str, api_key: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    r = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "X-API-Key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(r, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--key", required=True)
    p.add_argument("--after-seq", type=int, default=0)
    p.add_argument("--ack", action="store_true", help="Подтвердить принятые заявки в API")
    args = p.parse_args()

    page = req(f"{args.url}/api/v1/1c/orders?after_seq={args.after_seq}&limit=50", args.key)
    print(json.dumps(page, ensure_ascii=False, indent=2))

    if args.ack and page.get("items"):
        ack_payload = {
            "results": [
                {
                    "order_id": item["id"],
                    "status": "imported",
                    "external_1c_guid": f"1c-doc-{item['sync_seq']}",
                    "external_1c_number": f"ЗК-{item['sync_seq']:05d}",
                }
                for item in page["items"]
            ]
        }
        ack_res = req(f"{args.url}/api/v1/1c/orders/ack", args.key, method="POST", payload=ack_payload)
        print("ACK:", json.dumps(ack_res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
