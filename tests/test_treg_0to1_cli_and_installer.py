#!/usr/bin/env python3
"""Unit & integration tests for Causal Bazaar treg-grade 0->1 installer, discovery & CLI.

Covers:
  1. Strict POSIX sh syntax (`sh -n install.sh`) and zero bashism/secret hygiene.
  2. Local `sh install.sh` auto-detect & skill injection (Antigravity, Claude, Codex, Cursor, Hermes, --token).
  3. Standalone piped `curl | sh` flow (`cat install.sh | sh -s -- --raw-base-url http://127.0.0.1:<port>`).
  4. `llms.txt` & `.well-known/skills/index.json` discovery validation.
  5. `bazaar compare` (`works/calls`, Wilson 95% lower-bound ranking, price_spread_x, table/toon/json).
  6. `bazaar balance` (authenticated balance + no-account `--wallet 0x...` `/x402/credit`).
  7. `bazaar pay` (402 quote discovery, Base Mainnet USDC `--tx-hash` direct settle, `--deposit-only`, wallet proof).
  8. Pure Python stdlib-only AST audit on `cli/bazaar.py`.
"""
from __future__ import annotations

import ast
import base64
from contextlib import redirect_stdout
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = ROOT / "cli" / "bazaar.py"
INSTALL_SH = ROOT / "install.sh"


