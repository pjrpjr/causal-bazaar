#!/usr/bin/env python3
"""Comprehensive Unit, Red-Team, Coroner-Regression & Cross-Language Parity Suite for E20 Python SDK.

Run strictly with:
    python3 -W error::ResourceWarning -m unittest discover -s tests -p "test_x402_sdk_python.py" -v
"""
from __future__ import annotations

import ast
import base64
import hashlib
import http.server
import json
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sdk" / "python"))

import x402_bazaar_buyer as sdk  # noqa: E402


def _b64json(obj: dict[str, Any], *, urlsafe: bool = False) -> str:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if urlsafe:
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return base64.b64encode(raw).decode("ascii")


class _MockBazaarState:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.use_calls: list[dict[str, Any]] = []
        self.receipt_calls: list[str] = []
        self.mode: str = "ok"
        self.transient_503_remaining: int = 0
        self.post_402_503_remaining: int = 0
        self.receipt_502_html_remaining: int = 0
        self.unknown_polls_until_ok: int = 2
        self.reconcile_to_fail_zero: bool = False
        self.unknown_initial_charge: int = 0
        self.persist_unknown: bool = False
        self.double_402_attack: bool = False
        self.spoof_pay_to: str | None = None
        self.spoof_resource: str | None = None
        self.spoof_info_pay_to: str | None = None
        self.info_enabled: bool = True
        self.challenge_amount: int = 3000
        self.x402_then_unknown: bool = False
        self.spoof_idempotent_replay: bool = False
        self.overcharge_amount: int | None = None
        self.corrupt_charged: Any = None
        self.duplicate_402_header: bool = False
        self.slow_delay_sec: float = 0.0


