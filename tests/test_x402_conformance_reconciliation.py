#!/usr/bin/env python3
"""Zero-Dependency x402 Conformance, `bazaar_receipt` Reconciliation & Idempotency Regression Suite.

Covers all four Causal Bazaar surfaces using Python 3.12+ standard library only:
  1. Live read-only x402 conformance & SHA-256 receipt verification against
     `https://store-v2.206.189.67.53.sslip.io/x402/info` (Python + Node parity).
  2. Python/TS x402 Buyer SDK (`sdk/python/x402_bazaar_buyer.py`):
     - Stale price negative tests (pre-flight, Bazaar native 402, x402 v1/v2 quote jump,
       concurrent stale `known_card_price_micros` top-up guard, expired authorization window).
     - Multi-entry `accepts[]` pinned selection & anti-spoofing rejections.
     - `outcome=unknown` negative & reconciliation tests (never re-invokes `/use`, reconciles
       to `ok`/`fail` across transient 502/404, persistent `unknown` budget lock, spoofed
       receipt `run_id` / `idem_key` rejection, idempotency across retries).
  3. Standalone CLI (`cli/bazaar.py`):
     - `bazaar use` negative `--max-price-micros`, stale-price abort, `outcome=unknown`
       non-retry/non-zero guard, REST fallback dual `max_price_micros`/`max_cost_micros`
       & immutable `Idempotency-Key`.
     - `bazaar receipt` MCP reconciliation + 401 keyring fallback, REST `GET /receipt/<run_id>`
       fallback (never fabricating `POST /receipt`), persistent `unknown`, memo annotation,
       and `bazaar mark` MCP `bazaar_receipt` fallback with `mark_evidence`.
  4. MCP Stdio Bridge (`integrations/mcp/mcp_stdio_bridge.py`):
     - Byte-exact payload & `idem_key` preservation on pre-execution 401 failover.
     - Strict no-retry on `outcome=unknown` (top-level, nested `receipt`, empty `structuredContent`)
       and stale-price / HTTP 402 errors; buyer vs seller key routing; URL & redaction guards.
  5. Southbound Edge Bridge (`bridge/bazaar_edge_hand.py`):
     - `outcome=unknown` preservation with `paid_micros=0` across all 4 adapters
       (`PythonTargetAdapter`, `HttpUpstreamAdapter`, `CommandAdapter`, `McpStdioAdapter`).
     - Stale cached card price clamped by event `max_cost_micros` ceiling.
     - Idempotent `handle_event` replay cache + transient `/hand/fulfill` retry + secret redaction.

Run strictly with:
    python3 -W error::ResourceWarning -m unittest discover -s tests -p "test_x402_conformance_reconciliation.py" -v
"""
from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from typing import Any
from unittest import mock
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sdk" / "python"))
sys.path.insert(0, str(ROOT / "cli"))
sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "integrations" / "mcp"))

import bazaar as cli  # noqa: E402
import bazaar_edge_hand as edge_bridge  # noqa: E402
import mcp_stdio_bridge as mcp_bridge  # noqa: E402
import x402_bazaar_buyer as sdk  # noqa: E402

LIVE_STORE_URL = "https://store-v2.206.189.67.53.sslip.io"
LIVE_X402_INFO_URL = f"{LIVE_STORE_URL}/x402/info"

_SYNTH_PREFIX = "sk2" + "_"


def _tok(suffix: str) -> str:
    return _SYNTH_PREFIX + suffix


def _b64json(obj: dict[str, Any]) -> str:
    return base64.b64encode(json.dumps(obj, separators=(",", ":")).encode("utf-8")).decode("ascii")


def _clean_bazaar_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("BAZAAR_") and k not in ("CAUSAL_STORE_API_KEY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
    }
    if overrides:
        env.update(overrides)
    return env


def verify_live_x402_info(base_url: str = LIVE_STORE_URL) -> dict[str, Any]:
    """Perform read-only GET /x402/info conformance check and return SHA-256 receipt."""
    url = f"{base_url.rstrip('/')}/x402/info"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "causal-bazaar-x402-conformance/1.0",
            "Connection": "close",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        raw_bytes = resp.read()
        http_status = int(resp.status)
    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_obj = json.loads(raw_bytes.decode("utf-8"))

    with sdk.X402BazaarClient(base_url=base_url, timeout_sec=20.0) as client:
        desc = client.get_x402_info(pin_from_response=True)

    return {
        "url": url,
        "http_status": http_status,
        "raw_http_sha256": raw_sha256,
        "sdk_raw_http_sha256": desc.raw_http_sha256,
        "raw_payload": raw_obj,
        "descriptor": desc,
    }


class _ConformanceMockState:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.use_calls: list[dict[str, Any]] = []
        self.receipt_calls: list[dict[str, Any]] = []
        self.post_receipt_calls: list[dict[str, Any]] = []
        self.mcp_calls: list[dict[str, Any]] = []
        self.mark_calls: list[dict[str, Any]] = []
        self.fulfill_calls: list[dict[str, Any]] = []
        self.hand_calls: list[dict[str, Any]] = []
        self.card_calls: list[dict[str, Any]] = []
        self.presence_calls: list[dict[str, Any]] = []

        # SDK x402 / receipt controls
        self.mode: str = "ok"
        self.challenge_amount: int = 3000
        self.live_card_price: int = 5000
        self.multi_accepts_first_spoof: bool = False
        self.double_402: bool = False
        self.duplicate_header_name: str = ""
        self.transient_503_before_402: int = 0
        self.transient_503_after_402: int = 0
        self.use_delay_sec: float = 0.0
        self.unknown_initial_charge: int = 0
        self.unknown_polls_before_terminal: int = 2
        self.receipt_transient_statuses: list[int] = []
        self.receipt_terminal_outcome: str = "ok"  # "ok" | "fail" | "unknown"
        self.receipt_terminal_charge: int = 3000
        self.receipt_override_run_id: str | None = None
        self.receipt_override_idem_key: str | None = None
        self.spoof_idempotent_replay: bool = False
        self.x402_then_unknown: bool = False

        # CLI / MCP controls
        self.mcp_status_code: int = 200
        self.mark_status_code: int = 200
        self.valid_buyer_token: str = _tok("valid_buyer_token_0001")
        self.valid_seller_token: str = _tok("valid_seller_token_0002")
        self.mcp_use_mode: str = "ok"
        self.mcp_receipt_mode: str = "ok"
        self.rest_use_require_auth: bool = False
        self.rest_receipt_require_auth: bool = False
        self.fulfill_503_remaining: int = 0
        self.card_price_for_get: int = 5000


