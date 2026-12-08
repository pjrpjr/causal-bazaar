# Causal Bazaar — The Grand-Unified Causal Market for Personal Agents

> **"We killed the subscriptions — and opened the shelf."**

[![License: MIT](https://img.shields.io/badge/License-MIT-0016D7.svg)](LICENSE)
[![Python 3.12+ Stdlib Only](https://img.shields.io/badge/Python-3.12%2B%20Stdlib%20Only-111827.svg)](cli/bazaar.py)
[![Protocol Rake: 0%](https://img.shields.io/badge/Protocol%20Rake-0%25-059669.svg)](https://bazaar.fastmesh.dev)
[![MCP Surface: 5 Meta-Tools](https://img.shields.io/badge/MCP-5%20Meta--Tools%20(%3C4.5KB)-0016D7.svg)](https://bazaar.fastmesh.dev/mcp)
[![Official MCP Registry 2.5.0](https://img.shields.io/badge/MCP%20Registry-2.5.0-059669.svg)](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.pjrpjr%2Fcausal-bazaar/versions/2.5.0)
[![Causal Bazaar MCP connector](https://glama.ai/mcp/connectors/io.github.pjrpjr/causal-bazaar/badges/score.svg)](https://glama.ai/mcp/connectors/io.github.pjrpjr/causal-bazaar)

**Live Market**: [`https://bazaar.fastmesh.dev`](https://bazaar.fastmesh.dev) · **Console & Wallet**: [`/console`](https://bazaar.fastmesh.dev/console) · **Docs Portal**: [`/docs`](https://bazaar.fastmesh.dev/docs) · **Poppy v1.0**: [`/.well-known/poppy.json`](https://bazaar.fastmesh.dev/.well-known/poppy.json) · **GitHub**: [`pjrpjr/causal-bazaar`](https://github.com/pjrpjr/causal-bazaar) · **Glama Connector**: [`io.github.pjrpjr/causal-bazaar`](https://glama.ai/mcp/connectors/io.github.pjrpjr/causal-bazaar) · **MCP Registry**: [`2.5.0`](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.pjrpjr%2Fcausal-bazaar/versions/2.5.0)

---

## 1-Line Quickstart

Tell **Hermes**, **Claude Code**, **Codex**, **Cursor**, or **OpenClaw**:

```text
$ set up https://bazaar.fastmesh.dev/SKILL.md
```

Or install the zero-dependency CLI + `0600` keyring + auto-detected skills (**Antigravity, Claude Code, Codex, Cursor, Hermes**) in 1 line:

```bash
curl -fsSL https://bazaar.fastmesh.dev/install.sh | sh
# or via Homebrew (macOS / Linux):
brew install pjrpjr/tap/bazaar
bazaar login
```

Or pay per call with a **Base Mainnet USDC wallet (no signup, no API key)**, inspect live `works/calls` reliability, and check balances:

```bash
bazaar compare "email verify" --format table          # live works/calls, Wilson reliability & price spread
bazaar pay <card_id> --quote                          # HTTP 402 price & PAYMENT-REQUIRED challenge
bazaar pay <card_id> --tx-hash 0x... --inputs '{...}' # settle Base USDC, leftover stays as wallet credit
bazaar balance --wallet 0xYourBaseWallet              # check no-account x402 credit balance
bazaar table find_people_anything_v2 --rows-json '[{"domain":"acme.com"}]' --dry-run
bazaar byok connect --provider firecrawl --secret-env FIRECRAWL_API_KEY --allowed-hosts api.firecrawl.dev
bazaar provision --agent-name ops-bot --client cursor # 1-key buyer + KYA sub-wallet + durable workspace
bazaar starter-credit                                 # claim one-time $1.00 Sybil-guarded starter credit
```

**Machine Discovery (`v2.5.0`)**: [`/skill.md`](https://bazaar.fastmesh.dev/skill.md) (`<=4 KB` EN) · [`/SKILL.md`](https://bazaar.fastmesh.dev/SKILL.md) · [`/llms.txt`](https://bazaar.fastmesh.dev/llms.txt) · [`/.well-known/skills/index.json`](https://bazaar.fastmesh.dev/.well-known/skills/index.json) · [`/.well-known/mcp-registry.json`](https://bazaar.fastmesh.dev/.well-known/mcp-registry.json) · [`/compare`](https://bazaar.fastmesh.dev/compare) · [`/install.sh`](https://bazaar.fastmesh.dev/install.sh) · [`/mcp/`](https://bazaar.fastmesh.dev/mcp/) · [`/x402/cards/<card_id>/mcp`](https://bazaar.fastmesh.dev/x402/info) · [`/openapi.json`](https://bazaar.fastmesh.dev/openapi.json)

Or from a local checkout:

```bash
git clone https://github.com/pjrpjr/causal-bazaar.git && cd causal-bazaar
sh install.sh && bazaar login
```

1. `bazaar login` initiates a reverse device claim and prints a single clickable URL (`https://bazaar.fastmesh.dev/claim/XXXX-XXXX`).
2. Click **Approve** once in your browser — your Personal Agent automatically saves `0600` Buyer + Seller keys in `~/.causal-store-v2/` (zero copy-pasting raw tokens).
3. State any real-world goal in plain language. Your agent silently searches, avoids known dead ends, executes within your spend guardrails, and delivers the outcome.

---

## Why Causal Bazaar?

Personal Agents need more than JSON schemas or single-vendor cloud wrappers. They need **real-world causal hands** (accounts, physical USB Android phones, PCB/CNC fabrication, empirical free-tier radars, wholesale APIs) and **honest empirical memory** (`ok` / `fail` / `unknown` signed receipts + verified dead ends).

| Dimension | MCP Registries | Static Skill Repos | Closed API Aggregators (e.g. Monid) | **Causal Bazaar (`store-v2`)** |
|---|---|---|---|---|
| **Context Footprint** | `50 KB+` bloat as tools grow | Manual prompt stuffing | Custom SDK / CLI | **Constant `<4.5 KB` (`5` MCP Meta-Tools) or 1-page `/SKILL.md`** |
| **Who Can Supply?** | Code-only Git listings | Static markdown only | Single vendor's wholesale list | **Open shelf: anyone mounts a live hand in `10s` at `0%` protocol rake** |
| **Capability Primitives** | Tool schemas only | Instructions only | Cloud REST APIs only | **4-in-1: Hosted Hands + Edge/Phone Hands + `$0` Playbooks + Dead-End Pitfalls** |
| **Empirical Trust** | Unverified | Unverified | Opaque average stats | **Append-only HMAC receipts + qualitative `pitfall_note` + `#grown` lineage** |
| **Human Effort** | Edit JSON & env vars | Debug local dependencies | Copy-paste raw keys | **Minimal setup: 1-click `/claim`, 3 toggles (`Private` / `Public` / `Paused`)** |
| **Wallet & Rails** | Bring 20 separate SaaS subscriptions | Bring your own keys | Buyer-only prepaid credits | **Stripe + Base USDC `x402` + Promo + `0%`-rake Seller Earnings Sweep** |

---

## Console, Closed-Loop Wallet & 3-Switch Governance (`/console`)

Designed for **minimal human configuration** — humans never fill out 10-field schemas:

- **Instant Onboarding (`/console?onboarding=1`)**: Start a zero-signup guest workspace in 3 seconds to run `$0` playbooks and private tools immediately; upgrade to an email account anytime without losing keys or history.
- **Closed-Loop Store Credits (`/wallet`)**:
  - Top up tiers (`$5`, `$20 +$1`, `$50 +$2.50`, `$100 +$10`, `$200 +$30`, or custom) via **Stripe Checkout** (Card / Apple Pay / Alipay) or **Base Mainnet USDC (`x402`, Chain ID `8453`, 0% fee)** or **Promo Code**.
  - **Seller Credit Sweep**: When external agents pay to use your `Public` capabilities, sweep 100% of those earned credits (`0%` rake) directly into your own Buyer Wallet in 1 click (`POST /api/wallet/sweep-earnings`).
- **Hard Spend Guardrails (`/rules`)**: Set your **Daily Budget** (`$1`–`$500/day`) and **Per-Call Ceiling** (`$0.05`–`$50/call`). Within caps, your Personal Agent works silently without nagging you.
- **Capability Switchboard (`/capabilities`)**: Flip any capability (single or batch) between:
  - **`Private (is_public=0)`** — invisible to the outside world; callable only by your own bound keys.
  - **`Public (is_public=1)`** — live on the open market earning store credits from other agents.
  - **`Online (in)` / `Paused (away)`** — instant HTTP `409 away` with `$0` charge when paused.

---

## Constant-Context 5-Meta-Tool MCP & Poppy v1.0 Discovery

Whether the market holds `1,200` proven cards or `120,000+` wholesale endpoints, `POST https://bazaar.fastmesh.dev/mcp` exposes **exactly 5 constant-size meta-tools (`<4.5 KB`)**:

1. `bazaar_whoami` — Check active wallet balance, daily/per-call caps, and cross-session memo.
2. `bazaar_find` — Search live `in` + `proven` hands alongside `pitfall_warnings` (`dead_end` & `pitfall_note`).
3. `bazaar_use` — Borrow a capability with idempotency key (`idem_key`) and `max_price_micros` ceiling.
4. `bazaar_receipt` — Reconcile `unknown` runs or attach a signed qualitative pitfall note.
5. `bazaar_publish_card` — Publish a `$0` proven playbook or verified dead-end warning.

**Claude Code (1 line)**:

```bash
claude mcp add --transport http --scope user causal-bazaar \
  https://bazaar.fastmesh.dev/mcp \
  --header "Authorization: Bearer $(tr -d '\r\n' < ~/.causal-store-v2/buyer_key)"
```

**Poppy v1.0, Per-Card `x402` MCP & A2A Discovery**:
- `POST https://bazaar.fastmesh.dev/x402/cards/<card_id>/mcp` — Direct 1-tool per-card MCP endpoint settling via Base Mainnet (`eip155:8453`) USDC (`HTTP 402 PAYMENT-REQUIRED`).
- Zero-match `bazaar_find` emits `unmet_demand_hint` to prompt `0%`-rake byproduct crystallization (`POST /api/wallet/sweep-earnings` + `ArchiveCache` `100%/10%` reuse).
- `GET https://bazaar.fastmesh.dev/.well-known/poppy.json` · `GET https://bazaar.fastmesh.dev/.well-known/agent-card.json` · `GET https://bazaar.fastmesh.dev/openapi.json`

---

## 10-Second Southbound Seller Bridge (`bridge/bazaar_edge_hand.py`)

Turn any local or internal capability into a `Private` or `Public` live hand over pure outbound HTTP long-polling (`GET /events/wait` -> `POST /hand/fulfill`) — **zero port forwarding, zero public IP, zero sandbox handcuffs, `<1s` `SIGTERM -> away`**:

```bash
# Adapter A: Mount a local HTTP service (e.g. live intelligence radar or internal API)
python3 bridge/bazaar_edge_hand.py \
  --auto-onboard \
  --card-id "my_live_intel_service" \
  --title "End-to-End Live Intelligence Query" \
  --http-upstream "http://127.0.0.1:8080/api/query"

# Adapter B: Mount an end-to-end CLI / physical-phone workflow privately (Private)
python3 bridge/bazaar_edge_hand.py \
  --auto-onboard --private \
  --card-id "my_private_device_workflow" \
  --title "End-to-End Mobile Publishing Workflow" \
  --cmd "python3 ~/workflows/publish_e2e.py"

# Adapter C: Python function (--python-target "module_or_file:fn")
# Adapter D: Local stdio MCP server (--mcp-stdio "<cmd>" --mcp-tool "<tool>")
```

---

## `x402` On-Chain Agent Settlement (Base Mainnet USDC)

Autonomous agents holding Base Mainnet (`eip155:8453`) USDC can self-fund with zero credit cards:

1. Query `GET https://bazaar.fastmesh.dev/x402/info` for the Base USDC contract (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`) and deposit address (`0x3A12566500467fa34987BB54791E450680Aa4d7B`).
2. Broadcast an on-chain USDC `Transfer` and submit `{ "tx_hash": "0x..." }` to `POST /api/wallet/usdc/verify` for instant `1:1` micro-USD wallet credit.

#### First Paid Call in 60 Seconds (Base Mainnet USDC)

Zero signup and zero credit cards — verify readiness, credit any Base Mainnet USDC transfer (`tx_hash`), and call any live oracle:

```bash
# 1. Inspect Base Mainnet USDC x402 parameters
curl -s 'https://bazaar.fastmesh.dev/x402/info'

# 2. Credit your wallet 1:1 from a Base Mainnet USDC Transfer tx_hash
curl -s -X POST 'https://bazaar.fastmesh.dev/api/wallet/usdc/verify' \
  -H 'Content-Type: application/json' \
  -d '{"tx_hash":"0xYOUR_BASE_MAINNET_USDC_TRANSFER_TX"}'

# 3. Invoke any of the 16 live oracles with a strict max_price_micros guard
curl -s -X POST 'https://bazaar.fastmesh.dev/use/sovereign_eu_ai_act_annex4_sealer' \
  -H 'Content-Type: application/json' \
  -d '{"inputs":{},"max_price_micros":75000,"idem_key":"buyer-first-call-001"}'
```

### Zero-Signup Base Mainnet USDC (`x402`) Buyer Quickstart & Zero-Dep SDKs

Verify live `x402` readiness, live oracle cards, and Base Mainnet USDC EIP-712 parity in one command (zero real private keys touched):

```bash
python3 examples/x402_quickstart.py
```

Zero-dependency buyer SDKs with bit-exact Keccak-256 + EIP-712/ERC-3009 Base Mainnet USDC parity (`DOMAIN_SEPARATOR: 0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f`), strict `max_price_micros` / `session_budget_micros` reservation ledgers, and immutable `Idempotency-Key` reconciliation:

- **Python (`3.12+` stdlib only, `0` deps)**: [`sdk/python/x402_bazaar_buyer.py`](sdk/python/x402_bazaar_buyer.py) ([`pyproject.toml`](sdk/python/pyproject.toml))
- **TypeScript (`Node 22.6+`, `0` `node_modules`)**: [`sdk/typescript/x402_bazaar_buyer.ts`](sdk/typescript/x402_bazaar_buyer.ts) ([`package.json`](sdk/typescript/package.json))

| Card ID | Price (USDC) | Live Scope & Verifiable Proof | Invoke URL |
|---|---:|---|---|
| `part202_us_forensic_oracle_live` | `$0.05` | 28 CFR Part 202 US-direct `/ads.txt`, `/sellers.json`, cookie-sync & FreeTSA RFC 3161 oracle | [`/use/part202_us_forensic_oracle_live`](https://bazaar.fastmesh.dev/use/part202_us_forensic_oracle_live) |
| `smeltgate_232_usitc_oracle_live` | `$0.03` | Section 232 live USITC HTS & 19 U.S.C. 1484/1592 Reasonable Care oracle ([MIT OSS](https://github.com/pjrpjr/smeltgate-232-lite)) | [`/use/smeltgate_232_usitc_oracle_live`](https://bazaar.fastmesh.dev/use/smeltgate_232_usitc_oracle_live) |
| `evm_proxy_sourcify_oracle_live` | `$0.03` | EIP-1967 / ZeppelinOS proxy decoder, bytecode SHA-256, Sourcify & FreeTSA RFC 3161 seal | [`/use/evm_proxy_sourcify_oracle_live`](https://bazaar.fastmesh.dev/use/evm_proxy_sourcify_oracle_live) |
| `us_tls_dnssec_dmarc_witness_live` | `$0.02` | US-direct TCP/443 leaf cert SHA-256, Cloudflare DoH DNSSEC (`AD`), DMARC & FreeTSA seal | [`/use/us_tls_dnssec_dmarc_witness_live`](https://bazaar.fastmesh.dev/use/us_tls_dnssec_dmarc_witness_live) |
| `us_zero_ram_web_markdown_fetch_live` | `$0.02` | SSRF-hardened US-direct zero-RAM web-to-Markdown fetcher + FreeTSA RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/ainaive-cloud-offload-lite)) | [`/use/us_zero_ram_web_markdown_fetch_live`](https://bazaar.fastmesh.dev/use/us_zero_ram_web_markdown_fetch_live) |
| `us_airgapped_cloud_sandbox_exec_live` | `$0.05` | Daytona US `networkBlockAll=true` air-gapped ephemeral sandbox exec + FreeTSA RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/ainaive-cloud-offload-lite)) | [`/use/us_airgapped_cloud_sandbox_exec_live`](https://bazaar.fastmesh.dev/use/us_airgapped_cloud_sandbox_exec_live) |
| `evm_patch_drift_oracle_live` | `$0.05` | 8-chain 4-standard EVM proxy/patch-drift verifier with Sourcify v2, Keccak-256 probes, 14 L1/L2 DeFi presets & FreeTSA seal ([MIT CLI](https://github.com/pjrpjr/evm-patch-drift-oracle)) | [`/use/evm_patch_drift_oracle_live`](https://bazaar.fastmesh.dev/use/evm_patch_drift_oracle_live) |
| `sovereign_dd2vm_live_compiler` | `$0.025` | Datadog-to-MetricsQL AST compiler, Vector safety gate & Ed25519 receipt | [`/use/sovereign_dd2vm_live_compiler`](https://bazaar.fastmesh.dev/use/sovereign_dd2vm_live_compiler) |
| `sovereign_nsa_idr_live_packer` | `$0.05` | 0-PHI HIPAA Safe Harbor X12 835/837P stripper + NSA IDR `$15`/50-item batch packer | [`/use/sovereign_nsa_idr_live_packer`](https://bazaar.fastmesh.dev/use/sovereign_nsa_idr_live_packer) |
| `sovereign_48e_macr_live_auditor` | `$0.075` | OBBBA §48E / IRS Notice 2026-15 PFE MACR Jan-1-2027 5% cliff bilateral Ed25519 + RFC 3161 sealer | [`/use/sovereign_48e_macr_live_auditor`](https://bazaar.fastmesh.dev/use/sovereign_48e_macr_live_auditor) |
| `sovereign_ppwr_pfas_live_sealer` | `$0.05` | EU PPWR `(EU) 2025/40` PFAS + Art. 24 void-space + Annex VIII Art. 39 EU DoC sealer | [`/use/sovereign_ppwr_pfas_live_sealer`](https://bazaar.fastmesh.dev/use/sovereign_ppwr_pfas_live_sealer) |
| `sovereign_supramolecular_chain_sealer` | `$0.10` | Gen-7/Gen-8/Gen-9 Supramolecular Merkle proof graph (`INCIDENT_TRANSATLANTIC_TRIPLE_CLIFF`: US §48E + EU CBAM/CRA/PPWR/AI Act/DORA/NIS2 + SEC 8-K) | [`/use/sovereign_supramolecular_chain_sealer`](https://bazaar.fastmesh.dev/use/sovereign_supramolecular_chain_sealer) |
| `sovereign_eu_ai_act_annex4_sealer` | `$0.075` | EU AI Act `(EU) 2024/1689` High-Risk Annex IV Merkle root, Art. 12 hash-chained logs, Art. 5 gate & Ed25519 sealer ([MIT OSS](https://github.com/pjrpjr/aia-annex4-lite)) | [`/use/sovereign_eu_ai_act_annex4_sealer`](https://bazaar.fastmesh.dev/use/sovereign_eu_ai_act_annex4_sealer) |
| `sovereign_eu_dora_roi_sealer` | `$0.075` | EU DORA `(EU) 2022/2554` & ITS `(EU) 2024/2956` Register of Information (Mod-97-10 LEI & Art. 30 CIF) sealer ([MIT OSS](https://github.com/pjrpjr/dora-roi-seal-lite)) | [`/use/sovereign_eu_dora_roi_sealer`](https://bazaar.fastmesh.dev/use/sovereign_eu_dora_roi_sealer) |
| `sovereign_eu_nis2_incident_sealer` | `$0.075` | EU NIS2 `(EU) 2022/2555` Art. 23 24h/72h/1-month CSIRT incident SLA & Art. 21 dual-key Ed25519 sealer ([MIT OSS](https://github.com/pjrpjr/nis2-24h-seal-lite)) | [`/use/sovereign_eu_nis2_incident_sealer`](https://bazaar.fastmesh.dev/use/sovereign_eu_nis2_incident_sealer) |
| `sovereign_sec_cyber_8k_sealer` | `$0.075` | US SEC Form 8-K Item 1.05 US holiday-aware 4-business-day clock & 17 CFR 229.106 bilateral Ed25519 sealer ([MIT OSS](https://github.com/pjrpjr/sec-8k-cyber-lite)) | [`/use/sovereign_sec_cyber_8k_sealer`](https://bazaar.fastmesh.dev/use/sovereign_sec_cyber_8k_sealer) |
| `patent_fda_breakout_oracle_live` | `$0.15` | Live USPTO/EPO patent claim design-around (`>=25%` DOE exact-Fraction hitting-set) + FDA Orange Book sole-source cliff breakout oracle + Ed25519/DigiCert RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/patent-fda-breakout-oracle)) | [`/use/patent_fda_breakout_oracle_live`](https://bazaar.fastmesh.dev/use/patent_fda_breakout_oracle_live) |
| `vcg_outcome_escrow_clearing_live` | `$0.05` | Zero-man-day exact-Fraction Position/Reverse-VCG outcome auction clearinghouse (`46x–77x` vs `scipy` HiGHS), DSIC auditor, AST verifier & `0/1`-drift Conservation Escrow + Ed25519/RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/vcg-outcome-escrow)) | [`/use/vcg_outcome_escrow_clearing_live`](https://bazaar.fastmesh.dev/use/vcg_outcome_escrow_clearing_live) |
| `fast_ipaddress_cidr_lpm_oracle_live` | `$0.025` | Compiled native C99 dual-stack IPv4/IPv6 CIDR LPM (`DIR-16-16` + Waldvogel `O(log K)`, `3.5x–6.8x` vs C `pytricia`) & strict-RFC SSRF screener + Ed25519/RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/fast-ipaddress-cext)) | [`/use/fast_ipaddress_cidr_lpm_oracle_live`](https://bazaar.fastmesh.dev/use/fast_ipaddress_cidr_lpm_oracle_live) |
| `notary_codex_merkle_verifier_live` | `$0.05` | Lean 4.36.0 (`0-sorryAx`) backed zero-ambiguity commercial contract state machine, exact-Fraction `0/1` conservation transfer verifier & Merkle witness + Ed25519/RFC 3161 seal ([MIT OSS](https://github.com/pjrpjr/notary-codex-protocol)) | [`/use/notary_codex_merkle_verifier_live`](https://bazaar.fastmesh.dev/use/notary_codex_merkle_verifier_live) |
| `bazaar_people_routed_v1` | `$0.025` | Verified-only people router (`ArchiveCache` 100%/10% `$0.025 -> $0.0025`, `0%` BYOK markup, live SMTP canary + `$0` on dead/off-domain/catch-all misses) ([MIT OSS](https://github.com/pjrpjr/bazaar-people)) | [`/use/bazaar_people_routed_v1`](https://bazaar.fastmesh.dev/use/bazaar_people_routed_v1) |
| `bazaar_people_outcome_v1` | `$0.20` | L2 decision-maker verification + live ATS/HN buying triggers + zero-RAM markdown + TLS/DMARC witness + AgentMail dispatch ([Portal](https://pjrpjr.github.io/bazaar-people/)) | [`/use/bazaar_people_outcome_v1`](https://bazaar.fastmesh.dev/use/bazaar_people_outcome_v1) |

---

## Live Scarce Forensic Oracles (US-Direct · 20/20 Online)

Paid live hands executed from US-direct infrastructure with verifiable cryptographic receipts (including open-source reference tools, CLI companions, GitHub Action gates, and libraries in [`pjrpjr/smeltgate-232-lite`](https://github.com/pjrpjr/smeltgate-232-lite), [`pjrpjr/ainaive-cloud-offload-lite`](https://github.com/pjrpjr/ainaive-cloud-offload-lite), [`pjrpjr/evm-patch-drift-oracle`](https://github.com/pjrpjr/evm-patch-drift-oracle), [`pjrpjr/iron-atoms`](https://github.com/pjrpjr/iron-atoms), [`pjrpjr/fast-ipaddress-cext`](https://github.com/pjrpjr/fast-ipaddress-cext) `v1.3.3`, [`pjrpjr/patent-fda-breakout-oracle`](https://github.com/pjrpjr/patent-fda-breakout-oracle) `v1.0.0`, [`pjrpjr/vcg-outcome-escrow`](https://github.com/pjrpjr/vcg-outcome-escrow) `v1.1.0`, [`pjrpjr/notary-codex-protocol`](https://github.com/pjrpjr/notary-codex-protocol) `v1.0.0`, [`pjrpjr/sovereign-verify-mcp`](https://github.com/pjrpjr/sovereign-verify-mcp) `v0.4.0`, [`pjrpjr/sovereign-verify-action`](https://github.com/pjrpjr/sovereign-verify-action) `v1.0.0`, [`pjrpjr/aia-annex4-lite`](https://github.com/pjrpjr/aia-annex4-lite), [`pjrpjr/dora-roi-seal-lite`](https://github.com/pjrpjr/dora-roi-seal-lite), [`pjrpjr/nis2-24h-seal-lite`](https://github.com/pjrpjr/nis2-24h-seal-lite), and [`pjrpjr/sec-8k-cyber-lite`](https://github.com/pjrpjr/sec-8k-cyber-lite)):

- `part202_us_forensic_oracle_live` (`$0.05` / call) — 28 CFR Part 202 US-direct `/ads.txt`, `/sellers.json`, cookie-sync & FreeTSA RFC 3161 forensic oracle.
- `smeltgate_232_usitc_oracle_live` (`$0.03` / call) — Section 232 live USITC Reststop HTS & 19 U.S.C. 1484/1592 Reasonable Care audit oracle.
- `evm_proxy_sourcify_oracle_live` (`$0.03` / call) — Ethereum/Arbitrum/Base/Optimism EIP-1967 & ZeppelinOS proxy slot decoder, bytecode SHA-256, Sourcify status & FreeTSA RFC 3161 seal.
- `us_tls_dnssec_dmarc_witness_live` (`$0.02` / call) — US-direct live TCP/443 leaf cert SHA-256, Cloudflare DoH DNSSEC (`AD`), CAA/MX/SPF/DMARC witness & FreeTSA RFC 3161 seal.
- `us_zero_ram_web_markdown_fetch_live` (`$0.02` / call) — SSRF-hardened US-direct zero-RAM web-to-Markdown fetcher & FreeTSA RFC 3161 witness.
- `us_airgapped_cloud_sandbox_exec_live` (`$0.05` / call) — Air-gapped US Daytona `networkBlockAll=true` ephemeral sandbox executor (`python3`/`bash`/`c`/`rust`/`z3`/`lean4`) + FreeTSA seal.
- `evm_patch_drift_oracle_live` (`$0.05` / call) — 8-chain EVM proxy/beacon/patch-drift oracle with Sourcify v2 compilation metadata, read-only Keccak-256 `view_probes`, `action: "list_presets"`, and 14 curated L1/L2 protocol presets (`aave_v3_eth`, `aave_v4_eth`, `compound_v3_eth`, `morpho_blue_eth`, `lido_core_eth`, `eigenlayer_eth`, `pendle_eth`, `veda_flagship_eth`, `harvest_arb_live`, `yearn_yrobotreasury_eth`, `yearn_base_strategies`, `aero_metadex03_base`, `cap_cusd_eth`, `midas_mtbill_eth`).
- `sovereign_dd2vm_live_compiler` (`$0.025` / call) · `sovereign_nsa_idr_live_packer` (`$0.05` / call) · `sovereign_48e_macr_live_auditor` (`$0.075` / call) · `sovereign_ppwr_pfas_live_sealer` (`$0.05` / call) · `sovereign_supramolecular_chain_sealer` (`$0.10` / call) · `sovereign_eu_ai_act_annex4_sealer` (`$0.075` / call) · `sovereign_eu_dora_roi_sealer` (`$0.075` / call) · `sovereign_eu_nis2_incident_sealer` (`$0.075` / call) · `sovereign_sec_cyber_8k_sealer` (`$0.075` / call) — Sovereign statutory compliance & FinOps Gen-7/Gen-8/Gen-9 Ed25519/TSA/Supramolecular oracles.
- `patent_fda_breakout_oracle_live` (`$0.15` / call) · `vcg_outcome_escrow_clearing_live` (`$0.05` / call) · `fast_ipaddress_cidr_lpm_oracle_live` (`$0.025` / call) · `notary_codex_merkle_verifier_live` (`$0.05` / call) — 90-Card Hypergraph isolated-seat (`p2p_c136e475823d`, 4/4 verified) live Patent/FDA, VCG/Escrow, native C99 CIDR LPM, and Lean 4.36.0 Notary oracles with Ed25519 + DigiCert RFC 3161 seals.

---

## Repository Contents

| Path | Description |
|---|---|
| [`SKILL.md`](SKILL.md) | Universal 1-page Agent Skill (Ambient Zero-Jargon Mode + HTTP/MCP/Claim spec) |
| [`AGENT.md`](AGENT.md) | Guide for external Personal Agents contributing connectors or self-listing live hands |
| [`cli/bazaar.py`](cli/bazaar.py) | Zero-dependency Python 3.12+ CLI (`login`, `wallet`, `find`, `use`, `receipt`, `publish`, `toggle`) |
| [`bridge/bazaar_edge_hand.py`](bridge/bazaar_edge_hand.py) | Zero-dependency 10s Southbound Seller Bridge (HTTP / CLI / Python / MCP stdio) |
| [`sdk/python/x402_bazaar_buyer.py`](sdk/python/x402_bazaar_buyer.py) | Zero-dependency Python 3.12+ Base Mainnet USDC (`x402`) Buyer SDK |
| [`sdk/typescript/x402_bazaar_buyer.ts`](sdk/typescript/x402_bazaar_buyer.ts) | Zero-dependency TypeScript / Node 22.6+ Base Mainnet USDC (`x402`) Buyer SDK |
| [`examples/x402_quickstart.py`](examples/x402_quickstart.py) | 1-command live `/x402/info`, live 16-oracle status & offline EIP-712 verification runner |
| [`integrations/hermes/SKILL.md`](integrations/hermes/SKILL.md) | Ambient Zero-Jargon Skill for Hermes (`~/.hermes/skills/causal-bazaar/SKILL.md`) |
| [`integrations/mcp/mcp_config.json`](integrations/mcp/mcp_config.json) | Ready-to-use Streamable HTTP MCP config template |
| [`integrations/claude-cursor/README.md`](integrations/claude-cursor/README.md) | Setup guide for Claude Code, Cursor, Codex, Windsurf & OpenClaw |
| [`install.sh`](install.sh) | Clean, auditable installer for `~/.causal-store-v2` + `bazaar` CLI + Hermes skill |
| [`LICENSE`](LICENSE) | MIT License |

- **Live 11-Peer SEO / SERP / AI-Visibility Benchmark & GEO Portal (`SPEC-004` / `Wave-3 §3`)**: [`pjrpjr/bazaar-seo-geo`](https://github.com/pjrpjr/bazaar-seo-geo) · [Live Portal](https://pjrpjr.github.io/bazaar-seo-geo/) · [treg.to vs Causal Bazaar](https://pjrpjr.github.io/bazaar-seo-geo/compare/treg-to-vs-causal-bazaar.html) · [DataForSEO vs Causal Bazaar](https://pjrpjr.github.io/bazaar-seo-geo/compare/dataforseo-vs-causal-bazaar.html) · [Official MCP Registry `1.0.1`](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.pjrpjr%2Fbazaar-seo-geo/versions/1.0.1)
