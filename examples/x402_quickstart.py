#!/usr/bin/env python3
"""Zero-Signup Base Mainnet USDC (x402) Buyer Quickstart for Causal Bazaar.

Verifies live store readiness (`GET /x402/info`), inspects the 16 live Base Mainnet USDC
(`x402`) paid oracles (`GET /card/<id>`), probes `GET /x402/catalog`, and checks
offline Base Mainnet USDC EIP-712 / ERC-3009 domain-separator parity using an
explicitly marked deterministic test-only key (zero real private keys, zero
on-chain transfers).

Run from repo root:
    python3 examples/x402_quickstart.py
"""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sdk" / "python"))

import x402_bazaar_buyer as sdk  # noqa: E402

DEFAULT_STORE_URL = "https://store-v2.206.189.67.53.sslip.io"
LIVE_FORENSIC_ORACLE_IDS = (
    "part202_us_forensic_oracle_live",
    "smeltgate_232_usitc_oracle_live",
    "evm_proxy_sourcify_oracle_live",
    "us_tls_dnssec_dmarc_witness_live",
    "us_zero_ram_web_markdown_fetch_live",
    "us_airgapped_cloud_sandbox_exec_live",
    "evm_patch_drift_oracle_live",
    "sovereign_dd2vm_live_compiler",
    "sovereign_nsa_idr_live_packer",
    "sovereign_48e_macr_live_auditor",
    "sovereign_ppwr_pfas_live_sealer",
    "sovereign_supramolecular_chain_sealer",
    "sovereign_eu_ai_act_annex4_sealer",
    "sovereign_eu_dora_roi_sealer",
    "sovereign_eu_nis2_incident_sealer",
    "sovereign_sec_cyber_8k_sealer",
)


def _fetch_json(url: str, *, timeout: float = 15.0) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "causal-bazaar-x402-quickstart/2.2.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw_body": body[:240]}
        return exc.code, parsed