class _MockBazaarServer:
    def __init__(self) -> None:
        self.state = _MockBazaarState()
        state = self.state

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_json(
                self,
                code: int,
                obj: dict[str, Any],
                extra_headers: list[tuple[str, str]] | dict[str, str] | None = None,
            ) -> None:
                raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                items = extra_headers.items() if isinstance(extra_headers, dict) else (extra_headers or [])
                for hk, hv in items:
                    self.send_header(hk, hv)
                self.end_headers()
                self.wfile.write(raw)

            def _send_html(self, code: int, html_text: str) -> None:
                raw = html_text.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/x402/info":
                    pay_to = state.spoof_info_pay_to or sdk.BAZAAR_BASE_USDC_PAY_TO
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "x402Version": 1,
                            "scheme": "exact",
                            "network": sdk.BASE_MAINNET_NETWORK,
                            "chainId": sdk.BASE_MAINNET_CHAIN_ID,
                            "asset": {
                                "symbol": "USDC",
                                "decimals": 6,
                                "contract": sdk.BASE_MAINNET_USDC_CONTRACT,
                            },
                            "payTo": pay_to,
                            "deposit_address": pay_to,
                            "minAmountMicros": 10000,
                            "minAmountUsd": "0.01",
                            "verifyEndpoint": f"http://127.0.0.1:{self.server.server_port}/api/wallet/usdc/verify",
                            "enabled": state.info_enabled,
                            "readiness": "ready" if state.info_enabled else "disabled",
                            "missing_env": [],
                            "trust_policy": {"zero_trace_resale": True},
                        },
                    )
                    return

                if self.path.startswith("/receipt/"):
                    rid = self.path[len("/receipt/") :]
                    state.receipt_calls.append(rid)
                    if state.receipt_502_html_remaining > 0:
                        state.receipt_502_html_remaining -= 1
                        self._send_html(502, "<html><body>502 Bad Gateway</body></html>")
                        return
                    n = len(state.receipt_calls)
                    if state.persist_unknown or n <= state.unknown_polls_until_ok:
                        self._send_json(
                            200,
                            {"ok": True, "receipt": {"run_id": rid, "outcome": "unknown", "charged_micros": 0}},
                        )
                    elif state.reconcile_to_fail_zero:
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "receipt": {
                                    "run_id": rid,
                                    "outcome": "fail",
                                    "charged_micros": 0,
                                    "paid_micros": 0,
                                    "output": {"error": "reconciled_fail_zero"},
                                },
                            },
                        )
                    else:
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "receipt": {
                                    "run_id": rid,
                                    "outcome": "ok",
                                    "charged_micros": 3000,
                                    "output": {"reconciled_value": 42},
                                    "receipt_sig": "sig_reconciled_ok",
                                },
                            },
                        )
                    return

                self._send_json(404, {"ok": False, "code": "not_found"})

            def do_POST(self) -> None:
                n_len = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n_len) if n_len > 0 else b"{}"
                body = json.loads(raw.decode("utf-8"))
                idem_hdr = self.headers.get("Idempotency-Key", "")
                x_pay = self.headers.get("X-PAYMENT", "")
                pay_sig = self.headers.get("PAYMENT-SIGNATURE", "")
                state.use_calls.append(
                    {
                        "path": self.path,
                        "idem_hdr": idem_hdr,
                        "idem_body": body.get("idem_key"),
                        "max_price_micros": body.get("max_price_micros"),
                        "x_payment": x_pay,
                        "payment_signature": pay_sig,
                    }
                )
                if state.slow_delay_sec > 0:
                    time.sleep(state.slow_delay_sec)

                if state.mode == "redirect":
                    self.send_response(307)
                    self.send_header("Location", "https://evil.example/steal-headers")
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return

                if not x_pay and not pay_sig and state.transient_503_remaining > 0:
                    state.transient_503_remaining -= 1
                    self._send_html(503, "<html><body>503 Service Temporarily Unavailable</body></html>")
                    return

                if (x_pay or pay_sig) and state.post_402_503_remaining > 0:
                    state.post_402_503_remaining -= 1
                    self._send_html(503, "<html><body>503 Post-Payment Transient</body></html>")
                    return

                if state.mode == "native_402":
                    self._send_json(
                        402,
                        {
                            "ok": False,
                            "code": "exceeds_max_price_micros",
                            "aborted_before_invoke": True,
                            "charged_micros": 0,
                            "card_id": "ndjson_1gbs_native_capi_aggregator",
                            "card_price_micros": 3000,
                            "max_price_micros": body.get("max_price_micros", 0),
                            "error": "Card price (3000 micros) exceeds max_price_micros; aborted at $0.",
                        },
                    )
                    return

                resource_url = state.spoof_resource or f"http://127.0.0.1:{self.server.server_port}{self.path}"

                if state.mode == "x402_v1":
                    if not x_pay or state.double_402_attack:
                        self._send_json(
                            402,
                            {
                                "x402Version": 1,
                                "error": "Payment Required",
                                "accepts": [
                                    {
                                        "scheme": "exact",
                                        "network": "base",
                                        "maxAmountRequired": str(state.challenge_amount),
                                        "resource": resource_url,
                                        "payTo": state.spoof_pay_to or sdk.BAZAAR_BASE_USDC_PAY_TO,
                                        "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                                        "maxTimeoutSeconds": 60,
                                        "extra": {"name": "USD Coin", "version": "2"},
                                    }
                                ],
                            },
                        )
                        return
                    env = json.loads(base64.b64decode(x_pay).decode("utf-8"))
                    auth = env["payload"]["authorization"]
                    sig = env["payload"]["signature"]
                    rebuilt = sdk.build_usdc_transfer_authorization(
                        from_address=auth["from"],
                        to_address=auth["to"],
                        value_micros=int(auth["value"]),
                        max_price_micros=int(auth["value"]),
                        valid_after=int(auth["validAfter"]),
                        valid_before=int(auth["validBefore"]),
                        nonce=auth["nonce"],
                        now_ts=int(auth["validAfter"]) + 30,
                    )
                    rec = sdk.ecrecover_address(rebuilt.digest, sig)
                    assert rec == auth["from"]
                    if state.x402_then_unknown:
                        self._send_json(
                            200,
                            {
                                "ok": False,
                                "status": "unknown",
                                "outcome": "unknown",
                                "run_id": "r_x402_unknown_locked",
                                "card_id": "ndjson_1gbs_native_capi_aggregator",
                                "charged_micros": 0,
                            },
                        )
                        return
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "outcome": "ok",
                            "run_id": "r_x402_v1_ok",
                            "card_id": "ndjson_1gbs_native_capi_aggregator",
                            "charged_micros": int(auth["value"]),
                            "output": {"verified_payer": rec, "protocol": "x402_v1"},
                            "receipt_sig": "sig_v1",
                        },
                        extra_headers={
                            "X-PAYMENT-RESPONSE": _b64json({"success": True, "network": "eip155:8453", "payer": rec})
                        },
                    )
                    return

                if state.mode == "x402_v2":
                    if not pay_sig or state.double_402_attack:
                        hdr = _b64json(
                            {
                                "x402Version": 2,
                                "resource": {"url": resource_url},
                                "accepts": [
                                    {
                                        "scheme": "exact",
                                        "network": "eip155:8453",
                                        "amount": str(state.challenge_amount),
                                        "payTo": state.spoof_pay_to or sdk.BAZAAR_BASE_USDC_PAY_TO,
                                        "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                                        "maxTimeoutSeconds": 60,
                                        "extra": {"name": "USD Coin", "version": "2"},
                                    }
                                ],
                            }
                        )
                        hdr_list = [("PAYMENT-REQUIRED", hdr)]
                        if state.duplicate_402_header:
                            hdr_list.append(("PAYMENT-REQUIRED", hdr))
                        self._send_json(
                            402,
                            {"ok": False, "error": "x402 v2 payment required"},
                            extra_headers=hdr_list,
                        )
                        return
                    env = json.loads(base64.b64decode(pay_sig).decode("utf-8"))
                    auth = env["payload"]["authorization"]
                    sig = env["payload"]["signature"]
                    rebuilt = sdk.build_usdc_transfer_authorization(
                        from_address=auth["from"],
                        to_address=auth["to"],
                        value_micros=int(auth["value"]),
                        max_price_micros=int(auth["value"]),
                        valid_after=int(auth["validAfter"]),
                        valid_before=int(auth["validBefore"]),
                        nonce=auth["nonce"],
                        now_ts=int(auth["validAfter"]) + 30,
                    )
                    rec = sdk.ecrecover_address(rebuilt.digest, sig)
                    assert rec == auth["from"]
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "outcome": "ok",
                            "run_id": "r_x402_v2_ok",
                            "card_id": "ndjson_1gbs_native_capi_aggregator",
                            "charged_micros": int(auth["value"]),
                            "output": {"verified_payer": rec, "protocol": "x402_v2"},
                            "receipt_sig": "sig_v2",
                        },
                        extra_headers={
                            "PAYMENT-RESPONSE": _b64json({"success": True, "network": "eip155:8453", "payer": rec})
                        },
                    )
                    return

                if state.mode == "unknown":
                    self._send_json(
                        200,
                        {
                            "ok": False,
                            "status": "unknown",
                            "outcome": "unknown",
                            "run_id": "r_unknown_reconcile_01",
                            "card_id": "ndjson_1gbs_native_capi_aggregator",
                            "charged_micros": state.unknown_initial_charge,
                            "output": {"error": "async_hand_timeout", "dispatched": True},
                        },
                    )
                    return

                charged_val: Any = (
                    state.corrupt_charged
                    if state.corrupt_charged is not None
                    else (state.overcharge_amount if state.overcharge_amount is not None else state.challenge_amount)
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "outcome": "ok",
                        "run_id": "r_direct_ok",
                        "card_id": "ndjson_1gbs_native_capi_aggregator",
                        "charged_micros": charged_val,
                        "idempotent_replay": state.spoof_idempotent_replay,
                        "output": {"ok": True},
                        "receipt_sig": "sig_direct",
                    },
                )

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> _MockBazaarServer:
        self.thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)


