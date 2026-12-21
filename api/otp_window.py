"""Dedicated local-only OTP monitor window (development use only).

Listens on UDP 127.0.0.1:8765 for OTP notifications emitted by the backend
when AMAL_ENV=development and AMAL_OTP_DEV_WINDOW=true.
Nothing is written to disk, SQLite, or log files; SQLite keeps SHA-256 hashes only.
"""

from __future__ import annotations

import json
import socket

HOST = "127.0.0.1"
PORT = 8765


def main() -> None:
    print("=" * 56)
    print("  AMAL Platform - OTP Window (Local Dev Only)")
    print(f"  Listening on {HOST}:{PORT} (in-memory only)")
    print("  SQLite stays SHA-256 hashed. Nothing saved to disk.")
    print("=" * 56)
    print("Waiting for OTP codes...\n")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((HOST, PORT))
    except OSError as exc:
        print(f"[INFO] Could not bind {HOST}:{PORT} ({exc}).")
        print("Another OTP window may already be open.")
        return

    try:
        while True:
            raw, _addr = sock.recvfrom(2048)
            try:
                data = json.loads(raw.decode("utf-8"))
                ts = str(data.get("timestamp", "--:--:--"))
                email = str(data.get("email", "***"))
                code = str(data.get("code", "------"))
                ttl = int(data.get("expires_in_seconds", 600))
                spaced = " ".join(code)
            except (ValueError, TypeError, json.JSONDecodeError):
                continue

            print("-" * 44)
            print(f"  [{ts}] Account : {email}")
            print(f"  OTP CODE     : {spaced}")
            print(f"  Expires in   : {ttl // 60} min")
            print("-" * 44 + "\n", flush=True)
    except KeyboardInterrupt:
        print("\nOTP window closed.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
