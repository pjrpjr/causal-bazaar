# RCP V4 Sovereign Control Plane CLI & Maintainer Rollout Handoff

Causal Bazaar RCP V4 introduces an unprivileged **Sovereign Control Plane Hub (`:8832`)** and a standalone bilingual **Next.js Control Plane & 124k Storefront UI (`web/`)** outside the frozen 763-LOC four-table kernel (`store_v2/`).

---

## 1. Control Plane Architecture & Security Invariants

1. **Zero Kernel Intrusion**: The welded 4-table ledger (`cards`, `keys`, `hands`, `runs`) remains untouched (`kernel_sha256 == c80396ab05d741b6bb5c49e167d4cd703170c8b533effd088325b10c71aa5f8d`).
2. **Strict Human-vs-Agent Sovereignty Boundary**:
   - Agent API keys (`Authorization: Bearer ...`) can inspect visible tools (`GET /api/v1/tools/visible`), execute allowed actions (`POST /api/v1/execute`), and poll an existing `approval_id`.
   - Agent API keys are physically rejected with `HTTP 403 human_session_required` on policy updates, mandate creation/revocation, identity provisioning, mobile channel registration, and approval resolution (`approve` / `deny`).
3. **Server-Side Policy + Nevermined-Style Mandates**:
   - Actions resolve against `allow` / `ask` / `deny` rules (auto-seeding the 6 Owner Authorization Charter Red Lines). `deny` actions are fail-closed and omitted from `/api/v1/tools/visible`.
   - Scoped Mandates (`mnd_*`) enforce hard limits on `spending_limit_micros`, `duration_secs`, `max_transactions`, and `allowed_scopes` (returning `HTTP 402 mandate_exceeded` on breach).
4. **HTTP 202 Pause-on-Wait Approval Flow**:
   - Triggering an `ask` rule (or exceeding `max_auto_micros`) pauses the identity's attached PPIO Firecracker sandbox (`$0/s` compute billing while waiting), dispatches HMAC-signed interactive cards to **Feishu / WeCom / Telegram / HMAC Webhook**, and returns `HTTP 202 awaiting_approval`.
   - Human approval atomically verifies the Mandate, resumes the sandbox, executes through explicit supplier adapters (`ppio_firecracker_e2b`, `kongfubear_multichannel`, `aliyun_sms`, `resend`, `wechat_direct`, `alipay_direct`), and logs an append-only event protected by SQLite `BEFORE UPDATE / DELETE` triggers.
5. **Compliance & Privacy Commitments**:
   - Strictly `settlement_mode == "single_shopkeeper"` (no third-party escrow payouts or unlicensed clearing; seller earnings sweep solely into platform compute credits).
   - Zero customer inputs, tool outputs, snapshots, or approval logs sold or licensed for third-party model training.

---

## 2. Standalone CLI Commands (`cli/bazaar.py`)

In production behind Nginx (`{STORE_URL}`), human sovereignty routes authenticate with `--cookie-session "$BAZAAR_COOKIE_SESSION"` (`Cookie: cb_sess=...`). `--human-session "$BAZAAR_HUMAN_SESSION"` (`X-Bazaar-Human-Session`) is restricted to **loopback-only dev mode** (`http://127.0.0.1:8832` with `--dev-human-token`) and is stripped by Nginx on public ingress. CN payment webhooks (`/api/wallet/cn/{wechat,alipay}/notify`) fail closed (`HTTP 503 cn_pay_webhook_not_configured`) until `BAZAAR_CN_PAY_WEBHOOK_SECRET` is configured.

```bash
# Inspect Control Plane health, metrics, templates, or human-owned policies/identities
python3 cli/bazaar.py control health --control-url https://store-v2.206.189.67.53.sslip.io
python3 cli/bazaar.py control policies --control-url https://store-v2.206.189.67.53.sslip.io --cookie-session "$BAZAAR_COOKIE_SESSION"

# Execute an action (returns exit code 0 for both HTTP 200 and HTTP 202 awaiting_approval)
python3 cli/bazaar.py execute card.issue \
  --control-url https://store-v2.206.189.67.53.sslip.io \
  --identity-id idn_example \
  --mandate-id mnd_example \
  --payload-json '{"channel":"kongfubear","limit_micros":8000000}'

# Poll one approval ID (agent or human) or list pending queue (human session)
python3 cli/bazaar.py approvals --approval-id apr_example --control-url https://store-v2.206.189.67.53.sslip.io
python3 cli/bazaar.py approvals --status awaiting_approval --cookie-session "$BAZAAR_COOKIE_SESSION"

# Human-only resolution (strictly never sends Agent Bearer token; use --human-session only on local loopback dev hub)
python3 cli/bazaar.py approve apr_example --note "approved for cloud infra" --cookie-session "$BAZAAR_COOKIE_SESSION"
python3 cli/bazaar.py deny apr_example --note "rejected by owner" --cookie-session "$BAZAAR_COOKIE_SESSION"
```

---

## 3. 给 `causal-bazaar` / 底座守护者维护者的接管与推进清单（Maintainer Rollout Handoff）

Please audit, merge, deploy, and advance Stage 1 -> Stage 2 across the dual-repo PR stack in order:

1. **Merge Order across Both Repositories**:
   - **Wave 1 (Cache / Route Waterfall v2 / Replay Gate / CLI scan-upload)**: `pjrpjr/reality-os-network#37`, `pjrpjr/reality-os-network#38`, `pjrpjr/causal-bazaar#2`.
   - **RCP V4 Stage 1**:
     - `pjrpjr/reality-os-network#39` (`feat/rcp-v4-identity-policy-approval-hub`: `:8832` Control Plane Hub + pure stdlib adapters + systemd/nginx + `test_control_plane_hub.py`).
     - `pjrpjr/reality-os-network#40` (`feat/rcp-v4-nextjs-control-plane-web`: isolated bilingual Next.js 8-page frontend in `web/` + `.github/workflows/web.yml`).
     - This `pjrpjr/causal-bazaar` PR + companion `pjrpjr/reality-os-network` OSS sync PR (`bazaar execute/approvals/approve/deny/control` CLI + docs).
2. **Outer-Ring Deployment & Hot-Reload (Zero Kernel Touch)**:
   - Verify `kernel_sha256 == c80396ab05d741b6bb5c49e167d4cd703170c8b533effd088325b10c71aa5f8d` before and after deploy.
   - Install & start `causal-store-v2/deploy/causal-stall-control-plane.service` (`:8832`), apply `apply_thread_limits.sh`, and reload `nginx-store-v2.conf` (`/api/v1/` and `/api/wallet/cn/` routes).
   - Build and deploy `web/` behind the formal domain / dual-line CDN (`CONTROL_PLANE_UPSTREAM=http://127.0.0.1:8832`).
3. **Stage 2 -> Stage 4 Maintainer Next Actions**:
   - Swap simulation fallbacks in `control_plane_adapters.py` to live enterprise credentials once provided by the owner (`PPIO_API_KEY`, KongFu Bear virtual card credentials, approved Aliyun/Tencent SMS sign & templates, WeChat Pay / Alipay merchant secrets, Feishu/WeCom/Telegram approval bot secrets).
   - Run full R3 (self-bootstrap) -> R1 (cross-border solo founder) -> R2 (social + real-phone matrix) dogfooding loops and extend `outer_replay_gate.py` over `:8832` policy/Mandate/HTTP 202 traces.
