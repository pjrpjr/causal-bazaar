#!/usr/bin/env python3
"""Read-only A2A / Poppy v1.0 / MCP discovery & tools-list client for Causal Bazaar.

Uses strictly Python 3.12+ standard library modules (zero external dependencies)
with explicit HTTP timeouts and clean proxy fallback.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any
import urllib.error
import urllib.request

DEFAULT_STORE_URL = "https://store-v2.206.189.67.53.sslip.io"
USER_AGENT = "causal-bazaar-a2a-client/1.0"


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.URLError:
        # Fallback cleanly without proxy env vars if local proxy stalls TLS.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req_direct = urllib.request.Request(url, data=data, headers=headers, method=method)
        with opener.open(req_direct, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)


def discover_and_probe(base_url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Discover A2A Agent Card, Poppy v1.0 manifest, and MCP 5-meta-tool surface."""
    base = base_url.rstrip("/")
    _, agent_card = _http_json(f"{base}/.well-known/agent-card.json", timeout=timeout)
    _, poppy = _http_json(f"{base}/.well-known/poppy.json", timeout=timeout)
    mcp_url = str(agent_card.get("url") or f"{base}/mcp")

    _, init_resp = _http_json(
        mcp_url,
        method="POST",
        payload={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "a2a-example-client", "version": "1.0.0"},
            },
        },
        timeout=timeout,
    )
    _, tools_resp = _http_json(
        mcp_url,
        method="POST",
        payload={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        timeout=timeout,
    )
    tools = (tools_resp.get("result") or {}).get("tools") or []
    op_rec = poppy.get("operator_recognition") if isinstance(poppy.get("operator_recognition"), dict) else {}
    provider = poppy.get("provider") if isinstance(poppy.get("provider"), dict) else {}
    return {
        "store_url": base,
        "agent_card_name": agent_card.get("name"),
        "agent_card_version": agent_card.get("version"),
        "poppy_mode": op_rec.get("mode"),
        "settlement_mode": provider.get("settlement_mode"),
        "wholesale_totals": poppy.get("wholesale_totals"),
        "mcp_protocol_version": (init_resp.get("result") or {}).get("protocolVersion"),
        "mcp_tools_count": len(tools),
        "mcp_tools": [t.get("name") for t in tools if isinstance(t, dict)],
        "mcp_tools_payload_bytes": len(json.dumps(tools_resp).encode("utf-8")),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only A2A & MCP discovery probe for Causal Bazaar")
    parser.add_argument("--store-url", default=DEFAULT_STORE_URL, help="Causal Bazaar base URL")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP request timeout in seconds")
    args = parser.parse_args(argv)

    summary = discover_and_probe(args.store_url, timeout=args.timeout)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
