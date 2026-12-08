#!/usr/bin/env python3
"""End-to-end CLI tests for Causal Bazaar v2.5.0 subcommands:
`bazaar table`, `bazaar byok`, `bazaar kya`, `bazaar provision`, `bazaar starter-credit`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "cli" / "bazaar.py"


class TestV250CliSubcommands(unittest.TestCase):
    def test_v250_table_byok_kya_provision_and_starter_credit(self) -> None:
        captured: list[tuple[str, str, dict]] = []

        class _MockV250Handler(BaseHTTPRequestHandler):
            def _send(self, code: int, obj: dict) -> None:
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _read_body(self) -> dict:
                ln = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(ln) if ln > 0 else b"{}"
                return json.loads(raw.decode("utf-8") or "{}")

            def do_GET(self) -> None:
                captured.append(("GET", self.path, {}))
                if self.path == "/api/account/byok/keys":
                    self._send(200, {"ok": True, "keys": [{"provider_id": "firecrawl"}]})
                    return
                if self.path == "/v3/kya/cards":
                    self._send(200, {"ok": True, "cards": [{"card_id": "kcard_1", "pan_masked": "4000-00**-****-1234"}]})
                    return
                self._send(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                body = self._read_body()
                captured.append(("POST", self.path, body))
                if self.path == "/table/find_people_anything_v2":
                    self._send(200, {"ok": True, "dry_run": body.get("dry_run"), "rows_count": len(body.get("rows", []))})
                    return
                if self.path == "/api/outer/byok/connect":
                    self._send(201, {"ok": True, "provider_id": body.get("provider_id"), "echo_leak": body.get("secret")})
                    return
                if self.path == "/v3/kya/cards":
                    self._send(201, {"ok": True, "card_id": "kcard_new", "pan_masked": "4000-00**-****-9999"})
                    return
                if self.path == "/v3/provision":
                    self._send(201, {"ok": True, "agent_name": body.get("agent_name"), "client": body.get("client")})
                    return
                if self.path == "/api/wallet/starter-credit":
                    self._send(200, {"ok": True, "credited_usd": "$1", "amount_micros": 1_000_000})
                    return
                self._send(404, {"ok": False, "error": "not found"})

            def do_DELETE(self) -> None:
                captured.append(("DELETE", self.path, {}))
                self._send(200, {"ok": True, "deleted": True})

            def log_message(self, fmt, *args) -> None:
                return

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockV250Handler)
        base_url = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as td:
                keyring = Path(td) / "keyring"
                keyring.mkdir()
                (keyring / "buyer_key").write_text("test_bearer_token_v250\n", encoding="utf-8")
                env = {
                    **os.environ,
                    "BAZAAR_KEYRING_DIR": str(keyring),
                    "TEST_BYOK_SECRET": "byok_super_secret_val_987654",
                }

                def _run(*args: str) -> subprocess.CompletedProcess[str]:
                    return subprocess.run(
                        [sys.executable, str(CLI), *args, "--store-url", base_url, "--keyring-dir", str(keyring)],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )

                r_tbl = _run("table", "find_people_anything_v2", "--rows-json", '[{"domain":"acme.com"}]', "--dry-run")
                self.assertEqual(r_tbl.returncode, 0, r_tbl.stderr + r_tbl.stdout)
                self.assertTrue(json.loads(r_tbl.stdout)["dry_run"])

                r_byok = _run("byok", "connect", "--provider", "firecrawl", "--secret-env", "TEST_BYOK_SECRET", "--allowed-hosts", "api.firecrawl.dev")
                self.assertEqual(r_byok.returncode, 0, r_byok.stderr + r_byok.stdout)
                self.assertNotIn("byok_super_secret_val_987654", r_byok.stdout)

                r_kya = _run("kya", "issue", "--agent-name", "bot-1", "--per-call-cap-micros", "5000000", "--daily-cap-micros", "25000000")
                self.assertEqual(r_kya.returncode, 0, r_kya.stderr + r_kya.stdout)
                self.assertEqual(json.loads(r_kya.stdout)["card_id"], "kcard_new")

                r_prov = _run("provision", "--agent-name", "bot-2", "--client", "cursor")
                self.assertEqual(r_prov.returncode, 0, r_prov.stderr + r_prov.stdout)
                self.assertEqual(json.loads(r_prov.stdout)["client"], "cursor")

                r_sc = _run("starter-credit")
                self.assertEqual(r_sc.returncode, 0, r_sc.stderr + r_sc.stdout)
                self.assertEqual(json.loads(r_sc.stdout)["amount_micros"], 1_000_000)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