def main() -> int:
    store_url = DEFAULT_STORE_URL.rstrip("/")

    info_status, info = _fetch_json(f"{store_url}/x402/info")
    if info_status != 200:
        raise RuntimeError(f"Expected HTTP 200 from /x402/info, got {info_status}: {info}")
    if info.get("enabled") is not True or info.get("readiness") != "ready":
        raise RuntimeError(f"Store x402 is not ready: {info}")
    if info.get("chainId") != sdk.BASE_MAINNET_CHAIN_ID:
        raise RuntimeError(f"Unexpected chainId: {info.get('chainId')}")

    asset_contract = str(info.get("asset", {}).get("contract", ""))
    pay_to = str(info.get("payTo", ""))
    if asset_contract.lower() != sdk.BASE_MAINNET_USDC_CONTRACT.lower():
        raise RuntimeError(f"Unexpected USDC contract: {asset_contract}")
    if pay_to.lower() != sdk.BAZAAR_BASE_USDC_PAY_TO.lower():
        raise RuntimeError(f"Unexpected payTo address: {pay_to}")

    oracle_rows: list[dict[str, Any]] = []
    for cid in LIVE_FORENSIC_ORACLE_IDS:
        status, payload = _fetch_json(f"{store_url}/card/{cid}")
        if status != 200:
            raise RuntimeError(f"Expected HTTP 200 from /card/{cid}, got {status}: {payload}")
        card = payload.get("card", payload)
        if not isinstance(card, dict):
            raise RuntimeError(f"Malformed card envelope for {cid}")
        presence = card.get("presence_state")
        if presence != "in":
            raise RuntimeError(f"Card {cid} is not online ('in'): presence_state={presence!r}")
        oracle_rows.append(
            {
                "card_id": cid,
                "presence_state": presence,
                "is_public": card.get("is_public"),
                "price_micros": card.get("price_micros"),
                "status_tag": card.get("status_tag"),
                "use_url": f"{store_url}/use/{cid}",
            }
        )

    catalog_status, _ = _fetch_json(f"{store_url}/x402/catalog")

    computed_ds = "0x" + sdk.compute_eip712_domain_separator().hex()
    if computed_ds != sdk.BASE_MAINNET_USDC_DOMAIN_SEPARATOR:
        raise RuntimeError(f"EIP-712 domain separator mismatch: {computed_ds}")

    test_signer = sdk.OfflineTestSecp256k1Signer(
        b"causal-bazaar-quickstart-offline-test-key",
        acknowledge_test_only=True,
    )
    now_ts = int(time.time())
    auth = sdk.build_usdc_transfer_authorization(
        from_address=test_signer.address,
        to_address=sdk.BAZAAR_BASE_USDC_PAY_TO,
        value_micros=int(oracle_rows[0]["price_micros"] or 50000),
        max_price_micros=50000,
        valid_after=max(0, now_ts - 30),
        valid_before=now_ts + 60,
        now_ts=now_ts,
        nonce="0x" + "01" * 32,
    )
    sig = test_signer(auth.typed_data, auth.digest)
    recovered = sdk.ecrecover_address(auth.digest, sig)
    if recovered != test_signer.address:
        raise RuntimeError("Offline EIP-712 ecrecover verification failed")

    summary = {
        "ok": True,
        "store_url": store_url,
        "x402_info": {
            "enabled": info.get("enabled"),
            "readiness": info.get("readiness"),
            "network": info.get("network"),
            "chainId": info.get("chainId"),
            "usdc_contract": asset_contract,
            "payTo": pay_to,
        },
        "x402_catalog_http_status": catalog_status,
        "eip712_domain_separator": computed_ds,
        "offline_test_signer_roundtrip": "verified",
        "live_forensic_oracles": oracle_rows,
        "invocation_snippets": {
            "discover_cards": f"curl -s '{store_url}/find?q=forensic&limit=10'",
            "mcp_endpoint": f"{store_url}/mcp",
            "x402_info": f"curl -s '{store_url}/x402/info'",
            "use_with_max_price_guard": (
                f"curl -s -X POST '{store_url}/use/part202_us_forensic_oracle_live' "
                "-H 'Content-Type: application/json' "
                "-d '{\"inputs\":{\"domain\":\"webmd.com\"},\"max_price_micros\":50000,\"idem_key\":\"demo-001\"}'"
            ),
            "evm_drift_list_presets": (
                f"curl -s -X POST '{store_url}/use/evm_patch_drift_oracle_live' "
                "-H 'Content-Type: application/json' "
                "-d '{\"inputs\":{\"action\":\"list_presets\"},\"max_price_micros\":50000,\"idem_key\":\"demo-evm-presets-001\"}'"
            ),
            "evm_drift_veda_preset": (
                f"curl -s -X POST '{store_url}/use/evm_patch_drift_oracle_live' "
                "-H 'Content-Type: application/json' "
                "-d '{\"inputs\":{\"preset\":\"veda_flagship_eth\",\"include_tsa\":true},\"max_price_micros\":50000,\"idem_key\":\"demo-evm-veda-001\"}'"
            ),
            "usdc_deposit_verify": (
                f"curl -s -X POST '{store_url}/api/wallet/usdc/verify' "
                "-H 'Content-Type: application/json' "
                "-d '{\"tx_hash\":\"0xYOUR_BASE_MAINNET_USDC_TRANSFER_TX\"}'"
            ),
            "eu_ai_act_annex4": (
                f"curl -s -X POST '{store_url}/use/sovereign_eu_ai_act_annex4_sealer' "
                "-H 'Content-Type: application/json' "
                "-d '{\"inputs\":{},\"max_price_micros\":75000,\"idem_key\":\"demo-eu-aia-001\"}'"
            ),
            "sec_cyber_8k": (
                f"curl -s -X POST '{store_url}/use/sovereign_sec_cyber_8k_sealer' "
                "-H 'Content-Type: application/json' "
                "-d '{\"inputs\":{},\"max_price_micros\":75000,\"idem_key\":\"demo-sec-8k-001\"}'"
            ),
        },
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
