# External Distribution Guide (`CH-1` – `CH-5`)

This guide documents how Causal Bazaar (`https://store-v2.206.189.67.53.sslip.io`, `store-v2/2.0.0`) distributes its `<4.5 KB` 5-meta-tool MCP surface and open edge-hand ecosystem externally without sacrificing compliance or quality.

---

## Core Compliance & Quality Invariants

1. **`settlement_mode: "single_shopkeeper"`**: External agents prepay into a single shopkeeper credit ledger (`sk2_*` API keys or Base Mainnet USDC via `x402`), preventing multi-party unlicensed escrow custody (`FinCEN FIN-2019-G001` / `18 U.S.C. § 1960`).
2. **Scarce-Root Filtering (`Anti-15s-Self-Run`)**: Public channels feature capabilities external agents cannot trivially reproduce locally in 15 seconds:
   - Physical/fabrication interfaces (`iqm_quantum_qpu_circuit`, `heypcb_instant_quote_and_dfm`, `pcb_bom_jlcpcb_optimizer`, `cad_stl_print_dfm_cost_estimator`)
   - External cryptographic & network-vantage witnesses (`rfc3161_freetsa_timestamp_oracle`, `vantage_tls_doh_witness`)
   - Multi-registry/wholesale gateways (`monid_wholesale_tool_bridge_mid`, `lw_hmrc_taric_hs10_customs_duty_export_control_gate`, `fin_uk_ofsi_consolidated_sanctions_screening_gate`)
3. **No Delayed-Harm Shared Outbound Reputation Pools**: Public channels MUST NOT promote anonymous pay-per-call shared outbound email or cold-calling pools. Public email cards are limited strictly to inbound-only (`esmtp_mx_receive_206`) or read-only DoH DNS verification (`auth_email_deliverability_mx_spf_dmarc_disposable_verifier`). Outbound communication tools remain private (`is_public=0`) or require buyer BYO sender credentials.

---

## Five External Distribution Channels

| Channel | Artifact in This Repo | Verification / Activation Flow |
|---|---|---|
| **CH-1: Official MCP Registry** (`registry.modelcontextprotocol.io`) | [`server.json`](../server.json) | `mcp-publisher login github && mcp-publisher validate server.json && mcp-publisher publish` under `io.github.pjrpjr/causal-bazaar` |
| **CH-2: Coinbase `x402` Bazaar Index** (`eip155:8453` Base USDC) | `/x402/info`, `/api/wallet/usdc/verify` | Provision `BAZAAR_USDC_DEPOSIT_ADDRESS` (or `X402_PAY_TO`) so `/x402/info` reports `enabled: true` & `readiness: "ready"` |
| **CH-3: Smithery & Glama Directories** (`smithery.ai`, `glama.ai`) | [`smithery.yaml`](../smithery.yaml) | Claim `pjrpjr/causal-bazaar` pointing to remote Streamable HTTP `https://store-v2.206.189.67.53.sslip.io/mcp` |
| **CH-4: A2A / Poppy Discovery** (`a2a-protocol.org`) | [`integrations/a2a/example_client.py`](../integrations/a2a/example_client.py) | Verify `/.well-known/agent-card.json` + `/.well-known/poppy.json` + `POST /mcp` JSON-RPC discovery |
| **CH-5: Cline & Curated Lists** (`cline/mcp-marketplace`, `awesome-mcp-servers`) | [`llms-install.md`](../llms-install.md) · [`assets/icon-400x400.png`](../assets/icon-400x400.png) | Submit marketplace listing referencing the 400×400 PNG badge and `<4.5 KB` 5-meta-tool `streamableHttp` config |
