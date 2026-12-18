"""Restartable, bounded local folder import through a running Invoice Buddy API."""

import argparse
import http.client
import json
import os
import secrets
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv


def send(path, key, port):
    if path.stat().st_size > 10 * 1024 * 1024:
        return "too large"
    boundary = secrets.token_hex(24)
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="invoice.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=360)
    try:
        conn.request(
            "POST",
            "/invoices/upload",
            body,
            {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "X-API-Key": key,
            },
        )
        response = conn.getresponse()
        if response.status in (401, 503):
            raise SystemExit(
                "Check workspace key or model availability and rerun the import."
            )
        if response.status == 409:
            return "duplicate"
        if response.status == 200:
            return "imported"
        return json.loads(response.read()).get("detail", "failed")
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("Choose a directory of PDFs.")
    load_dotenv()
    key = os.environ["INVOICE_BUDDY_API_KEY"]
    counts = Counter()
    for path in sorted(args.folder.iterdir()):
        if not path.is_file() or path.is_symlink() or path.suffix.lower() != ".pdf":
            continue
        try:
            status = send(path, key, args.port)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            status = type(exc).__name__
        counts[status if status in ("duplicate", "imported") else "failed"] += 1
        print(path.name, status, flush=True)
    print(dict(counts))
    return int(bool(counts["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
