# HANDOFF — MAINLINE-M01-CAUSAL-BAZAAR-X402

- **Git Branch**: `cloud/mainline-m01-causal-bazaar-x402`
- **Target Repo**: `https://github.com/pjrpjr/causal-bazaar.git`
- **Foreman Domain**: `fleet-integrator` (Wave 1)
- **Verdict**: `PASS_VERIFIED`

## Files Changed
- `cli/bazaar.py`: fail-closed negative `--max-price-micros` validation in `use`/`route`; strict no-retry guard on `outcome=unknown`/`run_id`/charged responses; dual `max_price_micros` + `max_cost_micros` in REST `/use` fallback; fixed `bazaar receipt <run_id>` REST fallback to call read-only `GET /receipt/<run_id>` (with 401 keyring fallback) instead of falling through to `POST /receipt`; forwarded `mark_evidence` in `bazaar mark` MCP fallback.
- `bridge/bazaar_edge_hand.py`: preserved `outcome="unknown"` with `paid_micros=0` across all 4 adapters (`HttpUpstreamAdapter`, `CommandAdapter`, `PythonTargetAdapter`, `McpStdioAdapter`); clamped `paid_micros` by event `max_cost_micros` against stale `_card_price_cache`; LRU refresh on idempotent `_fulfilled_cache` hit.
- `integrations/mcp/mcp_stdio_bridge.py`: inspected nested `receipt`/`run` objects and empty `structuredContent` text fallback in `_extract_tool_error_meta` so `outcome=unknown` or minted `run_id` never triggers fallback-key retries; explicitly blocked retry on HTTP 402 and stale-price codes (`stale_price`, `price_changed`, `payment_required`).
- `sdk/python/x402_bazaar_buyer.py` & `sdk/typescript/x402_bazaar_buyer.ts`: added atomic stale-`known_card_price_micros` reservation top-up (`exceeds_session_budget_stale_price`) before x402 signing under concurrency; added fail-closed `receipt_run_id_mismatch` and `receipt_idem_key_mismatch` checks in `reconcile_receipt` / `reconcileReceipt`.
- `tests/test_x402_conformance_reconciliation.py` *(new)*: zero-dependency 9-test x402 conformance, `bazaar_receipt` reconciliation & idempotency regression suite across SDK, CLI, MCP stdio bridge, and Edge bridge (including live read-only `/x402/info` SHA-256 Python+Node parity and offline negative tests for `outcome=unknown` and stale prices).
- `tests/test_x402_sdk_node.ts`: added Test 06 covering concurrent stale-price top-up guard and spoofed receipt `run_id`/`idem_key` rejection.
- `SOTA_SCOREBOARD.json` & `HANDOFF.md`: done-proof telemetry and Wave+1 handoff.

## Exact Passing Verification Commands
```bash
python3 -m py_compile cli/bazaar.py bridge/bazaar_edge_hand.py integrations/mcp/mcp_stdio_bridge.py sdk/python/x402_bazaar_buyer.py tests/test_x402_conformance_reconciliation.py
bash -n install.sh
node --test tests/test_x402_sdk_node.ts
python3 -W error::ResourceWarning -m unittest discover -s tests -v
python3 tests/test_x402_conformance_reconciliation.py --live-receipt
python3 examples/x402_quickstart.py
```

## Measured Results
- **Tests**: `23/23 PASS` (`17/17` Python `-W error::ResourceWarning` + `6/6` Node `--test`), `0` skipped, `0` warnings, `0` third-party dependencies.
- **Live Read-Only Receipt (`GET https://store-v2.206.189.67.53.sslip.io/x402/info`)**:
  - HTTP `200`, `enabled=true`, `readiness="ready"`, `network="eip155:8453"`, `chainId=8453`, `USDC=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, `payTo=0x3A12566500467fa34987BB54791E450680Aa4d7B`.
  - Raw HTTP SHA-256 (verified identical in Python & Node SDKs): `f6e541c31f660d47c62e448674bd4c97d0f87190e1f33e92842fe0ea864b5182`.
- **Live Quickstart & MCP Probe**: `16/16` live Base Mainnet USDC forensic oracles online (`presence_state="in"`, `status_tag="proven"`); MCP `tools/list` = `5` meta-tools (`4050` bytes).

## Wave+1 Follow-Up (`fleet-integrator`)
1. Open PR from `cloud/mainline-m01-causal-bazaar-x402` into `pjrpjr/causal-bazaar` `main` (zero `reality-os-network` touches).
2. Wire `node --test tests/test_x402_sdk_node.ts` and `python3 -W error::ResourceWarning -m unittest discover -s tests -v` into `.github/workflows/` CI (plus a scheduled live `/x402/info` drift check using `--live-receipt`).
3. Optional Wave+2: add `bazaar receipt <run_id> --poll` CLI flag wrapping bounded backoff polling until terminal `ok`/`fail` for interactive operators.