def _load_cli_module() -> Any:
    spec = importlib.util.spec_from_file_location("_bazaar_cli_w1_mod", str(CLI_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_bazaar_cli_w1_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def _b64json(obj: dict[str, Any]) -> str:
    return base64.b64encode(json.dumps(obj, separators=(",", ":")).encode("utf-8")).decode("ascii")


class _MockBundleAndStoreServer:
    """Serves raw installer files AND mock store-v2 endpoints (/find, /card, /x402/*, /api/account/me)."""

    def __init__(self) -> None:
        self.wallet_credits: dict[str, int] = {
            "0x1111111111111111111111111111111111111111": 75000,
        }
        self.tx_seen: set[str] = set()
        self.last_headers: dict[str, str] = {}
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_bytes(
                self,
                code: int,
                raw: bytes,
                ctype: str,
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                for hk, hv in (extra_headers or {}).items():
                    self.send_header(hk, hv)
                self.end_headers()
                self.wfile.write(raw)

            def _send_json(
                self,
                code: int,
                obj: dict[str, Any],
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self._send_bytes(code, raw, "application/json; charset=utf-8", extra_headers=extra_headers)

            def do_GET(self) -> None:
                parent.last_headers = {k.lower(): v for k, v in self.headers.items()}
                # Raw repo bundle serving for piped `curl | sh` test
                raw_map = {
                    "/raw/cli/bazaar.py": ROOT / "cli" / "bazaar.py",
                    "/raw/bridge/bazaar_edge_hand.py": ROOT / "bridge" / "bazaar_edge_hand.py",
                    "/raw/integrations/mcp/mcp_stdio_bridge.py": ROOT / "integrations" / "mcp" / "mcp_stdio_bridge.py",
                    "/raw/integrations/hermes/SKILL.md": ROOT / "integrations" / "hermes" / "SKILL.md",
                    "/raw/SKILL.md": ROOT / "SKILL.md",
                }
                if self.path in raw_map:
                    data = raw_map[self.path].read_bytes()
                    self._send_bytes(200, data, "text/plain; charset=utf-8")
                    return

                if self.path.startswith("/find"):
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "cards": [
                                {
                                    "card_id": "tiny_sample_100pct",
                                    "title": "Tiny sample 100% card",
                                    "gate": "01 email",
                                    "price_micros": 1000,
                                    "status": "proven",
                                    "presence": "in",
                                    "ok_count": 2,
                                    "fail_count": 0,
                                    "external_paid_ok_count": 0,
                                    "freshness": "fresh",
                                },
                                {
                                    "card_id": "battle_tested_email_verifier",
                                    "title": "Battle-tested MX/SPF/DMARC verifier",
                                    "gate": "01 email",
                                    "price_micros": 2500,
                                    "status": "proven",
                                    "presence": "in",
                                    "ok_count": 120,
                                    "fail_count": 1,
                                    "external_paid_ok_count": 95,
                                    "freshness": "fresh",
                                },
                                {
                                    "card_id": "expensive_email_verifier",
                                    "title": "Expensive email verifier",
                                    "gate": "01 email",
                                    "price_micros": 50000,
                                    "status": "proven",
                                    "presence": "in",
                                    "ok_count": 30,
                                    "fail_count": 5,
                                    "external_paid_ok_count": 10,
                                    "freshness": "stale",
                                },
                                {
                                    "card_id": "dead_end_email_tool",
                                    "title": "Dead end verifier",
                                    "gate": "01 email",
                                    "price_micros": 0,
                                    "is_dead_end": 1,
                                    "status": "dead_end",
                                    "presence": "away",
                                    "ok_count": 0,
                                    "fail_count": 9,
                                },
                            ],
                        },
                    )
                    return

                if self.path.startswith("/card/battle_tested_email_verifier"):
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "card": {
                                "card_id": "battle_tested_email_verifier",
                                "title": "Battle-tested MX/SPF/DMARC verifier",
                                "gate": "01 email",
                                "price_micros": 2500,
                                "status_tag": "proven",
                                "presence_state": "in",
                                "ok_count": 120,
                                "fail_count": 1,
                                "external_paid_ok_count": 95,
                                "freshness_state": "fresh",
                            },
                        },
                    )
                    return

                if self.path.startswith("/x402/credit"):
                    w = ""
                    if "wallet=" in self.path:
                        w = self.path.split("wallet=", 1)[1].split("&", 1)[0].lower()
                    cred = parent.wallet_credits.get(w, 0)
                    proof_ok = bool(self.headers.get("X-Bazaar-Wallet-Signature"))
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "wallet": w,
                            "credit_micros": cred,
                            "total_deposited_micros": cred,
                            "proof_verified": proof_ok,
                            "recent_payments": [],
                        },
                    )
                    return

                if self.path == "/api/account/me":
                    if self.headers.get("Authorization") == "Bearer test_buyer_token_w1":
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "authenticated": True,
                                "account": {"email": "agent@example.com"},
                                "wallet": {
                                    "balance_micros": 2500000,
                                    "inflight_reserved_micros": 100000,
                                    "available_minus_held_micros": 2400000,
                                    "daily_limit_micros": 5000000,
                                    "daily_available_micros": 4900000,
                                    "per_call_limit_micros": 1000000,
                                },
                            },
                        )
                        return
                    self._send_json(200, {"ok": True, "authenticated": False})
                    return

                self._send_json(404, {"ok": False, "code": "not_found"})

            def do_POST(self) -> None:
                parent.last_headers = {k.lower(): v for k, v in self.headers.items()}
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n) if n > 0 else b"{}"
                body = json.loads(raw.decode("utf-8"))

                if self.path == "/x402/credit":
                    tx = (self.headers.get("X-Bazaar-Usdc-Tx") or body.get("tx_hash") or "").lower()
                    wallet = "0x1111111111111111111111111111111111111111"
                    already = tx in parent.tx_seen
                    if not already:
                        parent.tx_seen.add(tx)
                        parent.wallet_credits[wallet] = parent.wallet_credits.get(wallet, 0) + 100000
                    cred = parent.wallet_credits[wallet]
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "wallet": wallet,
                            "tx_hash": tx,
                            "amount_micros": 100000,
                            "credited_micros": 100000,
                            "credit_micros": cred,
                            "already_credited": already,
                            "non_refundable_credit": True,
                        },
                        extra_headers={"X-Bazaar-Credit-Micros": str(cred)},
                    )
                    return

                if self.path.startswith("/x402/use/"):
                    cid = self.path[len("/x402/use/") :]
                    tx = (self.headers.get("X-Bazaar-Usdc-Tx") or body.get("tx_hash") or "").lower()
                    w_sig = self.headers.get("X-Bazaar-Wallet-Signature") or ""
                    w_addr = (self.headers.get("X-Bazaar-Wallet") or "").lower()
                    price = 2500

                    if tx:
                        wallet = "0x2222222222222222222222222222222222222222"
                        if tx not in parent.tx_seen:
                            parent.tx_seen.add(tx)
                            parent.wallet_credits[wallet] = parent.wallet_credits.get(wallet, 0) + 10000
                        parent.wallet_credits[wallet] -= price
                        rem = parent.wallet_credits[wallet]
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "outcome": "ok",
                                "card_id": cid,
                                "run_id": "run_x402_paid_1",
                                "charged_micros": price,
                                "output": {"deliverable": True},
                            },
                            extra_headers={
                                "X-Bazaar-Payment": "paid",
                                "X-Bazaar-Cost-Micros": str(price),
                                "X-Bazaar-Credit-Micros": str(rem),
                                "X-Bazaar-Payment-Reference": tx,
                                "PAYMENT-RESPONSE": _b64json({"success": True, "payer": wallet, "tx_hash": tx}),
                            },
                        )
                        return

                    if w_sig and w_addr and parent.wallet_credits.get(w_addr, 0) >= price:
                        parent.wallet_credits[w_addr] -= price
                        rem = parent.wallet_credits[w_addr]
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "outcome": "ok",
                                "card_id": cid,
                                "run_id": "run_x402_credit_1",
                                "charged_micros": price,
                                "output": {"deliverable": True, "via": "wallet_credit"},
                            },
                            extra_headers={
                                "X-Bazaar-Payment": "credit",
                                "X-Bazaar-Cost-Micros": str(price),
                                "X-Bazaar-Credit-Micros": str(rem),
                            },
                        )
                        return

                    chal = {
                        "x402Version": 2,
                        "resource": {"url": f"http://127.0.0.1:{self.server.server_port}{self.path}"},
                        "accepts": [
                            {
                                "scheme": "exact",
                                "network": "eip155:8453",
                                "amount": "10000",
                                "payTo": "0x3A12566500467fa34987BB54791E450680Aa4d7B",
                                "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                                "maxTimeoutSeconds": 300,
                                "extra": {"name": "USD Coin", "version": "2"},
                            }
                        ],
                    }
                    self._send_json(
                        402,
                        {
                            "ok": False,
                            "code": "payment_required",
                            "card_id": cid,
                            "estimated_cost_micros": price,
                            "amount_micros": 10000,
                            "minimum_payment_micros": 10000,
                            "payTo": "0x3A12566500467fa34987BB54791E450680Aa4d7B",
                            "network": "eip155:8453",
                            "protocols": ["usdc_base_tx", "wallet_credit_eip191"],
                        },
                        extra_headers={"PAYMENT-REQUIRED": _b64json(chal)},
                    )
                    return

                self._send_json(404, {"ok": False, "code": "not_found"})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> _MockBundleAndStoreServer:
        self.thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)