class _ConformanceMockServer:
    def __init__(self) -> None:
        self.state = _ConformanceMockState()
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

            def _send_html(self, code: int, body: str) -> None:
                raw = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def _bearer(self) -> str:
                auth = self.headers.get("Authorization", "")
                if auth.lower().startswith("bearer "):
                    return auth[7:].strip()
                return ""

            def _read_json_body(self) -> tuple[bytes, dict[str, Any]]:
                n_len = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n_len) if n_len > 0 else b"{}"
                return raw, json.loads(raw.decode("utf-8"))

            def do_GET(self) -> None:
                if self.path == "/whoami":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "owner_id": "own_conformance_test",
                            "key_id": "k_conformance",
                            "kind": "founder",
                            "allow_ops": ["use", "card", "hand", "receipt"],
                            "per_call_limit_micros": 1000000,
                            "daily_limit_micros": 10000000,
                        },
                    )
                    return

                if self.path.startswith("/card/"):
                    cid = self.path[len("/card/") :]
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "card": {
                                "card_id": cid,
                                "owner_id": "own_conformance_test",
                                "price_micros": state.card_price_for_get,
                            },
                        },
                    )
                    return

                if self.path.startswith("/receipt/"):
                    rid = self.path[len("/receipt/") :]
                    tok = self._bearer()
                    state.receipt_calls.append({"run_id": rid, "token": tok})
                    if state.rest_receipt_require_auth and tok != state.valid_buyer_token:
                        self._send_json(401, {"ok": False, "code": "unauthorized", "error": "invalid token"})
                        return
                    if state.receipt_transient_statuses:
                        st_code = state.receipt_transient_statuses.pop(0)
                        if st_code == 502:
                            self._send_html(502, "<html>502 Bad Gateway</html>")
                        else:
                            self._send_json(st_code, {"ok": False, "code": "not_ready"})
                        return

                    poll_idx = len(state.receipt_calls)
                    ret_rid = state.receipt_override_run_id if state.receipt_override_run_id is not None else rid
                    if state.receipt_terminal_outcome == "unknown" or poll_idx <= state.unknown_polls_before_terminal:
                        rec: dict[str, Any] = {
                            "run_id": ret_rid,
                            "outcome": "unknown",
                            "charged_micros": 0,
                        }
                        if state.receipt_override_idem_key is not None:
                            rec["idem_key"] = state.receipt_override_idem_key
                        self._send_json(200, {"ok": True, "receipt": rec})
                        return

                    rec = {
                        "run_id": ret_rid,
                        "outcome": state.receipt_terminal_outcome,
                        "charged_micros": state.receipt_terminal_charge,
                        "output": {"reconciled": True, "outcome": state.receipt_terminal_outcome},
                        "receipt_sig": f"sig_{state.receipt_terminal_outcome}_{rid}",
                    }
                    if state.receipt_override_idem_key is not None:
                        rec["idem_key"] = state.receipt_override_idem_key
                    self._send_json(200, {"ok": True, "receipt": rec})
                    return

                self._send_json(404, {"ok": False, "code": "not_found"})

            def _handle_mcp(self, raw_bytes: bytes, rpc: dict[str, Any], tok: str) -> None:
                method = rpc.get("method")
                params = rpc.get("params") if isinstance(rpc.get("params"), dict) else {}
                tool_name = params.get("name")
                arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                state.mcp_calls.append(
                    {
                        "token": tok,
                        "raw_bytes": raw_bytes,
                        "method": method,
                        "tool": tool_name,
                        "arguments": arguments,
                    }
                )
                if state.mcp_status_code != 200:
                    self._send_json(state.mcp_status_code, {"ok": False, "code": "not_found"})
                    return

                def _rpc_tool(sc: dict[str, Any], *, is_err: bool = False, empty_sc_text: bool = False) -> None:
                    res_obj: dict[str, Any] = {
                        "isError": is_err,
                        "content": [{"type": "text", "text": json.dumps(sc, separators=(",", ":"))}],
                    }
                    res_obj["structuredContent"] = {} if empty_sc_text else sc
                    self._send_json(200, {"jsonrpc": "2.0", "id": rpc.get("id", 1), "result": res_obj})

                if tool_name == "bazaar_publish_card":
                    if tok != state.valid_seller_token:
                        _rpc_tool({"ok": False, "code": "forbidden", "http_status": 403, "error": "seller seat required"}, is_err=True)
                        return
                    _rpc_tool({"ok": True, "card_id": arguments.get("card_id", "c_pub"), "used_token_kind": "seller"})
                    return

                if tool_name == "bazaar_use":
                    mode = state.mcp_use_mode
                    if mode == "auth_then_ok":
                        if tok != state.valid_buyer_token:
                            _rpc_tool({"ok": False, "code": "unauthorized", "http_status": 401, "error": "stale env key"}, is_err=True)
                            return
                        _rpc_tool({"ok": True, "outcome": "ok", "run_id": "r_mcp_ok", "idem_key": arguments.get("idem_key"), "charged_micros": 1000})
                        return
                    if mode == "stale_price":
                        _rpc_tool(
                            {
                                "ok": False,
                                "code": "exceeds_max_price_micros",
                                "http_status": 402,
                                "aborted_before_invoke": True,
                                "charged_micros": 0,
                                "card_price_micros": 5000,
                                "max_price_micros": arguments.get("max_price_micros", 0),
                                "error": "Card price 5000 exceeds max_price_micros",
                            },
                            is_err=True,
                        )
                        return
                    if mode == "stale_price_404_wrapped":
                        _rpc_tool(
                            {
                                "ok": False,
                                "code": "stale_price",
                                "http_status": 404,
                                "error": "Quote expired / stale price",
                            },
                            is_err=True,
                        )
                        return
                    if mode == "unknown_top_level":
                        _rpc_tool(
                            {
                                "ok": False,
                                "code": "unauthorized",
                                "http_status": 401,
                                "outcome": "unknown",
                                "run_id": "r_mcp_unk_top",
                                "error": "upstream timeout after dispatch",
                            },
                            is_err=True,
                        )
                        return
                    if mode == "unknown_ok_true_buggy_gw":
                        _rpc_tool(
                            {
                                "ok": True,
                                "outcome": "unknown",
                                "run_id": "r_mcp_unk_oktrue",
                                "idem_key": arguments.get("idem_key"),
                            },
                            is_err=False,
                        )
                        return
                    if mode == "unknown_nested_receipt":
                        _rpc_tool(
                            {
                                "ok": False,
                                "code": "not_found",
                                "http_status": 404,
                                "receipt": {"run_id": "r_nested_unk", "outcome": "unknown", "charged_micros": 0},
                                "error": "pending reconciliation",
                            },
                            is_err=True,
                        )
                        return
                    if mode == "unknown_empty_sc_text":
                        _rpc_tool(
                            {
                                "ok": False,
                                "code": "unauthorized",
                                "http_status": 401,
                                "outcome": "unknown",
                                "run_id": "r_empty_sc_unk",
                            },
                            is_err=True,
                            empty_sc_text=True,
                        )
                        return
                    _rpc_tool({"ok": True, "outcome": "ok", "run_id": "r_mcp_default", "idem_key": arguments.get("idem_key")})
                    return

                if tool_name == "bazaar_receipt":
                    if tok != state.valid_buyer_token:
                        _rpc_tool({"ok": False, "code": "unauthorized", "http_status": 401, "error": "invalid token"}, is_err=True)
                        return
                    if state.mcp_receipt_mode == "still_unknown":
                        _rpc_tool(
                            {
                                "ok": True,
                                "run_id": arguments.get("run_id"),
                                "receipt": {"run_id": arguments.get("run_id"), "outcome": "unknown", "charged_micros": 0},
                            }
                        )
                        return
                    _rpc_tool(
                        {
                            "ok": True,
                            "run_id": arguments.get("run_id"),
                            "echo_args": arguments,
                            "receipt": {
                                "run_id": arguments.get("run_id"),
                                "outcome": arguments.get("outcome", "ok"),
                                "charged_micros": 3000,
                                "memo": arguments.get("memo", ""),
                            },
                        }
                    )
                    return

                _rpc_tool({"ok": False, "code": "unknown_tool"}, is_err=True)

            def do_POST(self) -> None:
                raw_bytes, body = self._read_json_body()
                tok = self._bearer()

                if self.path == "/mcp":
                    self._handle_mcp(raw_bytes, body, tok)
                    return

                if self.path == "/receipt":
                    state.post_receipt_calls.append({"token": tok, "body": body})
                    self._send_json(200, {"ok": True, "written_receipt": body})
                    return

                if self.path == "/mark":
                    state.mark_calls.append({"token": tok, "body": body})
                    if state.mark_status_code != 200:
                        self._send_json(state.mark_status_code, {"ok": False, "code": "not_found"})
                        return
                    self._send_json(200, {"ok": True, "marked": body})
                    return

                if self.path == "/hand":
                    state.hand_calls.append(body)
                    self._send_json(200, {"ok": True, "hand": body})
                    return

                if self.path == "/card":
                    state.card_calls.append(body)
                    self._send_json(200, {"ok": True, "card": body})
                    return

                if self.path == "/presence":
                    state.presence_calls.append(body)
                    self._send_json(200, {"ok": True, "presence": body})
                    return

                if self.path == "/hand/fulfill":
                    state.fulfill_calls.append(body)
                    if state.fulfill_503_remaining > 0:
                        state.fulfill_503_remaining -= 1
                        self._send_json(503, {"ok": False, "error": "transient fulfill 503"})
                        return
                    self._send_json(200, {"ok": True, "fulfilled_run_id": body.get("run_id")})
                    return

                if self.path.startswith("/use/"):
                    idem_hdr = self.headers.get("Idempotency-Key", "")
                    x_pay = self.headers.get("X-PAYMENT", "")
                    pay_sig = self.headers.get("PAYMENT-SIGNATURE", "")
                    state.use_calls.append(
                        {
                            "path": self.path,
                            "token": tok,
                            "idem_hdr": idem_hdr,
                            "idem_body": body.get("idem_key"),
                            "max_price_micros": body.get("max_price_micros"),
                            "max_cost_micros": body.get("max_cost_micros"),
                            "x_payment": x_pay,
                            "payment_signature": pay_sig,
                        }
                    )
                    if state.use_delay_sec > 0:
                        time.sleep(state.use_delay_sec)

                    if state.rest_use_require_auth and tok != state.valid_buyer_token:
                        self._send_json(401, {"ok": False, "code": "unauthorized", "error": "stale token"})
                        return

                    if not x_pay and not pay_sig and state.transient_503_before_402 > 0:
                        state.transient_503_before_402 -= 1
                        self._send_html(503, "<html>503 pre-402</html>")
                        return

                    if (x_pay or pay_sig) and state.transient_503_after_402 > 0:
                        state.transient_503_after_402 -= 1
                        self._send_html(503, "<html>503 post-402</html>")
                        return

                    if state.mode == "native_402_stale_price":
                        self._send_json(
                            402,
                            {
                                "ok": False,
                                "code": "exceeds_max_price_micros",
                                "aborted_before_invoke": True,
                                "charged_micros": 0,
                                "card_id": self.path[len("/use/") :],
                                "card_price_micros": state.live_card_price,
                                "max_price_micros": body.get("max_price_micros", 0),
                                "error": f"Card price ({state.live_card_price} micros) exceeds max_price_micros; aborted at $0.",
                            },
                        )
                        return

                    resource_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"

                    if state.mode in ("x402_v1", "x402_v2"):
                        is_v2 = state.mode == "x402_v2"
                        paid_hdr = pay_sig if is_v2 else x_pay
                        if not paid_hdr or state.double_402:
                            accepts: list[dict[str, Any]] = []
                            if state.multi_accepts_first_spoof:
                                accepts.append(
                                    {
                                        "scheme": "exact",
                                        "network": "eip155:1",
                                        "amount": "1",
                                        "maxAmountRequired": "1",
                                        "resource": resource_url,
                                        "payTo": "0x1111111111111111111111111111111111111111",
                                        "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                                        "maxTimeoutSeconds": 60,
                                        "extra": {"name": "USD Coin", "version": "2"},
                                    }
                                )
                            valid_entry: dict[str, Any] = {
                                "scheme": "exact",
                                "network": "eip155:8453" if is_v2 else "base",
                                "payTo": sdk.BAZAAR_BASE_USDC_PAY_TO,
                                "asset": sdk.BASE_MAINNET_USDC_CONTRACT,
                                "maxTimeoutSeconds": 60,
                                "extra": {"name": "USD Coin", "version": "2"},
                            }
                            if is_v2:
                                valid_entry["amount"] = str(state.challenge_amount)
                            else:
                                valid_entry["maxAmountRequired"] = str(state.challenge_amount)
                                valid_entry["resource"] = resource_url
                            accepts.append(valid_entry)

                            if is_v2:
                                hdr_val = _b64json(
                                    {
                                        "x402Version": 2,
                                        "resource": {"url": resource_url},
                                        "accepts": accepts,
                                    }
                                )
                                hdr_list = [("PAYMENT-REQUIRED", hdr_val)]
                                if state.duplicate_header_name == "PAYMENT-REQUIRED":
                                    hdr_list.append(("PAYMENT-REQUIRED", hdr_val))
                                self._send_json(402, {"ok": False, "error": "x402 v2 payment required"}, extra_headers=hdr_list)
                            else:
                                hdr_list_v1: list[tuple[str, str]] = []
                                if state.duplicate_header_name == "X-PAYMENT-REQUIRED":
                                    hv1 = _b64json({"x402Version": 1, "accepts": accepts})
                                    hdr_list_v1 = [("X-PAYMENT-REQUIRED", hv1), ("X-PAYMENT-REQUIRED", hv1)]
                                self._send_json(
                                    402,
                                    {"x402Version": 1, "error": "Payment Required", "accepts": accepts},
                                    extra_headers=hdr_list_v1,
                                )
                            return

                        env = json.loads(base64.b64decode(paid_hdr).decode("utf-8"))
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
                        rec_addr = sdk.ecrecover_address(rebuilt.digest, sig)
                        assert rec_addr == auth["from"]

                        if state.x402_then_unknown:
                            self._send_json(
                                200,
                                {
                                    "ok": False,
                                    "status": "unknown",
                                    "outcome": "unknown",
                                    "run_id": "r_x402_paid_unk",
                                    "card_id": self.path[len("/use/") :],
                                    "charged_micros": 0,
                                },
                            )
                            return

                        resp_hdr_name = "PAYMENT-RESPONSE" if is_v2 else "X-PAYMENT-RESPONSE"
                        resp_hdr_val = _b64json({"success": True, "network": "eip155:8453", "payer": rec_addr})
                        resp_hdrs = [(resp_hdr_name, resp_hdr_val)]
                        if state.duplicate_header_name == resp_hdr_name:
                            resp_hdrs.append((resp_hdr_name, resp_hdr_val))
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "outcome": "ok",
                                "run_id": f"r_{state.mode}_ok",
                                "card_id": self.path[len("/use/") :],
                                "charged_micros": int(auth["value"]),
                                "output": {"payer": rec_addr, "protocol": state.mode},
                                "receipt_sig": f"sig_{state.mode}",
                            },
                            extra_headers=resp_hdrs,
                        )
                        return

                    if state.mode == "unknown":
                        self._send_json(
                            200,
                            {
                                "ok": False,
                                "status": "unknown",
                                "outcome": "unknown",
                                "run_id": "r_unknown_001",
                                "card_id": self.path[len("/use/") :],
                                "charged_micros": state.unknown_initial_charge,
                                "output": {"error": "edge_hand_timeout", "dispatched": True},
                            },
                        )
                        return

                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "outcome": "ok",
                            "run_id": "r_ok_direct",
                            "card_id": self.path[len("/use/") :],
                            "charged_micros": state.challenge_amount,
                            "idempotent_replay": state.spoof_idempotent_replay,
                            "output": {"ok": True},
                            "receipt_sig": "sig_direct_ok",
                        },
                    )
                    return

                self._send_json(404, {"ok": False, "code": "not_found"})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> _ConformanceMockServer:
        self.thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)