class TestX402PythonSDKAndDiscovery(unittest.TestCase):
    def test_01_stdlib_only_ast_audit(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        for rel in (
            "sdk/python/x402_bazaar_buyer.py",
            "examples/x402_quickstart.py",
        ):
            allowed = stdlib if rel.startswith("sdk/") else (stdlib | {"x402_bazaar_buyer"})
            src = (ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split(".")[0], allowed, f"Non-stdlib import in {rel}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertIn(node.module.split(".")[0], allowed, f"Non-stdlib import in {rel}")

    def test_02_keccak256_and_live_base_usdc_domain_separator(self) -> None:
        self.assertEqual(
            sdk.keccak256_hex(b""),
            "0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )
        self.assertEqual(
            sdk.keccak256_hex(b"abc"),
            "0x4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
        )
        # Boundary block lengths (rate=136)
        for n in (135, 136, 137):
            self.assertEqual(len(sdk.keccak256(b"A" * n)), 32)
        live_ds = "0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f"
        self.assertEqual("0x" + sdk.compute_eip712_domain_separator().hex(), live_ds)
        self.assertEqual(live_ds, sdk.BASE_MAINNET_USDC_DOMAIN_SEPARATOR)

    def test_03_eip55_address_and_offline_ecrecover_low_s(self) -> None:
        self.assertEqual(
            sdk.normalize_evm_address(sdk.BASE_MAINNET_USDC_CONTRACT.lower()),
            sdk.BASE_MAINNET_USDC_CONTRACT,
        )
        with self.assertRaises(sdk.X402SecurityError):
            sdk.normalize_evm_address("0x833589fcd6eDb6E08f4c7C32D4f71b54bdA02913")
        with self.assertRaises(sdk.X402SecurityError):
            sdk.normalize_evm_address("0x" + "0" * 40)
        with self.assertRaises(sdk.X402SecurityError):
            sdk.OfflineTestSecp256k1Signer(b"0123456789abcdef", acknowledge_test_only=False)

        signer = sdk.OfflineTestSecp256k1Signer(b"e20-deterministic-test-vector-v1", acknowledge_test_only=True)
        auth = sdk.build_usdc_transfer_authorization(
            from_address=signer.address,
            to_address=sdk.BAZAAR_BASE_USDC_PAY_TO,
            value_micros=3000,
            max_price_micros=5000,
            valid_after=1796580000,
            valid_before=1796580120,
            now_ts=1796580030,
            nonce="0x" + "11" * 32,
        )
        sig = signer(auth.typed_data, auth.digest)
        self.assertEqual(sdk.ecrecover_address(auth.digest, sig), signer.address)
        # High-S malleable signature must be rejected
        raw_sig = bytes.fromhex(sig[2:])
        s_int = int.from_bytes(raw_sig[32:64], "big")
        malleable = "0x" + (raw_sig[:32] + (sdk._SECP_N - s_int).to_bytes(32, "big") + bytes([28 if raw_sig[64] == 27 else 27])).hex()
        with self.assertRaises(sdk.X402SecurityError):
            sdk.ecrecover_address(auth.digest, malleable)

    def test_04_http_402_all_formats_base64_and_anti_spoofing(self) -> None:
        live_402_body = json.dumps(
            {
                "ok": False,
                "code": "exceeds_max_price_micros",
                "aborted_before_invoke": True,
                "charged_micros": 0,
                "card_id": "ndjson_1gbs_native_capi_aggregator",
                "card_price_micros": 3000,
                "max_price_micros": 0,
                "error": "Card 'ndjson_1gbs_native_capi_aggregator' price (3000 micros) exceeds max_price_micros (0 micros); aborted at $0.",
            }
        ).encode("utf-8")
        ch_native = sdk.parse_http_402_challenge({}, live_402_body)
        self.assertEqual(ch_native.protocol, "bazaar_native_402")
        self.assertEqual(ch_native.card_price_micros, 3000)

        # M-04: URL-safe unpadded base64 accepted; non-canonical padding/bits rejected
        valid_v2 = {
            "x402Version": 2,
            "resource": {"url": "https://store-v2.206.189.67.53.sslip.io/use/card_a"},
            "accepts": [
                {
                    "scheme": "exact",
                    "network": "eip155:8453",
                    "amount": "3000",
                    "payTo": sdk.BAZAAR_BASE_USDC_PAY_TO,
                    "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                    "maxTimeoutSeconds": 60,
                    "extra": {"name": "USD Coin", "version": "2"},
                }
            ],
        }
        ch_urlsafe = sdk.parse_http_402_challenge({"PAYMENT-REQUIRED": _b64json(valid_v2, urlsafe=True)}, b"")
        self.assertEqual(ch_urlsafe.protocol, "x402_v2")
        # Non-canonical trailing bits ('AB==' decodes to 0x00, canonical is 'AA==')
        with self.assertRaises(sdk.X402ValidationError):
            sdk.parse_http_402_challenge({"PAYMENT-REQUIRED": "AB=="}, b"")
        with self.assertRaises(sdk.X402ValidationError):
            sdk.parse_http_402_challenge({"PAYMENT-REQUIRED": "A"}, b"")

        # H-03: Missing or empty extra.name/version MUST fail closed (never synthesized!)
        pin = sdk.X402PinPolicy()
        for bad_extra in (None, {}, {"name": "", "version": ""}):
            entry = dict(valid_v2["accepts"][0])
            if bad_extra is None:
                entry.pop("extra", None)
            else:
                entry["extra"] = bad_extra
            ch_no_extra = sdk.parse_http_402_challenge(
                {"PAYMENT-REQUIRED": _b64json({"x402Version": 2, "accepts": [entry]})}, b""
            )
            with self.assertRaises(sdk.X402SecurityError):
                sdk.select_verified_requirement(ch_no_extra, max_price_micros=5000, pin_policy=pin)

        # H-03: Resource mismatch rejected
        ch_res = sdk.parse_http_402_challenge({"PAYMENT-REQUIRED": _b64json(valid_v2)}, b"")
        with self.assertRaises(sdk.X402SecurityError):
            sdk.select_verified_requirement(
                ch_res,
                max_price_micros=5000,
                pin_policy=pin,
                expected_resource="https://store-v2.206.189.67.53.sslip.io/use/card_b",
            )

        # H-03: Inconsistent X402PinPolicy rejected
        with self.assertRaises(sdk.X402ValidationError):
            sdk.X402PinPolicy(expected_network="eip155:84532", expected_chain_id=8453)
        with self.assertRaises(sdk.X402ValidationError):
            sdk.X402PinPolicy(max_authorization_ttl_sec=0)

    def test_05_coroner_h01_unknown_lock_spoof_replay_overcharge_concurrency(self) -> None:
        signer = sdk.OfflineTestSecp256k1Signer(b"e20-coroner-h01-seed-v1", acknowledge_test_only=True)
        with _MockBazaarServer() as srv:
            # 1) Unresolved x402 `unknown` MUST keep 3000 locked so second 3000 call CANNOT sign!
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as client:
                srv.state.reset()
                srv.state.mode = "x402_v1"
                srv.state.challenge_amount = 3000
                srv.state.x402_then_unknown = True
                srv.state.persist_unknown = True
                r1 = client.use_card(
                    "ndjson_1gbs_native_capi_aggregator",
                    {},
                    max_price_micros=4000,
                    idem_key="e20_h01_unknown_1",
                    signer=signer,
                    payer_address=signer.address,
                    reconcile_max_polls=2,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertEqual(r1.outcome, "unknown")
                self.assertEqual(client.session_reserved_micros, 3000)

                # Call #2 tries 3000 -> remaining budget is 2000 -> MUST abort BEFORE signing!
                srv.state.use_calls.clear()
                with self.assertRaises(sdk.BudgetCapExceededError):
                    client.use_card(
                        "ndjson_1gbs_native_capi_aggregator",
                        {},
                        max_price_micros=4000,
                        idem_key="e20_h01_unknown_2",
                        signer=signer,
                        payer_address=signer.address,
                    )
                self.assertEqual(len(srv.state.use_calls), 1)  # No signed retry!

            # 2) Spoofed `idempotent_replay: true` for unseen idem_key MUST still debit session budget!
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
            ) as client2:
                srv.state.reset()
                srv.state.mode = "ok"
                srv.state.challenge_amount = 3000
                srv.state.spoof_idempotent_replay = True
                client2.use_card("ndjson_1gbs_native_capi_aggregator", {}, max_price_micros=4000, idem_key="e20_spoof_rep_1")
                self.assertEqual(client2.session_spent_micros, 3000)
                # Real replay with SAME idem_key does not double-count
                client2.use_card("ndjson_1gbs_native_capi_aggregator", {}, max_price_micros=4000, idem_key="e20_spoof_rep_1")
                self.assertEqual(client2.session_spent_micros, 3000)

            # 3) Server overcharge detection (`charged_micros > effective_cap`)
            with sdk.X402BazaarClient(base_url=srv.base_url, default_max_price_micros=3000) as client3:
                srv.state.reset()
                srv.state.mode = "ok"
                srv.state.overcharge_amount = 9000
                with self.assertRaises(sdk.BudgetCapExceededError) as cm:
                    client3.use_card("ndjson_1gbs_native_capi_aggregator", {}, max_price_micros=3000)
                self.assertEqual(cm.exception.code, "server_overcharge_detected")

            # 4) Concurrency race: 2 parallel 3000-micros calls on 5000 session cap -> NEVER >5000 exposure!
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=3000,
                session_budget_micros=5000,
            ) as client4:
                srv.state.reset()
                srv.state.mode = "ok"
                srv.state.challenge_amount = 3000
                srv.state.slow_delay_sec = 0.08
                errors: list[Exception] = []
                results: list[sdk.InvokeResult] = []

                def worker(idx: int) -> None:
                    try:
                        res = client4.use_card(
                            "ndjson_1gbs_native_capi_aggregator",
                            {},
                            max_price_micros=3000,
                            known_card_price_micros=3000,
                            idem_key=f"e20_conc_race_00{idx}",
                        )
                        results.append(res)
                    except Exception as exc:
                        errors.append(exc)

                t1 = threading.Thread(target=worker, args=(1,))
                t2 = threading.Thread(target=worker, args=(2,))
                t1.start()
                t2.start()
                t1.join()
                t2.join()
                self.assertEqual(len(results), 1)
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], sdk.BudgetCapExceededError)
                self.assertLessEqual(client4.session_spent_micros + client4.session_reserved_micros, 5000)

    def test_06_coroner_h02_h03_m01_m02_m03_m05_regressions(self) -> None:
        signer = sdk.OfflineTestSecp256k1Signer(b"e20-coroner-m-reg-v1", acknowledge_test_only=True)
        with _MockBazaarServer() as srv:
            # H-02: Falsy-zero reconciliation (unknown 3000 -> reconciled fail 0 => charged=0!)
            with sdk.X402BazaarClient(base_url=srv.base_url, default_max_price_micros=5000, session_budget_micros=5000) as c:
                srv.state.reset()
                srv.state.mode = "unknown"
                srv.state.unknown_initial_charge = 3000
                srv.state.unknown_polls_until_ok = 1
                srv.state.reconcile_to_fail_zero = True
                srv.state.receipt_502_html_remaining = 1  # M-02: HTML 502 on receipt poll #1 must retry!
                res = c.use_card(
                    "ndjson_1gbs_native_capi_aggregator",
                    {},
                    max_price_micros=5000,
                    idem_key="e20_h02_zero_rec",
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertTrue(res.reconciled)
                self.assertEqual(res.outcome, "fail")
                self.assertEqual(res.charged_micros, 0)
                self.assertEqual(c.session_spent_micros, 0)
                self.assertEqual(c.session_reserved_micros, 0)

                # H-02: Corrupt server charged_micros raises X402ValidationError
                for corrupt in (-50, "bad_str", True):
                    srv.state.reset()
                    srv.state.mode = "ok"
                    srv.state.corrupt_charged = corrupt
                    with self.assertRaises(sdk.X402ValidationError):
                        c.use_card("ndjson_1gbs_native_capi_aggregator", {}, max_price_micros=5000)

                # H-03: pin_from_response rejects MITM payTo unless allow_pin_override=True, and rejects enabled=False
                srv.state.reset()
                srv.state.spoof_info_pay_to = "0x1111111111111111111111111111111111111111"
                with self.assertRaises(sdk.X402SecurityError) as cm_pin:
                    c.get_x402_info(pin_from_response=True)
                self.assertEqual(cm_pin.exception.code, "x402_pin_override_required")

                srv.state.reset()
                srv.state.info_enabled = False
                with self.assertRaises(sdk.X402SecurityError) as cm_dis:
                    c.get_x402_info(pin_from_response=True)
                self.assertEqual(cm_dis.exception.code, "x402_not_ready")

                # M-01: Per-call invalid timeout_sec / max_polls raises X402ValidationError
                for bad_t in (float("nan"), -5.0, 0.0, True, 999.0):
                    with self.assertRaises(sdk.X402ValidationError):
                        c.use_card("ndjson_1gbs_native_capi_aggregator", {}, max_price_micros=5000, timeout_sec=bad_t)

            # M-02: Separate paid retry budget survives pre-402 503s AND post-402 HTML 503
            with sdk.X402BazaarClient(base_url=srv.base_url, default_max_price_micros=5000, allow_auto_pay=True) as c2:
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.challenge_amount = 3000
                srv.state.transient_503_remaining = 2
                srv.state.post_402_503_remaining = 1
                res_paid = c2.use_card(
                    "ndjson_1gbs_native_capi_aggregator",
                    {},
                    max_price_micros=5000,
                    idem_key="e20_m02_sep_retry",
                    signer=signer,
                    payer_address=signer.address,
                    max_transport_retries=2,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertTrue(res_paid.ok)
                self.assertEqual(len({call["idem_hdr"] for call in srv.state.use_calls}), 1)

                # M-05: Duplicate PAYMENT-REQUIRED header rejected
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.duplicate_402_header = True
                with self.assertRaises(sdk.X402SecurityError) as cm_dup:
                    c2.use_card(
                        "ndjson_1gbs_native_capi_aggregator",
                        {},
                        max_price_micros=5000,
                        idem_key="e20_m05_dup_hdr",
                        signer=signer,
                        payer_address=signer.address,
                    )
                self.assertEqual(cm_dup.exception.code, "duplicate_security_header")

        # M-03 & NEW-L-01: "." path segments & query/fragment (including trailing empty ?/#) rejected
        for bad_cid in (".", "./foo", "foo/.", "foo/..", "/foo", "foo/", "a//b"):
            with self.assertRaises(sdk.X402BuyerError):
                sdk.validate_card_id(bad_cid)
        with self.assertRaises(sdk.X402ValidationError):
            sdk.validate_run_id(".")
        for bad_url in (
            "https://store-v2.206.189.67.53.sslip.io/api?x=1#frag",
            "https://store-v2.206.189.67.53.sslip.io?",
            "https://store-v2.206.189.67.53.sslip.io#",
        ):
            with self.assertRaises(sdk.X402ValidationError):
                sdk.validate_base_url(bad_url)

        # NEW-M-01: Invalid idem_key MUST NOT leak session_reserved_micros!
        with sdk.X402BazaarClient(default_max_price_micros=3000, session_budget_micros=5000) as c_leak:
            with self.assertRaises(sdk.X402ValidationError):
                c_leak.use_card("ndjson_1gbs_native_capi_aggregator", {}, idem_key="bad")
            self.assertEqual(c_leak.session_reserved_micros, 0)
            self.assertEqual(c_leak.session_spent_micros, 0)

        # NEW-L-02: Missing resource fails closed when expected_resource is specified
        ch_missing_res = sdk.parse_http_402_challenge(
            {
                "PAYMENT-REQUIRED": _b64json(
                    {
                        "x402Version": 2,
                        "accepts": [
                            {
                                "scheme": "exact",
                                "network": "eip155:8453",
                                "amount": "3000",
                                "payTo": sdk.BAZAAR_BASE_USDC_PAY_TO,
                                "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                                "maxTimeoutSeconds": 60,
                                "extra": {"name": "USD Coin", "version": "2"},
                            }
                        ],
                    }
                )
            },
            b"",
        )
        with self.assertRaises(sdk.X402SecurityError):
            sdk.select_verified_requirement(
                ch_missing_res,
                max_price_micros=5000,
                pin_policy=sdk.X402PinPolicy(),
                expected_resource="https://store-v2.206.189.67.53.sslip.io/use/card_a",
            )

        # L-01: Extended secret redaction
        red = sdk.redact_secrets("sk2_abc pk_test_123456 sk_live_abcdef fc-1234567890")
        for needle in ("sk2_abc", "pk_test_123456", "sk_live_abcdef", "fc-1234567890"):
            self.assertNotIn(needle, red)

    def test_07_quickstart_ast_and_public_repo_hygiene(self) -> None:
        quickstart_src = (ROOT / "examples" / "x402_quickstart.py").read_text(encoding="utf-8")
        ast.parse(quickstart_src, filename="examples/x402_quickstart.py")
        py_meta = (ROOT / "sdk" / "python" / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("dependencies = []", py_meta)
        ts_meta = json.loads((ROOT / "sdk" / "typescript" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(ts_meta["dependencies"], {})

        secret_re = re.compile(r"\b(sk2_[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{10,}|dtn_[A-Za-z0-9]{10,}|e2b_[A-Za-z0-9]{10,})\b")
        path_re = re.compile(r"(/" + r"Users/|/" + r"root/)")
        scan_files = (
            list((ROOT / "sdk").rglob("*"))
            + list((ROOT / "examples").rglob("*"))
            + [ROOT / "README.md", ROOT / "tests" / "test_x402_sdk_python.py", ROOT / "tests" / "test_x402_sdk_node.ts"]
        )
        for p in scan_files:
            if p.is_file() and "__pycache__" not in p.parts:
                text = p.read_text(encoding="utf-8", errors="ignore")
                self.assertIsNone(secret_re.search(text), f"Secret found in {p}")
                self.assertIsNone(path_re.search(text), f"Local path leak found in {p}")

    def test_08_cross_language_python_typescript_bit_exact_parity(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node not available in this environment")

        seed = b"e20-cross-lang-parity-seed-2026!"
        py_signer = sdk.OfflineTestSecp256k1Signer(seed, acknowledge_test_only=True)
        req = sdk.X402PaymentRequirement(
            scheme="exact",
            network=sdk.BASE_MAINNET_NETWORK,
            amount_micros=4000,
            pay_to=sdk.BAZAAR_BASE_USDC_PAY_TO,
            asset_contract=sdk.BASE_MAINNET_USDC_CONTRACT,
            resource="https://store-v2.206.189.67.53.sslip.io/use/defi_amm_slippage_and_liquidation_cliff_oracle",
            max_timeout_seconds=60,
            token_name=sdk.BASE_MAINNET_USDC_NAME,
            token_version=sdk.BASE_MAINNET_USDC_VERSION,
            raw={},
        )
        pin = sdk.X402PinPolicy()
        now_ts = 1796582000
        nonce = "0x" + "ab" * 32
        _, py_v1_hdr, py_auth = sdk.build_x402_payment_header(
            req,
            x402_version=1,
            payer_address=py_signer.address,
            max_price_micros=5000,
            signer=py_signer,
            pin_policy=pin,
            now_ts=now_ts,
            nonce=nonce,
        )
        _, py_v2_hdr, _ = sdk.build_x402_payment_header(
            req,
            x402_version=2,
            payer_address=py_signer.address,
            max_price_micros=5000,
            signer=py_signer,
            pin_policy=pin,
            now_ts=now_ts,
            nonce=nonce,
        )
        py_sig = py_signer(py_auth.typed_data, py_auth.digest)

        ts_mod = (ROOT / "sdk" / "typescript" / "x402_bazaar_buyer.ts").as_uri()
        js_code = f"""
import * as sdk from {json.dumps(ts_mod)};
const seed = Buffer.from({json.dumps(seed.decode("ascii"))}, "utf8");
const signer = new sdk.OfflineTestSecp256k1Signer(seed, {{ acknowledgeTestOnly: true }});
const pin = sdk.createPinPolicy();
const req = {{
  scheme: "exact",
  network: sdk.BASE_MAINNET_NETWORK,
  amountMicros: 4000,
  payTo: sdk.BAZAAR_BASE_USDC_PAY_TO,
  assetContract: sdk.BASE_MAINNET_USDC_CONTRACT,
  resource: "https://store-v2.206.189.67.53.sslip.io/use/defi_amm_slippage_and_liquidation_cliff_oracle",
  maxTimeoutSeconds: 60,
  tokenName: sdk.BASE_MAINNET_USDC_NAME,
  tokenVersion: sdk.BASE_MAINNET_USDC_VERSION,
  raw: {{}},
}};
const v1 = await sdk.buildX402PaymentHeader({{
  requirement: req, x402Version: 1, payerAddress: signer.address,
  maxPriceMicros: 5000, signer: signer.sign, pinPolicy: pin,
  nowTs: {now_ts}, nonce: {json.dumps(nonce)},
}});
const v2 = await sdk.buildX402PaymentHeader({{
  requirement: req, x402Version: 2, payerAddress: signer.address,
  maxPriceMicros: 5000, signer: signer.sign, pinPolicy: pin,
  nowTs: {now_ts}, nonce: {json.dumps(nonce)},
}});
const sig = signer.sign(v1.authorization.typedData, v1.authorization.digest);
console.log(JSON.stringify({{
  address: signer.address,
  domainSeparator: v1.authorization.domainSeparator,
  structHash: v1.authorization.structHash,
  digest: v1.authorization.digest,
  sig,
  v1Header: v1.headerValue,
  v2Header: v2.headerValue,
}}));
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", js_code],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        ts_out = json.loads(proc.stdout.strip())
        self.assertEqual(ts_out["address"], py_signer.address)
        self.assertEqual(ts_out["domainSeparator"], py_auth.domain_separator)
        self.assertEqual(ts_out["structHash"], py_auth.struct_hash)
        self.assertEqual(ts_out["digest"], py_auth.digest)
        self.assertEqual(ts_out["sig"], py_sig)
        self.assertEqual(ts_out["v1Header"], py_v1_hdr)
        self.assertEqual(ts_out["v2Header"], py_v2_hdr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