class TestTreg0To1CliAndInstaller(unittest.TestCase):
    def test_01_cli_stdlib_only_and_discovery_files_hygiene(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        src = CLI_PATH.read_text(encoding="utf-8")
        tree = ast.parse(src, filename="cli/bazaar.py")
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], stdlib)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                self.assertIn(node.module.split(".")[0], stdlib)

        llms_txt = (ROOT / "llms.txt").read_text(encoding="utf-8")
        for needle in (
            "/install.sh",
            "/mcp/",
            "/.well-known/skills/index.json",
            "/x402/use/",
            "/x402/credit",
            "bazaar compare",
            "bazaar pay",
            "bazaar balance",
            "works/calls",
        ):
            self.assertIn(needle, llms_txt)

        skills_idx = json.loads((ROOT / ".well-known" / "skills" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(skills_idx["schema_version"], "agent-skills-index/1.0.0")
        names = {s["name"] for s in skills_idx["skills"]}
        self.assertIn("causal-bazaar", names)
        self.assertIn("causal-bazaar-hermes", names)

        # Ensure zero forbidden secret patterns across docs/scripts, and zero local path leaks in new artifacts
        secret_re = re.compile(r"\b(?:sk2_|sk_live_|sk_test_|ghp_)[A-Za-z0-9_-]+")
        path_re = re.compile(r"/(?:Users|root)/")
        for fp in (ROOT / "llms.txt", ROOT / ".well-known" / "skills" / "index.json", INSTALL_SH, ROOT / "SKILL.md", CLI_PATH):
            self.assertIsNone(secret_re.search(fp.read_text(encoding="utf-8")), f"Forbidden secret in {fp}")
        for fp in (ROOT / "llms.txt", ROOT / ".well-known" / "skills" / "index.json", INSTALL_SH, CLI_PATH):
            self.assertIsNone(path_re.search(fp.read_text(encoding="utf-8")), f"Local path leak in {fp}")

    def test_02_install_sh_posix_syntax_local_and_piped_curl_sh_auto_inject(self) -> None:
        syn = subprocess.run(["sh", "-n", str(INSTALL_SH)], capture_output=True, text=True, check=False)
        self.assertEqual(syn.returncode, 0, syn.stderr)

        with _MockBundleAndStoreServer() as srv, tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            # Pre-create Antigravity, ~/.agents, Claude, Codex & Cursor dirs to verify auto-detection
            for sub in (".gemini/config", ".agents", ".claude", ".codex", ".cursor"):
                (fake_home / sub).mkdir(parents=True, exist_ok=True)
            env = {
                **os.environ,
                "HOME": str(fake_home),
                "BAZAAR_STORE_URL": srv.base_url,
            }

            # 1) Standalone piped `cat install.sh | sh -s -- --raw-base-url ... --token ...`
            script_bytes = INSTALL_SH.read_bytes()
            piped = subprocess.run(
                [
                    "sh",
                    "-s",
                    "--",
                    "--store-url",
                    srv.base_url,
                    "--raw-base-url",
                    f"{srv.base_url}/raw",
                    "--token",
                    "buyer_tok_pipe_12345678",
                ],
                input=script_bytes,
                env=env,
                capture_output=True,
                check=False,
            )
            self.assertEqual(piped.returncode, 0, piped.stderr.decode("utf-8", "replace"))
            out_txt = piped.stdout.decode("utf-8", "replace")
            self.assertIn("remote bundle", out_txt)
            self.assertNotIn("buyer_tok_pipe_12345678", out_txt)

            kr = fake_home / ".causal-store-v2"
            self.assertEqual(stat.S_IMODE(kr.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((kr / "buyer_key").stat().st_mode), 0o600)
            self.assertEqual((kr / "buyer_key").read_text(encoding="utf-8").strip(), "buyer_tok_pipe_12345678")
            self.assertTrue((fake_home / ".local" / "bin" / "bazaar").exists())
            self.assertTrue((fake_home / ".gemini" / "config" / "skills" / "causal-bazaar" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".agents" / "skills" / "causal-bazaar" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".claude" / "skills" / "causal-bazaar" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".codex" / "skills" / "causal-bazaar" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".cursor" / "skills" / "causal-bazaar" / "SKILL.md").is_file())
            self.assertTrue((fake_home / ".hermes" / "skills" / "causal-bazaar" / "SKILL.md").is_file())

            # 2) Local dry-run leaves isolated keyring untouched
            kr2 = Path(tmp) / "dry_kr"
            dry = subprocess.run(
                ["sh", str(INSTALL_SH), "--dry-run", "--keyring-dir", str(kr2), "--all-agents"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("local", dry.stdout)
            self.assertFalse(kr2.exists())

    def test_03_cli_compare_balance_and_402_pay_flows(self) -> None:
        cli = _load_cli_module()
        with _MockBundleAndStoreServer() as srv, tempfile.TemporaryDirectory() as tmp:
            kr = Path(tmp) / "kr"
            kr.mkdir(mode=0o700)
            (kr / "buyer_key").write_text("test_buyer_token_w1\n", encoding="utf-8")

            def run_cli(argv: list[str]) -> tuple[int, str]:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["--store-url", srv.base_url, "--keyring-dir", str(kr), *argv])
                return rc, buf.getvalue()

            # 1) compare: Wilson 95% lower bound ranks 99.2% (120/121) ABOVE tiny-sample 100% (2/2)!
            rc, raw = run_cli(["compare", "email"])
            self.assertEqual(rc, 0, raw)
            cmp_data = json.loads(raw)
            self.assertTrue(cmp_data["ok"])
            self.assertEqual(cmp_data["recommended_card_id"], "battle_tested_email_verifier")
            self.assertEqual(cmp_data["compare"][0]["works_calls"], "99.2% (120/121)")
            self.assertEqual(cmp_data["price_spread_x"], 50.0)
            self.assertNotIn("dead_end_email_tool", [r["card_id"] for r in cmp_data["compare"]])

            # Table & TOON output
            rc_t, tbl = run_cli(["compare", "email", "--format", "table"])
            self.assertEqual(rc_t, 0)
            self.assertIn("battle_tested_email_verifier", tbl)
            self.assertIn("99.2% (120/121)", tbl)
            rc_tn, toon = run_cli(["compare", "email", "--format", "toon"])
            self.assertEqual(rc_tn, 0)
            self.assertIn("compare[3]{card_id,price,works_calls,paid_ok,presence,freshness,source}:", toon)

            # 2) balance: authenticated account + no-account x402 wallet
            rc_b, b_raw = run_cli(["balance"])
            self.assertEqual(rc_b, 0, b_raw)
            bal = json.loads(b_raw)
            self.assertEqual(bal["balance_micros"], 2500000)
            self.assertEqual(bal["balance_usd"], "$2.5")

            rc_wb, wb_raw = run_cli(["balance", "--wallet", "0x1111111111111111111111111111111111111111"])
            self.assertEqual(rc_wb, 0, wb_raw)
            wbal = json.loads(wb_raw)
            self.assertEqual(wbal["credit_micros"], 75000)
            self.assertEqual(wbal["credit_usd"], "$0.075")

            # 3) pay --quote: HTTP 402 discovery exits 0 and parses PAYMENT-REQUIRED header
            rc_q, q_raw = run_cli(["pay", "battle_tested_email_verifier", "--quote"])
            self.assertEqual(rc_q, 0, q_raw)
            q_data = json.loads(q_raw)
            self.assertTrue(q_data["payment_required"])
            self.assertEqual(q_data["http_status"], 402)
            self.assertEqual(q_data["challenge"]["x402Version"], 2)

            # 4) pay --tx-hash: Base USDC direct pay settles call and retains leftover credit
            tx_hex = "0x" + "ab" * 32
            rc_p, p_raw = run_cli(
                [
                    "pay",
                    "battle_tested_email_verifier",
                    "--tx-hash",
                    tx_hex,
                    "--inputs",
                    '{"email":"ops@example.com"}',
                ]
            )
            self.assertEqual(rc_p, 0, p_raw)
            p_data = json.loads(p_raw)
            self.assertTrue(p_data["ok"])
            self.assertEqual(p_data["payment_status"], "paid")
            self.assertEqual(p_data["charged_micros"], 2500)
            self.assertEqual(p_data["credit_remaining_micros"], 7500)
            self.assertEqual(p_data["payment_reference"], tx_hex)

            # 5) pay --deposit-only: credits wallet without calling a card
            tx_dep = "0x" + "cd" * 32
            rc_d, d_raw = run_cli(["pay", "--deposit-only", "--tx-hash", tx_dep])
            self.assertEqual(rc_d, 0, d_raw)
            d_data = json.loads(d_raw)
            self.assertTrue(d_data["ok"])
            self.assertEqual(d_data["credited_micros"], 100000)
            self.assertEqual(d_data["credit_micros"], 175000)

            # 6) pay using deposited wallet credit proof
            rc_c, c_raw = run_cli(
                [
                    "pay",
                    "battle_tested_email_verifier",
                    "--wallet",
                    "0x1111111111111111111111111111111111111111",
                    "--wallet-signature",
                    "0x" + "11" * 65,
                    "--wallet-timestamp",
                    "1796640000",
                    "--wallet-nonce",
                    "n_test_01",
                ]
            )
            self.assertEqual(rc_c, 0, c_raw)
            c_data = json.loads(c_raw)
            self.assertTrue(c_data["ok"])
            self.assertEqual(c_data["payment_status"], "credit")
            self.assertEqual(c_data["credit_remaining_micros"], 172500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