class TestX402ConformanceAndReconciliation(unittest.TestCase):
    def test_01_zero_dependency_stdlib_audit_all_python_surfaces(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        local_test_mods = {"x402_bazaar_buyer", "bazaar", "bazaar_edge_hand", "mcp_stdio_bridge"}
        targets = (
            ("cli/bazaar.py", stdlib),
            ("bridge/bazaar_edge_hand.py", stdlib),
            ("integrations/mcp/mcp_stdio_bridge.py", stdlib),
            ("integrations/a2a/example_client.py", stdlib),
            ("sdk/python/x402_bazaar_buyer.py", stdlib),
            ("tests/test_x402_conformance_reconciliation.py", stdlib | local_test_mods),
        )
        for rel, allowed in targets:
            src = (ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split(".")[0], allowed, f"Non-stdlib import {alias.name!r} in {rel}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertIn(node.module.split(".")[0], allowed, f"Non-stdlib import {node.module!r} in {rel}")

        secret_re = re.compile(r"\b(sk2_[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{10,}|dtn_[A-Za-z0-9]{10,}|e2b_[A-Za-z0-9]{10,})\b")
        path_re = re.compile(r"(/" + r"Users/|/" + r"root/)")
        for rel, _ in targets:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(secret_re.search(text), f"Hardcoded secret pattern in {rel}")
            self.assertIsNone(path_re.search(text), f"Local path leak in {rel}")

    def test_02_live_readonly_x402_info_conformance_and_sha256_receipt(self) -> None:
        receipt = verify_live_x402_info(LIVE_STORE_URL)
        self.assertEqual(receipt["http_status"], 200)
        sha = receipt["raw_http_sha256"]
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertEqual(sha, receipt["sdk_raw_http_sha256"])

        raw = receipt["raw_payload"]
        desc: sdk.X402Descriptor = receipt["descriptor"]
        self.assertIs(raw.get("ok"), True)
        self.assertIs(desc.enabled, True)
        self.assertEqual(desc.readiness, "ready")
        self.assertIn(desc.x402_version, (1, 2))
        self.assertEqual(desc.scheme, "exact")
        self.assertEqual(desc.network, sdk.BASE_MAINNET_NETWORK)
        self.assertEqual(desc.chain_id, sdk.BASE_MAINNET_CHAIN_ID)
        self.assertEqual(desc.asset_symbol, "USDC")
        self.assertEqual(desc.asset_decimals, sdk.BASE_MAINNET_USDC_DECIMALS)
        self.assertEqual(desc.asset_contract, sdk.BASE_MAINNET_USDC_CONTRACT)
        self.assertEqual(desc.pay_to, sdk.BAZAAR_BASE_USDC_PAY_TO)
        self.assertEqual(raw.get("deposit_address"), sdk.BAZAAR_BASE_USDC_PAY_TO)
        self.assertGreaterEqual(desc.min_amount_micros, 1)
        self.assertTrue(desc.verify_endpoint.startswith(LIVE_STORE_URL))
        self.assertIs(desc.trust_policy.get("zero_trace_resale"), True)
        self.assertEqual(
            "0x" + sdk.compute_eip712_domain_separator().hex(),
            sdk.BASE_MAINNET_USDC_DOMAIN_SEPARATOR,
        )

        # Cross-verify Node/TS SDK live read-only GET /x402/info SHA-256 & pin parity
        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "node binary required for cross-language live conformance check")
        ts_mod = (ROOT / "sdk" / "typescript" / "x402_bazaar_buyer.ts").as_uri()
        js_code = f"""
import * as sdk from {json.dumps(ts_mod)};
const client = new sdk.X402BazaarClient({{ baseUrl: {json.dumps(LIVE_STORE_URL)}, timeoutMs: 20000 }});
const info = await client.getX402Info(true);
console.log(JSON.stringify({{
  enabled: info.enabled,
  readiness: info.readiness,
  network: info.network,
  chainId: info.chainId,
  assetContract: info.assetContract,
  payTo: info.payTo,
  rawHttpSha256: info.rawHttpSha256,
}}));
"""
        proc = subprocess.run(
            [str(node_bin), "--input-type=module", "-e", js_code],
            capture_output=True,
            text=True,
            check=True,
            timeout=25,
        )
        ts_info = json.loads(proc.stdout.strip())
        self.assertEqual(ts_info["enabled"], True)
        self.assertEqual(ts_info["readiness"], "ready")
        self.assertEqual(ts_info["network"], sdk.BASE_MAINNET_NETWORK)
        self.assertEqual(ts_info["chainId"], sdk.BASE_MAINNET_CHAIN_ID)
        self.assertEqual(ts_info["assetContract"], sdk.BASE_MAINNET_USDC_CONTRACT)
        self.assertEqual(ts_info["payTo"], sdk.BAZAAR_BASE_USDC_PAY_TO)
        self.assertEqual(ts_info["rawHttpSha256"], sha)

    def test_03_stale_price_negative_native_402_x402_v1_v2_and_concurrent_topup(self) -> None:
        base_signer = sdk.OfflineTestSecp256k1Signer(b"x402-conformance-stale-price-seed", acknowledge_test_only=True)
        signer_calls = 0

        def counting_signer(typed_data: dict[str, Any], digest: str) -> str:
            nonlocal signer_calls
            signer_calls += 1
            return base_signer(typed_data, digest)

        with _ConformanceMockServer() as srv:
            # A) Pre-flight stale price check: known price > max_price_micros aborts with 0 HTTP calls
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=3000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as client:
                with self.assertRaises(sdk.BudgetCapExceededError) as cm_pre:
                    client.use_card(
                        "sovereign_eu_ai_act_annex4_sealer",
                        {},
                        max_price_micros=3000,
                        known_card_price_micros=5000,
                        idem_key="stale_preflight_001",
                        signer=counting_signer,
                        payer_address=base_signer.address,
                    )
                self.assertEqual(cm_pre.exception.required_micros, 5000)
                self.assertEqual(len(srv.state.use_calls), 0)
                self.assertEqual(signer_calls, 0)
                self.assertEqual(client.session_reserved_micros, 0)

                # B) Stale cached price (3000) vs live Bazaar native 402 (5000)
                srv.state.reset()
                srv.state.mode = "native_402_stale_price"
                srv.state.live_card_price = 5000
                with self.assertRaises(sdk.BudgetCapExceededError) as cm_nat:
                    client.use_card(
                        "sovereign_eu_ai_act_annex4_sealer",
                        {},
                        max_price_micros=3000,
                        known_card_price_micros=3000,
                        idem_key="stale_native402_001",
                        signer=counting_signer,
                        payer_address=base_signer.address,
                    )
                self.assertEqual(cm_nat.exception.required_micros, 5000)
                self.assertEqual(cm_nat.exception.max_price_micros, 3000)
                self.assertEqual(signer_calls, 0)
                self.assertEqual(len(srv.state.use_calls), 1)
                self.assertEqual(client.session_reserved_micros, 0)

                # C) Stale cached price (3000) vs live x402 v1 & v2 402 quote jump (5000 > max 3500)
                for proto in ("x402_v1", "x402_v2"):
                    srv.state.reset()
                    srv.state.mode = proto
                    srv.state.challenge_amount = 5000
                    with self.assertRaises(sdk.BudgetCapExceededError) as cm_x:
                        client.use_card(
                            "sovereign_eu_ai_act_annex4_sealer",
                            {},
                            max_price_micros=3500,
                            known_card_price_micros=3000,
                            idem_key=f"stale_{proto}_001",
                            signer=counting_signer,
                            payer_address=base_signer.address,
                        )
                    self.assertEqual(cm_x.exception.required_micros, 5000)
                    self.assertEqual(signer_calls, 0)
                    self.assertEqual(len(srv.state.use_calls), 1)
                    self.assertEqual(client.session_reserved_micros, 0)

            # D) Concurrent stale price underestimation: 2 calls think price=2000 on 5000 session cap,
            #    live x402 v2 price jumped to 3000 -> ONLY ONE signs, second aborts BEFORE signing!
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as conc_client:
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.challenge_amount = 3000
                srv.state.use_delay_sec = 0.06
                signer_calls = 0
                ok_results: list[sdk.InvokeResult] = []
                errs: list[Exception] = []

                def worker(idx: int) -> None:
                    try:
                        res = conc_client.use_card(
                            "sovereign_eu_ai_act_annex4_sealer",
                            {},
                            max_price_micros=5000,
                            known_card_price_micros=2000,
                            idem_key=f"stale_conc_race_{idx}",
                            signer=counting_signer,
                            payer_address=base_signer.address,
                        )
                        ok_results.append(res)
                    except Exception as exc:
                        errs.append(exc)

                t1 = threading.Thread(target=worker, args=(1,))
                t2 = threading.Thread(target=worker, args=(2,))
                t1.start()
                t2.start()
                t1.join()
                t2.join()

                self.assertEqual(len(ok_results), 1)
                self.assertEqual(len(errs), 1)
                self.assertIsInstance(errs[0], sdk.BudgetCapExceededError)
                self.assertEqual(errs[0].code, "exceeds_session_budget_stale_price")
                self.assertEqual(signer_calls, 1)
                self.assertLessEqual(conc_client.session_spent_micros + conc_client.session_reserved_micros, 5000)
                self.assertEqual(conc_client.session_spent_micros, 3000)
                self.assertEqual(conc_client.session_reserved_micros, 0)

        # E) Stale / expired authorization window fails closed
        with self.assertRaises(sdk.X402SecurityError) as cm_exp:
            sdk.build_usdc_transfer_authorization(
                from_address=base_signer.address,
                to_address=sdk.BAZAAR_BASE_USDC_PAY_TO,
                value_micros=3000,
                max_price_micros=5000,
                valid_after=1796580000,
                valid_before=1796580050,
                now_ts=1796580050,
                nonce="0x" + "aa" * 32,
            )
        self.assertEqual(cm_exp.exception.code, "expired_authorization")

        with self.assertRaises(sdk.X402SecurityError) as cm_ttl:
            sdk.build_usdc_transfer_authorization(
                from_address=base_signer.address,
                to_address=sdk.BAZAAR_BASE_USDC_PAY_TO,
                value_micros=3000,
                max_price_micros=5000,
                valid_after=1796580000,
                valid_before=1796581000,
                now_ts=1796580030,
                max_ttl_seconds=300,
                nonce="0x" + "bb" * 32,
            )
        self.assertEqual(cm_ttl.exception.code, "excessive_authorization_ttl")

    def test_04_x402_conformance_multi_accepts_selection_and_spoof_rejection(self) -> None:
        signer = sdk.OfflineTestSecp256k1Signer(b"x402-conformance-multi-accepts-v1", acknowledge_test_only=True)
        with _ConformanceMockServer() as srv:
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                allow_auto_pay=True,
            ) as client:
                # 1) First accepts[] entry is spoofed/wrong-chain; second is pinned Base Mainnet USDC -> selects #2
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.challenge_amount = 3000
                srv.state.multi_accepts_first_spoof = True
                res = client.use_card(
                    "evm_patch_drift_oracle_live",
                    {"action": "list_presets"},
                    max_price_micros=5000,
                    idem_key="multi_accepts_ok_01",
                    signer=signer,
                    payer_address=signer.address,
                )
                self.assertTrue(res.ok)
                self.assertEqual(res.charged_micros, 3000)
                self.assertIsNotNone(res.payment_response)
                assert res.payment_response is not None
                self.assertEqual(res.payment_response.get("payer"), signer.address)

                # 2) Double-402 attack on same idem_key blocked after single signature
                srv.state.reset()
                srv.state.mode = "x402_v1"
                srv.state.double_402 = True
                with self.assertRaises(sdk.PaymentRequiredError) as cm_dbl:
                    client.use_card(
                        "evm_patch_drift_oracle_live",
                        {},
                        max_price_micros=5000,
                        idem_key="double_402_block_01",
                        signer=signer,
                        payer_address=signer.address,
                    )
                self.assertEqual(cm_dbl.exception.code, "duplicate_payment_blocked")
                self.assertEqual(len(srv.state.use_calls), 2)

                # 3) Duplicate security headers (X-PAYMENT-REQUIRED / PAYMENT-RESPONSE) rejected
                for dup_hdr, proto in (("X-PAYMENT-REQUIRED", "x402_v1"), ("PAYMENT-RESPONSE", "x402_v2")):
                    srv.state.reset()
                    srv.state.mode = proto
                    srv.state.duplicate_header_name = dup_hdr
                    with self.assertRaises(sdk.X402SecurityError) as cm_dup:
                        client.use_card(
                            "evm_patch_drift_oracle_live",
                            {},
                            max_price_micros=5000,
                            idem_key=f"dup_hdr_{proto}_01",
                            signer=signer,
                            payer_address=signer.address,
                        )
                    self.assertEqual(cm_dup.exception.code, "duplicate_security_header")

    def test_05_outcome_unknown_reconciliation_idempotency_and_spoofed_receipt_negative(self) -> None:
        signer = sdk.OfflineTestSecp256k1Signer(b"x402-conformance-unknown-reconcile", acknowledge_test_only=True)
        with _ConformanceMockServer() as srv:
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as client:
                # A) unknown -> transient 502 + 404 + unknown -> ok (POST /use sent ONCE only!)
                srv.state.reset()
                srv.state.mode = "unknown"
                srv.state.receipt_transient_statuses = [502, 404]
                srv.state.unknown_polls_before_terminal = 3
                srv.state.receipt_terminal_outcome = "ok"
                srv.state.receipt_terminal_charge = 3000
                res_ok = client.use_card(
                    "smeltgate_232_usitc_oracle_live",
                    {"hts": "7208.10"},
                    max_price_micros=5000,
                    idem_key="unk_reconcile_ok_01",
                    reconcile_max_polls=6,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertTrue(res_ok.ok)
                self.assertTrue(res_ok.reconciled)
                self.assertEqual(res_ok.outcome, "ok")
                self.assertEqual(res_ok.charged_micros, 3000)
                self.assertEqual(len(srv.state.use_calls), 1, "NEVER re-invoke POST /use on outcome=unknown")
                self.assertEqual(len(srv.state.receipt_calls), 4)
                self.assertEqual(client.session_spent_micros, 3000)
                self.assertEqual(client.session_reserved_micros, 0)

            # B) unknown(3000) -> fail(0) frees budget completely
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
            ) as client_fail:
                srv.state.reset()
                srv.state.mode = "unknown"
                srv.state.unknown_initial_charge = 3000
                srv.state.unknown_polls_before_terminal = 1
                srv.state.receipt_terminal_outcome = "fail"
                srv.state.receipt_terminal_charge = 0
                res_fail = client_fail.use_card(
                    "smeltgate_232_usitc_oracle_live",
                    {},
                    max_price_micros=5000,
                    idem_key="unk_reconcile_fail_01",
                    reconcile_max_polls=4,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertFalse(res_fail.ok)
                self.assertTrue(res_fail.reconciled)
                self.assertEqual(res_fail.outcome, "fail")
                self.assertEqual(res_fail.charged_micros, 0)
                self.assertEqual(len(srv.state.use_calls), 1)
                self.assertEqual(client_fail.session_spent_micros, 0)
                self.assertEqual(client_fail.session_reserved_micros, 0)

            # C) Persistent outcome=unknown after x402 payment keeps budget locked & blocks follow-up over-budget sign
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as client_unk:
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.challenge_amount = 3000
                srv.state.x402_then_unknown = True
                srv.state.receipt_terminal_outcome = "unknown"
                res_unk = client_unk.use_card(
                    "smeltgate_232_usitc_oracle_live",
                    {},
                    max_price_micros=4000,
                    idem_key="unk_persist_lock_01",
                    signer=signer,
                    payer_address=signer.address,
                    reconcile_max_polls=3,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertFalse(res_unk.ok)
                self.assertFalse(res_unk.reconciled)
                self.assertEqual(res_unk.outcome, "unknown")
                self.assertEqual(res_unk.reconcile_polls, 3)
                self.assertEqual(len(srv.state.use_calls), 2)  # initial 402 + single paid attempt only
                self.assertEqual(client_unk.session_reserved_micros, 3000)

                srv.state.use_calls.clear()
                with self.assertRaises(sdk.BudgetCapExceededError):
                    client_unk.use_card(
                        "smeltgate_232_usitc_oracle_live",
                        {},
                        max_price_micros=4000,
                        idem_key="unk_persist_lock_02",
                        signer=signer,
                        payer_address=signer.address,
                    )
                self.assertEqual(len(srv.state.use_calls), 1)

            # D) Negative: spoofed receipt run_id or idem_key mismatch fails closed immediately
            with sdk.X402BazaarClient(base_url=srv.base_url, default_max_price_micros=5000) as client_spoof:
                srv.state.reset()
                srv.state.unknown_polls_before_terminal = 0
                srv.state.receipt_override_run_id = "r_other_attacker_run"
                with self.assertRaises(sdk.X402SecurityError) as cm_rid:
                    client_spoof.reconcile_receipt(
                        "r_expected_01",
                        idem_key="reconcile_spoof_rid",
                        max_polls=3,
                        base_delay_sec=0.0,
                        sleep_fn=lambda _: None,
                    )
                self.assertEqual(cm_rid.exception.code, "receipt_run_id_mismatch")
                self.assertEqual(len(srv.state.receipt_calls), 1)

                srv.state.reset()
                srv.state.unknown_polls_before_terminal = 0
                srv.state.receipt_override_idem_key = "wrong_other_idem_key"
                with self.assertRaises(sdk.X402SecurityError) as cm_ik:
                    client_spoof.reconcile_receipt(
                        "r_expected_02",
                        idem_key="reconcile_spoof_idem",
                        max_polls=3,
                        base_delay_sec=0.0,
                        sleep_fn=lambda _: None,
                    )
                self.assertEqual(cm_ik.exception.code, "receipt_idem_key_mismatch")
                self.assertEqual(len(srv.state.receipt_calls), 1)

            # E) Idempotency invariant across pre-402 & post-402 503 retries + replay accounting
            with sdk.X402BazaarClient(
                base_url=srv.base_url,
                default_max_price_micros=5000,
                session_budget_micros=5000,
                allow_auto_pay=True,
            ) as client_idem:
                srv.state.reset()
                srv.state.mode = "x402_v2"
                srv.state.challenge_amount = 2000
                srv.state.transient_503_before_402 = 1
                srv.state.transient_503_after_402 = 1
                res_id = client_idem.use_card(
                    "smeltgate_232_usitc_oracle_live",
                    {},
                    max_price_micros=5000,
                    idem_key="idem_immutable_01",
                    signer=signer,
                    payer_address=signer.address,
                    max_transport_retries=2,
                    retry_backoff_sec=0.0,
                    sleep_fn=lambda _: None,
                )
                self.assertTrue(res_id.ok)
                self.assertEqual(len(srv.state.use_calls), 4)
                self.assertEqual({c["idem_hdr"] for c in srv.state.use_calls}, {"idem_immutable_01"})
                self.assertEqual({c["idem_body"] for c in srv.state.use_calls}, {"idem_immutable_01"})
                self.assertEqual(client_idem.session_spent_micros, 2000)

    def test_06_cli_use_idempotency_stale_price_and_unknown_negative(self) -> None:
        with _ConformanceMockServer() as srv, tempfile.TemporaryDirectory() as td:
            kr_dir = pathlib.Path(td)
            cli._write_atomic_0600(kr_dir / "buyer_key", srv.state.valid_buyer_token + "\n")
            stale_env_tok = _tok("stale_env_token_9999")

            home_kr = pathlib.Path(td) / ".causal-store-v2"

            def run_cli(argv: list[str], extra_env: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
                buf = io.StringIO()
                with (
                    mock.patch.object(cli, "DEFAULT_KEYRING_DIR", str(home_kr)),
                    mock.patch.dict(os.environ, _clean_bazaar_env(extra_env), clear=True),
                ):
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(argv)
                return rc, json.loads(buf.getvalue())

            # 1) Negative --max-price-micros rejected fail-closed before HTTP call
            rc, out = run_cli(
                ["--store-url", srv.base_url, "--keyring-dir", str(kr_dir), "use", "card_a", "--max-price-micros", "-100"]
            )
            self.assertEqual(rc, 2)
            self.assertEqual(out.get("code"), "invalid_budget_cap")
            self.assertEqual(len(srv.state.mcp_calls), 0)

            # 2) Stale price from MCP bazaar_use -> exit 1, NO fallback key retry, idem_key preserved
            srv.state.reset()
            srv.state.mcp_use_mode = "stale_price"
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "--keyring-dir", str(kr_dir),
                    "use", "card_a",
                    "--max-price-micros", "3000",
                    "--idem-key", "cli_stale_001",
                ],
                extra_env={"BAZAAR_API_KEY": stale_env_tok},
            )
            self.assertEqual(rc, 1)
            self.assertEqual(out.get("code"), "exceeds_max_price_micros")
            self.assertEqual(out.get("idem_key"), "cli_stale_001")
            self.assertEqual(len(srv.state.mcp_calls), 1)

            # 3) Negative outcome=unknown with unauthorized code -> MUST NOT retry with fallback token!
            srv.state.reset()
            srv.state.mcp_use_mode = "unknown_top_level"
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "--keyring-dir", str(kr_dir),
                    "use", "card_a",
                    "--idem-key", "cli_unk_noretry_01",
                ],
                extra_env={"BAZAAR_API_KEY": stale_env_tok},
            )
            self.assertEqual(rc, 1)
            self.assertEqual(out.get("outcome"), "unknown")
            self.assertEqual(out.get("run_id"), "r_mcp_unk_top")
            self.assertEqual(out.get("idem_key"), "cli_unk_noretry_01")
            self.assertEqual(len(srv.state.mcp_calls), 1)

            # 4) Buggy gateway returning ok=True + outcome=unknown -> CLI still exits 1 (non-ok!)
            srv.state.reset()
            srv.state.mcp_use_mode = "unknown_ok_true_buggy_gw"
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "--keyring-dir", str(kr_dir),
                    "use", "card_a",
                    "--idem-key", "cli_unk_oktrue_01",
                ]
            )
            self.assertEqual(rc, 1)
            self.assertEqual(out.get("outcome"), "unknown")
            self.assertEqual(out.get("idem_key"), "cli_unk_oktrue_01")

            # 5) REST fallback (MCP 404 -> POST /use/<card>): sends BOTH max_price_micros & max_cost_micros
            #    and fails over on pre-execution 401 with IDENTICAL Idempotency-Key
            srv.state.reset()
            srv.state.mcp_status_code = 404
            srv.state.rest_use_require_auth = True
            srv.state.mode = "ok"
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "use", "card_rest_01",
                    "--max-price-micros", "4500",
                    "--idem-key", "cli_rest_idem_01",
                ],
                extra_env={"BAZAAR_API_KEY": stale_env_tok, "HOME": td},
            )
            # Without ~/.causal-store-v2/buyer_key it gets 401; now place buyer_key under HOME/.causal-store-v2
            self.assertEqual(rc, 1)
            cli._write_atomic_0600(home_kr / "buyer_key", srv.state.valid_buyer_token + "\n")
            srv.state.use_calls.clear()
            rc2, out2 = run_cli(
                [
                    "--store-url", srv.base_url,
                    "use", "card_rest_01",
                    "--max-price-micros", "4500",
                    "--idem-key", "cli_rest_idem_02",
                ],
                extra_env={"BAZAAR_API_KEY": stale_env_tok, "HOME": td},
            )
            self.assertEqual(rc2, 0)
            self.assertTrue(out2.get("ok"))
            self.assertEqual(len(srv.state.use_calls), 2)
            for call in srv.state.use_calls:
                self.assertEqual(call["idem_hdr"], "cli_rest_idem_02")
                self.assertEqual(call["idem_body"], "cli_rest_idem_02")
                self.assertEqual(call["max_price_micros"], 4500)
                self.assertEqual(call["max_cost_micros"], 4500)

    def test_07_cli_receipt_reconciliation_rest_fallback_and_mark(self) -> None:
        with _ConformanceMockServer() as srv, tempfile.TemporaryDirectory() as td:
            home_kr = pathlib.Path(td) / ".causal-store-v2"
            cli._write_atomic_0600(home_kr / "buyer_key", srv.state.valid_buyer_token + "\n")
            stale_env_tok = _tok("stale_env_rcpt_8888")

            def run_cli(argv: list[str], extra_env: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
                buf = io.StringIO()
                env_map = {"HOME": td}
                if extra_env:
                    env_map.update(extra_env)
                with (
                    mock.patch.object(cli, "DEFAULT_KEYRING_DIR", str(home_kr)),
                    mock.patch.dict(os.environ, _clean_bazaar_env(env_map), clear=True),
                ):
                    with contextlib.redirect_stdout(buf):
                        rc = cli.main(argv)
                return rc, json.loads(buf.getvalue())

            # 1) MCP bazaar_receipt with stale env token fails over to disk buyer_key cleanly
            srv.state.reset()
            rc, out = run_cli(
                ["--store-url", srv.base_url, "receipt", "r_cli_rec_01"],
                extra_env={"BAZAAR_API_KEY": stale_env_tok},
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out.get("ok"))
            self.assertEqual(out["receipt"]["run_id"], "r_cli_rec_01")
            self.assertEqual(len(srv.state.mcp_calls), 2)

            # 2) MCP bazaar_receipt returning still-unknown preserves outcome=unknown cleanly
            srv.state.reset()
            srv.state.mcp_receipt_mode = "still_unknown"
            rc, out = run_cli(["--store-url", srv.base_url, "receipt", "r_cli_still_unk"])
            self.assertEqual(rc, 0)
            self.assertEqual(out["receipt"]["outcome"], "unknown")

            # 3) Regression: when MCP /mcp returns 404, `bazaar receipt <run_id>` (with or without --card-id,
            #    and NO --memo) MUST call read-only GET /receipt/<run_id> and NEVER fabricate POST /receipt!
            srv.state.reset()
            srv.state.mcp_status_code = 404
            srv.state.rest_receipt_require_auth = True
            srv.state.unknown_polls_before_terminal = 0
            srv.state.receipt_terminal_outcome = "ok"
            rc, out = run_cli(
                ["--store-url", srv.base_url, "receipt", "r_rest_rec_01", "--card-id", "card_hint_1"],
                extra_env={"BAZAAR_API_KEY": stale_env_tok},
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out["receipt"]["run_id"], "r_rest_rec_01")
            self.assertEqual(out["receipt"]["outcome"], "ok")
            self.assertEqual(len(srv.state.receipt_calls), 2)  # 401 with stale env -> 200 with buyer_key
            self.assertEqual(len(srv.state.post_receipt_calls), 0, "Read-only reconciliation must NEVER POST /receipt")

            # 4) Explicit recipe write (`--card-id` + `--memo`, no run_id) calls POST /receipt
            srv.state.reset()
            srv.state.mcp_status_code = 404
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "receipt",
                    "--card-id", "recipe_card_01",
                    "--memo", "verified gotcha note",
                    "--outcome", "fail",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(srv.state.post_receipt_calls), 1)
            self.assertEqual(srv.state.post_receipt_calls[0]["body"]["outcome"], "fail")

            # 5) `bazaar mark` fallback to MCP `bazaar_receipt` forwards `mark_evidence`
            srv.state.reset()
            srv.state.mark_status_code = 404
            rc, out = run_cli(
                [
                    "--store-url", srv.base_url,
                    "mark", "r_mark_01",
                    "--verdict", "wrong",
                    "--basis", "cross_checked",
                    "--field", "email",
                    "--evidence-run-id", "r_evidence_99",
                    "--note", "bounced on SMTP",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(srv.state.mcp_calls), 1)
            m_args = srv.state.mcp_calls[0]["arguments"]
            self.assertEqual(m_args["run_id"], "r_mark_01")
            self.assertEqual(m_args["mark_verdict"], "wrong")
            self.assertEqual(m_args["mark_evidence"], {"evidence_run_id": "r_evidence_99"})

    def test_08_mcp_stdio_bridge_idempotency_unknown_and_stale_price_guards(self) -> None:
        with _ConformanceMockServer() as srv, tempfile.TemporaryDirectory() as td:
            kr = pathlib.Path(td)
            buyer_file = kr / "buyer_key"
            seller_file = kr / "edge_seat_key"
            cli._write_atomic_0600(buyer_file, srv.state.valid_buyer_token + "\n")
            cli._write_atomic_0600(seller_file, srv.state.valid_seller_token + "\n")
            stale_env_tok = _tok("stale_mcp_env_7777")

            env_with_stale = {"BAZAAR_API_KEY": stale_env_tok}

            # 1) Pre-execution 401 failover preserves byte-exact JSON-RPC payload & idem_key
            srv.state.reset()
            srv.state.mcp_use_mode = "auth_then_ok"
            st = mcp_bridge.BridgeState(
                mcp_url=f"{srv.base_url}/mcp",
                key_file=buyer_file,
                seller_key_file=seller_file,
                timeout_sec=10.0,
                env=env_with_stale,
            )
            use_msg = {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "bazaar_use",
                    "arguments": {"card_id": "card_x", "inputs": {"a": 1}, "idem_key": "mcp_idem_immutable_01", "max_price_micros": 3000},
                },
            }
            replies = st.forward(use_msg)
            self.assertEqual(len(replies), 1)
            self.assertFalse(replies[0]["result"]["isError"])
            self.assertEqual(len(srv.state.mcp_calls), 2)
            self.assertEqual(srv.state.mcp_calls[0]["raw_bytes"], srv.state.mcp_calls[1]["raw_bytes"])
            self.assertEqual(srv.state.mcp_calls[0]["token"], stale_env_tok)
            self.assertEqual(srv.state.mcp_calls[1]["token"], srv.state.valid_buyer_token)

            # 2) Negative: outcome=unknown (top-level, nested receipt, empty structuredContent) MUST NEVER retry!
            for unk_mode in ("unknown_top_level", "unknown_nested_receipt", "unknown_empty_sc_text"):
                srv.state.reset()
                srv.state.mcp_use_mode = unk_mode
                st_unk = mcp_bridge.BridgeState(
                    mcp_url=f"{srv.base_url}/mcp",
                    key_file=buyer_file,
                    seller_key_file=seller_file,
                    timeout_sec=10.0,
                    env=env_with_stale,
                )
                rep = st_unk.forward(use_msg)
                self.assertEqual(len(rep), 1)
                self.assertEqual(
                    len(srv.state.mcp_calls),
                    1,
                    f"MCP bridge MUST NOT retry on {unk_mode}",
                )

            # 3) Negative: stale price / 402 MUST NEVER fail over to another key!
            for sp_mode in ("stale_price", "stale_price_404_wrapped"):
                srv.state.reset()
                srv.state.mcp_use_mode = sp_mode
                st_sp = mcp_bridge.BridgeState(
                    mcp_url=f"{srv.base_url}/mcp",
                    key_file=buyer_file,
                    seller_key_file=seller_file,
                    timeout_sec=10.0,
                    env=env_with_stale,
                )
                rep = st_sp.forward(use_msg)
                self.assertEqual(len(rep), 1)
                self.assertEqual(len(srv.state.mcp_calls), 1, f"MCP bridge MUST NOT retry on {sp_mode}")

            # 4) Paid bazaar_publish_card routes automatically to seller key (edge_seat_key)
            srv.state.reset()
            st_pub = mcp_bridge.BridgeState(
                mcp_url=f"{srv.base_url}/mcp",
                key_file=buyer_file,
                seller_key_file=seller_file,
                timeout_sec=10.0,
                env=env_with_stale,
            )
            pub_msg = {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "bazaar_publish_card",
                    "arguments": {"title": "Paid Oracle", "card_id": "paid_c1", "price_micros": 5000},
                },
            }
            pub_rep = st_pub.forward(pub_msg)
            self.assertFalse(pub_rep[0]["result"]["isError"])
            self.assertEqual(srv.state.mcp_calls[0]["token"], srv.state.valid_seller_token)

            # 5) Security: cleartext remote HTTP refused & secrets redacted
            st_insecure = mcp_bridge.BridgeState(
                mcp_url="http://example.com/mcp",
                key_file=buyer_file,
                seller_key_file=seller_file,
                timeout_sec=5.0,
                env=env_with_stale,
            )
            sec_rep = st_insecure.forward({"jsonrpc": "2.0", "id": 12, "method": "tools/list", "params": {}})
            self.assertIn("error", sec_rep[0])
            self.assertNotIn(srv.state.valid_buyer_token, json.dumps(sec_rep))
            self.assertNotIn(stale_env_tok, json.dumps(sec_rep))

    def test_09_edge_bridge_outcome_unknown_stale_price_cap_and_fulfill_idempotency(self) -> None:
        with _ConformanceMockServer() as srv:
            # Tiny local HTTP upstream server returning outcome=unknown (without ok=False)
            class _UpstreamHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, fmt: str, *args: Any) -> None:
                    return

                def do_POST(self) -> None:
                    n = int(self.headers.get("Content-Length") or "0")
                    if n > 0:
                        self.rfile.read(n)
                    raw = json.dumps({"outcome": "unknown", "dispatched": True, "paid_micros": 5000}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(raw)

            up_httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _UpstreamHandler)
            up_httpd.daemon_threads = True
            up_thread = threading.Thread(target=up_httpd.serve_forever, daemon=True)
            up_thread.start()
            try:
                up_url = f"http://127.0.0.1:{up_httpd.server_address[1]}/run"

                # 1) All 4 adapters MUST preserve outcome="unknown" and paid_micros=0
                http_ad = edge_bridge.HttpUpstreamAdapter(up_url, timeout_sec=5.0)
                r_http = http_ad.execute({"x": 1}, {"run_id": "r_h1"})
                self.assertEqual(r_http.outcome, "unknown")
                self.assertEqual(r_http.paid_micros, 0)

                cmd_ad = edge_bridge.CommandAdapter(
                    f'{sys.executable} -c \'import json; print(json.dumps({{"outcome": "unknown", "dispatched": True}}))\'',
                    timeout_sec=5.0,
                )
                r_cmd = cmd_ad.execute({"x": 1}, {"run_id": "r_c1"})
                self.assertEqual(r_cmd.outcome, "unknown")
                self.assertEqual(r_cmd.paid_micros, 0)
                cmd_ad.close()

                py_ad_1 = edge_bridge.PythonTargetAdapter(lambda inp: {"outcome": "unknown", "dispatched": True})
                r_py1 = py_ad_1.execute({}, {"run_id": "r_p1"})
                self.assertEqual(r_py1.outcome, "unknown")
                self.assertEqual(r_py1.paid_micros, 0)
                py_ad_1.close()

                py_ad_2 = edge_bridge.PythonTargetAdapter(lambda inp: {"ok": False, "outcome": "unknown"})
                r_py2 = py_ad_2.execute({}, {"run_id": "r_p2"})
                self.assertEqual(r_py2.outcome, "unknown")
                self.assertEqual(r_py2.paid_micros, 0)
                py_ad_2.close()

                # Adapter D (McpStdioAdapter) inline stdio MCP server returning outcome=unknown
                mcp_srv_script = (
                    "import json, sys\n"
                    "for line in sys.stdin:\n"
                    "  msg = json.loads(line)\n"
                    "  if msg.get('method') == 'initialize':\n"
                    "    print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':{'protocolVersion':'2025-03-26','capabilities':{}}}), flush=True)\n"
                    "  elif msg.get('method') == 'tools/call':\n"
                    "    print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':{'isError':False,'structuredContent':{'outcome':'unknown','dispatched':True}}}), flush=True)\n"
                )
                with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
                    tf.write(mcp_srv_script)
                    mcp_srv_path = tf.name
                try:
                    mcp_ad = edge_bridge.McpStdioAdapter(f"{sys.executable} {mcp_srv_path}", "demo_tool", timeout_sec=5.0)
                    r_mcp = mcp_ad.execute({"q": "test"}, {"run_id": "r_m1"})
                    self.assertEqual(r_mcp.outcome, "unknown")
                    self.assertEqual(r_mcp.paid_micros, 0)
                finally:
                    os.unlink(mcp_srv_path)

                # 2) EdgeHandBridge stale cached price clamp + idempotent handle_event + secret redaction
                exec_count = 0
                seat_tok = _tok("edge_seat_secret_5555")

                def target_fn(inp: dict[str, Any]) -> dict[str, Any]:
                    nonlocal exec_count
                    exec_count += 1
                    if inp.get("mode") == "unknown":
                        return {"outcome": "unknown", "dispatched": True, "paid_micros": 5000}
                    return {"ok": True, "paid_micros": 5000, "leaked": f"Bearer {seat_tok}"}

                spec = edge_bridge.CardHandSpec(
                    hand_id="hand_conformance_1",
                    card_id="card_conformance_1",
                    title="Conformance Edge Hand",
                    price_micros=5000,
                )
                adapter = edge_bridge.PythonTargetAdapter(target_fn, timeout_sec=5.0)
                log_buf = io.StringIO()
                with edge_bridge.EdgeHandBridge(
                    store_url=srv.base_url,
                    token=seat_tok,
                    spec=spec,
                    adapter=adapter,
                    install_signals=False,
                    log_stream=log_buf,
                ) as bridge:
                    # Stale cached price (5000) vs event max_cost_micros (2000) -> paid_micros clamped to 2000!
                    srv.state.fulfill_503_remaining = 1
                    res1 = bridge.handle_event(
                        {"run_id": "r_edge_cap_1", "card_id": "card_conformance_1", "hand_id": "hand_conformance_1", "input": {}, "max_cost_micros": 2000}
                    )
                    self.assertTrue(res1.get("ok"))
                    self.assertEqual(exec_count, 1)
                    self.assertEqual(len(srv.state.fulfill_calls), 2)  # 503 then 200 without re-executing adapter
                    sent_body = srv.state.fulfill_calls[-1]
                    self.assertEqual(sent_body["outcome"], "ok")
                    self.assertEqual(sent_body["paid_micros"], 2000)
                    self.assertNotIn(seat_tok, json.dumps(sent_body))

                    # Idempotent replay of exact same run_id does NOT re-execute adapter!
                    res2 = bridge.handle_event(
                        {"run_id": "r_edge_cap_1", "card_id": "card_conformance_1", "hand_id": "hand_conformance_1", "input": {}, "max_cost_micros": 2000}
                    )
                    self.assertTrue(res2.get("ok"))
                    self.assertEqual(exec_count, 1)

                    # outcome=unknown event fulfills outcome="unknown" with paid_micros=0
                    res3 = bridge.handle_event(
                        {"run_id": "r_edge_unk_1", "card_id": "card_conformance_1", "hand_id": "hand_conformance_1", "input": {"mode": "unknown"}, "max_cost_micros": 5000}
                    )
                    self.assertTrue(res3.get("ok"))
                    unk_body = srv.state.fulfill_calls[-1]
                    self.assertEqual(unk_body["outcome"], "unknown")
                    self.assertEqual(unk_body["paid_micros"], 0)
            finally:
                up_httpd.shutdown()
                up_httpd.server_close()
                up_thread.join(timeout=2.0)


if __name__ == "__main__":
    if "--live-receipt" in sys.argv:
        rec = verify_live_x402_info(LIVE_STORE_URL)
        out = {
            "ok": True,
            "url": rec["url"],
            "http_status": rec["http_status"],
            "raw_http_sha256": rec["raw_http_sha256"],
            "network": rec["descriptor"].network,
            "chainId": rec["descriptor"].chain_id,
            "asset_contract": rec["descriptor"].asset_contract,
            "payTo": rec["descriptor"].pay_to,
            "readiness": rec["descriptor"].readiness,
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        raise SystemExit(0)
    unittest.main(verbosity=2)
