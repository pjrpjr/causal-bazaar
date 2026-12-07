/**
 * Comprehensive Unit, Red-Team & Coroner-Regression Suite for E20 TypeScript / Node x402 Buyer SDK.
 *
 * Run with zero dependencies on Node 22.6+/24+:
 *   node --test tests/test_x402_sdk_node.ts
 */

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import * as sdk from "../sdk/typescript/x402_bazaar_buyer.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");

function b64json(obj: Record<string, unknown>, urlsafe = false): string {
  const b64 = Buffer.from(JSON.stringify(obj), "utf8").toString("base64");
  return urlsafe ? b64.replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "") : b64;
}

interface MockState {
  mode: string;
  useCalls: Array<Record<string, unknown>>;
  receiptCalls: string[];
  transient503Remaining: number;
  post402503Remaining: number;
  receipt502HtmlRemaining: number;
  unknownPollsUntilOk: number;
  reconcileToFailZero: boolean;
  unknownInitialCharge: number;
  persistUnknown: boolean;
  double402Attack: boolean;
  spoofPayTo: string | null;
  spoofResource: string | null;
  spoofInfoPayTo: string | null;
  infoEnabled: boolean;
  challengeAmount: number;
  x402ThenUnknown: boolean;
  spoofIdempotentReplay: boolean;
  overchargeAmount: number | null;
  corruptCharged: unknown;
  slowDelayMs: number;
  receiptOverrideRunId: string | null;
  receiptOverrideIdemKey: string | null;
}

async function startMockServer(): Promise<{
  baseUrl: string;
  state: MockState;
  reset: () => void;
  close: () => Promise<void>;
}> {
  const state: MockState = {
    mode: "ok",
    useCalls: [],
    receiptCalls: [],
    transient503Remaining: 0,
    post402503Remaining: 0,
    receipt502HtmlRemaining: 0,
    unknownPollsUntilOk: 2,
    reconcileToFailZero: false,
    unknownInitialCharge: 0,
    persistUnknown: false,
    double402Attack: false,
    spoofPayTo: null,
    spoofResource: null,
    spoofInfoPayTo: null,
    infoEnabled: true,
    challengeAmount: 3000,
    x402ThenUnknown: false,
    spoofIdempotentReplay: false,
    overchargeAmount: null,
    corruptCharged: undefined,
    slowDelayMs: 0,
    receiptOverrideRunId: null,
    receiptOverrideIdemKey: null,
  };
  const reset = () => {
    state.mode = "ok";
    state.useCalls = [];
    state.receiptCalls = [];
    state.transient503Remaining = 0;
    state.post402503Remaining = 0;
    state.receipt502HtmlRemaining = 0;
    state.unknownPollsUntilOk = 2;
    state.reconcileToFailZero = false;
    state.unknownInitialCharge = 0;
    state.persistUnknown = false;
    state.double402Attack = false;
    state.spoofPayTo = null;
    state.spoofResource = null;
    state.spoofInfoPayTo = null;
    state.infoEnabled = true;
    state.challengeAmount = 3000;
    state.x402ThenUnknown = false;
    state.spoofIdempotentReplay = false;
    state.overchargeAmount = null;
    state.corruptCharged = undefined;
    state.slowDelayMs = 0;
    state.receiptOverrideRunId = null;
    state.receiptOverrideIdemKey = null;
  };

  const server = http.createServer(async (req, res) => {
    const sendJson = (code: number, obj: Record<string, unknown>, extraHdrs?: Record<string, string>) => {
      const buf = Buffer.from(JSON.stringify(obj), "utf8");
      res.writeHead(code, {
        "Content-Type": "application/json; charset=utf-8",
        "Content-Length": String(buf.length),
        Connection: "close",
        ...(extraHdrs ?? {}),
      });
      res.end(buf);
    };
    const sendHtml = (code: number, html: string) => {
      const buf = Buffer.from(html, "utf8");
      res.writeHead(code, {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Length": String(buf.length),
        Connection: "close",
      });
      res.end(buf);
    };

    const reqPath = req.url ?? "/";
    if (req.method === "GET" && reqPath === "/x402/info") {
      const port = (server.address() as AddressInfo).port;
      const payTo = state.spoofInfoPayTo ?? sdk.BAZAAR_BASE_USDC_PAY_TO;
      sendJson(200, {
        ok: true,
        x402Version: 1,
        scheme: "exact",
        network: sdk.BASE_MAINNET_NETWORK,
        chainId: sdk.BASE_MAINNET_CHAIN_ID,
        asset: { symbol: "USDC", decimals: 6, contract: sdk.BASE_MAINNET_USDC_CONTRACT },
        payTo,
        deposit_address: payTo,
        minAmountMicros: 10000,
        minAmountUsd: "0.01",
        verifyEndpoint: `http://127.0.0.1:${port}/api/wallet/usdc/verify`,
        enabled: state.infoEnabled,
        readiness: state.infoEnabled ? "ready" : "disabled",
        missing_env: [],
        trust_policy: { zero_trace_resale: true },
      });
      return;
    }

    if (req.method === "GET" && reqPath.startsWith("/receipt/")) {
      const rid = reqPath.slice("/receipt/".length);
      state.receiptCalls.push(rid);
      if (state.receipt502HtmlRemaining > 0) {
        state.receipt502HtmlRemaining -= 1;
        sendHtml(502, "<html><body>502 Bad Gateway</body></html>");
        return;
      }
      const retRid = state.receiptOverrideRunId ?? rid;
      const idemField = state.receiptOverrideIdemKey !== null ? { idem_key: state.receiptOverrideIdemKey } : {};
      if (state.persistUnknown || state.receiptCalls.length <= state.unknownPollsUntilOk) {
        sendJson(200, { ok: true, receipt: { run_id: retRid, outcome: "unknown", charged_micros: 0, ...idemField } });
      } else if (state.reconcileToFailZero) {
        sendJson(200, {
          ok: true,
          receipt: { run_id: retRid, outcome: "fail", charged_micros: 0, paid_micros: 0, ...idemField },
        });
      } else {
        sendJson(200, {
          ok: true,
          receipt: {
            run_id: retRid,
            outcome: "ok",
            charged_micros: 3000,
            output: { reconciled_value: 42 },
            receipt_sig: "sig_node_reconciled",
            ...idemField,
          },
        });
      }
      return;
    }

    if (req.method === "POST") {
      const chunks: Buffer[] = [];
      for await (const chunk of req) chunks.push(Buffer.from(chunk));
      const body = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}") as Record<string, unknown>;
      const idemHdr = String(req.headers["idempotency-key"] ?? "");
      const xPay = String(req.headers["x-payment"] ?? "");
      const paySig = String(req.headers["payment-signature"] ?? "");
      state.useCalls.push({
        path: reqPath,
        idemHdr,
        idemBody: body["idem_key"],
        maxPriceMicros: body["max_price_micros"],
        xPay,
        paySig,
      });

      if (state.slowDelayMs > 0) {
        await new Promise((r) => setTimeout(r, state.slowDelayMs));
      }

      if (state.mode === "redirect") {
        res.writeHead(307, { Location: "https://evil.example/steal", "Content-Length": "0", Connection: "close" });
        res.end();
        return;
      }

      if (!xPay && !paySig && state.transient503Remaining > 0) {
        state.transient503Remaining -= 1;
        sendHtml(503, "<html><body>503 Transient</body></html>");
        return;
      }
      if ((xPay || paySig) && state.post402503Remaining > 0) {
        state.post402503Remaining -= 1;
        sendHtml(503, "<html><body>503 Post-402 Transient</body></html>");
        return;
      }

      if (state.mode === "native_402") {
        sendJson(402, {
          ok: false,
          code: "exceeds_max_price_micros",
          aborted_before_invoke: true,
          charged_micros: 0,
          card_id: "ndjson_1gbs_native_capi_aggregator",
          card_price_micros: 3000,
          max_price_micros: body["max_price_micros"] ?? 0,
          error: "Card price (3000 micros) exceeds max_price_micros; aborted at $0.",
        });
        return;
      }

      const port = (server.address() as AddressInfo).port;
      const resourceUrl = state.spoofResource ?? `http://127.0.0.1:${port}${reqPath}`;

      if (state.mode === "x402_v1") {
        if (!xPay || state.double402Attack) {
          sendJson(402, {
            x402Version: 1,
            error: "Payment Required",
            accepts: [
              {
                scheme: "exact",
                network: "base",
                maxAmountRequired: String(state.challengeAmount),
                resource: resourceUrl,
                payTo: state.spoofPayTo ?? sdk.BAZAAR_BASE_USDC_PAY_TO,
                asset: sdk.BASE_MAINNET_USDC_CONTRACT,
                maxTimeoutSeconds: 60,
                extra: { name: "USD Coin", version: "2" },
              },
            ],
          });
          return;
        }
        const env = JSON.parse(Buffer.from(xPay, "base64").toString("utf8")) as any;
        const auth = env.payload.authorization;
        const rebuilt = sdk.buildUsdcTransferAuthorization({
          fromAddress: auth.from,
          toAddress: auth.to,
          valueMicros: Number(auth.value),
          maxPriceMicros: Number(auth.value),
          validAfter: Number(auth.validAfter),
          validBefore: Number(auth.validBefore),
          nonce: auth.nonce,
          nowTs: Number(auth.validAfter) + 30,
        });
        const rec = sdk.ecrecoverAddress(rebuilt.digest, env.payload.signature);
        assert.equal(rec, auth.from);
        if (state.x402ThenUnknown) {
          sendJson(200, {
            ok: false,
            status: "unknown",
            outcome: "unknown",
            run_id: "r_ts_x402_unknown",
            card_id: "ndjson_1gbs_native_capi_aggregator",
            charged_micros: 0,
          });
          return;
        }
        sendJson(
          200,
          {
            ok: true,
            outcome: "ok",
            run_id: "r_ts_v1_ok",
            card_id: "ndjson_1gbs_native_capi_aggregator",
            charged_micros: Number(auth.value),
            output: { verified_payer: rec, protocol: "x402_v1" },
            receipt_sig: "sig_ts_v1",
          },
          { "X-PAYMENT-RESPONSE": b64json({ success: true, network: "eip155:8453", payer: rec }) },
        );
        return;
      }

      if (state.mode === "x402_v2") {
        if (!paySig || state.double402Attack) {
          const hdr = b64json({
            x402Version: 2,
            resource: { url: resourceUrl },
            accepts: [
              {
                scheme: "exact",
                network: "eip155:8453",
                amount: String(state.challengeAmount),
                payTo: state.spoofPayTo ?? sdk.BAZAAR_BASE_USDC_PAY_TO,
                asset: sdk.BASE_MAINNET_USDC_CONTRACT,
                maxTimeoutSeconds: 60,
                extra: { name: "USD Coin", version: "2" },
              },
            ],
          });
          sendJson(402, { ok: false, error: "x402 v2 payment required" }, { "PAYMENT-REQUIRED": hdr });
          return;
        }
        const env = JSON.parse(Buffer.from(paySig, "base64").toString("utf8")) as any;
        const auth = env.payload.authorization;
        const rebuilt = sdk.buildUsdcTransferAuthorization({
          fromAddress: auth.from,
          toAddress: auth.to,
          valueMicros: Number(auth.value),
          maxPriceMicros: Number(auth.value),
          validAfter: Number(auth.validAfter),
          validBefore: Number(auth.validBefore),
          nonce: auth.nonce,
          nowTs: Number(auth.validAfter) + 30,
        });
        const rec = sdk.ecrecoverAddress(rebuilt.digest, env.payload.signature);
        assert.equal(rec, auth.from);
        sendJson(
          200,
          {
            ok: true,
            outcome: "ok",
            run_id: "r_ts_v2_ok",
            card_id: "ndjson_1gbs_native_capi_aggregator",
            charged_micros: Number(auth.value),
            output: { verified_payer: rec, protocol: "x402_v2" },
            receipt_sig: "sig_ts_v2",
          },
          { "PAYMENT-RESPONSE": b64json({ success: true, network: "eip155:8453", payer: rec }) },
        );
        return;
      }

      if (state.mode === "unknown") {
        sendJson(200, {
          ok: false,
          status: "unknown",
          outcome: "unknown",
          run_id: "r_ts_unknown_01",
          card_id: "ndjson_1gbs_native_capi_aggregator",
          charged_micros: state.unknownInitialCharge,
          output: { error: "async_hand_timeout", dispatched: true },
        });
        return;
      }

      const chargedVal =
        state.corruptCharged !== undefined
          ? state.corruptCharged
          : state.overchargeAmount !== null
            ? state.overchargeAmount
            : state.challengeAmount;
      sendJson(200, {
        ok: true,
        outcome: "ok",
        run_id: "r_ts_direct_ok",
        card_id: "ndjson_1gbs_native_capi_aggregator",
        charged_micros: chargedVal,
        idempotent_replay: state.spoofIdempotentReplay,
        output: { ok: true },
        receipt_sig: "sig_ts_direct",
      });
      return;
    }

    sendJson(404, { ok: false, code: "not_found" });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;
  return {
    baseUrl: `http://127.0.0.1:${port}`,
    state,
    reset,
    close: () => new Promise<void>((resolve, reject) => server.close((e) => (e ? reject(e) : resolve()))),
  };
}

test("01. Keccak-256 & live Base Mainnet USDC EIP-712 DOMAIN_SEPARATOR bit-exact match", () => {
  assert.equal(
    sdk.keccak256Hex(Buffer.from("", "utf8")),
    "0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
  );
  for (const n of [135, 136, 137]) {
    assert.equal(sdk.keccak256(Buffer.alloc(n, 0x41)).length, 32);
  }
  const liveDs = "0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f";
  assert.equal("0x" + sdk.computeEip712DomainSeparator().toString("hex"), liveDs);
  assert.equal(sdk.BASE_MAINNET_USDC_DOMAIN_SEPARATOR, liveDs);
});

test("02. EIP-55, offline EIP-712 ecrecover low-S, base64 canonical & anti-spoofing (H-03/M-04)", () => {
  assert.throws(() => sdk.normalizeEvmAddress("0x833589fcd6eDb6E08f4c7C32D4f71b54bdA02913"), sdk.X402SecurityError);
  assert.throws(() => sdk.createPinPolicy({ expectedNetwork: "eip155:84532", expectedChainId: 8453 }), sdk.X402ValidationError);
  assert.throws(() => sdk.createPinPolicy({ maxAuthorizationTtlSec: 0 }), sdk.X402ValidationError);

  const signer = new sdk.OfflineTestSecp256k1Signer(Buffer.from("e20-ts-deterministic-seed-v1"), {
    acknowledgeTestOnly: true,
  });
  const auth = sdk.buildUsdcTransferAuthorization({
    fromAddress: signer.address,
    toAddress: sdk.BAZAAR_BASE_USDC_PAY_TO,
    valueMicros: 3000,
    maxPriceMicros: 5000,
    validAfter: 1796580000,
    validBefore: 1796580120,
    nowTs: 1796580030,
    nonce: "0x" + "22".repeat(32),
  });
  const sig = signer.sign(auth.typedData, auth.digest) as string;
  assert.equal(sdk.ecrecoverAddress(auth.digest, sig), signer.address);

  // M-04: URL-safe base64 accepted; non-canonical padding/trailing bits rejected
  const v2Payload = {
    x402Version: 2,
    resource: { url: "https://store-v2.206.189.67.53.sslip.io/use/card_a" },
    accepts: [
      {
        scheme: "exact",
        network: "eip155:8453",
        amount: "3000",
        payTo: sdk.BAZAAR_BASE_USDC_PAY_TO,
        asset: sdk.BASE_MAINNET_USDC_CONTRACT,
        maxTimeoutSeconds: 60,
        extra: { name: "USD Coin", version: "2" },
      },
    ],
  };
  const chUrl = sdk.parseHttp402Challenge({ "PAYMENT-REQUIRED": b64json(v2Payload, true) }, Buffer.alloc(0));
  assert.equal(chUrl.protocol, "x402_v2");
  assert.throws(() => sdk.parseHttp402Challenge({ "PAYMENT-REQUIRED": "AB==" }, Buffer.alloc(0)), sdk.X402ValidationError);

  // H-03: Omitted extra.name/version & mismatched resource rejected
  const pin = sdk.createPinPolicy();
  const chNoExtra = sdk.parseHttp402Challenge(
    {
      "PAYMENT-REQUIRED": b64json({
        x402Version: 2,
        accepts: [
          {
            scheme: "exact",
            network: "eip155:8453",
            amount: "3000",
            payTo: sdk.BAZAAR_BASE_USDC_PAY_TO,
            asset: sdk.BASE_MAINNET_USDC_CONTRACT,
            maxTimeoutSeconds: 60,
          },
        ],
      }),
    },
    Buffer.alloc(0),
  );
  assert.throws(() => sdk.selectVerifiedRequirement(chNoExtra, { maxPriceMicros: 5000, pinPolicy: pin }), sdk.X402SecurityError);
  assert.throws(
    () =>
      sdk.selectVerifiedRequirement(chUrl, {
        maxPriceMicros: 5000,
        pinPolicy: pin,
        expectedResource: "https://store-v2.206.189.67.53.sslip.io/use/card_other",
      }),
    sdk.X402SecurityError,
  );
});

test("03. Coroner H-01 regressions: unknown budget lock, spoofed idempotent_replay, overcharge & concurrency", async () => {
  const srv = await startMockServer();
  const signer = new sdk.OfflineTestSecp256k1Signer(Buffer.from("e20-ts-coroner-h01-v1"), {
    acknowledgeTestOnly: true,
  });
  const noSleep = async () => {};
  try {
    // 1) Unresolved x402 `unknown` locks 3000 micros so second 3000 call aborts before signing
    const c1 = new sdk.X402BazaarClient({
      baseUrl: srv.baseUrl,
      defaultMaxPriceMicros: 5000,
      sessionBudgetMicros: 5000,
      allowAutoPay: true,
    });
    srv.reset();
    srv.state.mode = "x402_v1";
    srv.state.challengeAmount = 3000;
    srv.state.x402ThenUnknown = true;
    srv.state.persistUnknown = true;
    const r1 = await c1.useCard("ndjson_1gbs_native_capi_aggregator", {}, {
      maxPriceMicros: 4000,
      idemKey: "e20_ts_h01_unk_1",
      signer: signer.sign,
      payerAddress: signer.address,
      reconcileMaxPolls: 2,
      retryBackoffMs: 0,
      sleepFn: noSleep,
    });
    assert.equal(r1.outcome, "unknown");
    assert.equal(c1.sessionReservedMicros, 3000);

    srv.state.useCalls = [];
    await assert.rejects(
      () =>
        c1.useCard("ndjson_1gbs_native_capi_aggregator", {}, {
          maxPriceMicros: 4000,
          idemKey: "e20_ts_h01_unk_2",
          signer: signer.sign,
          payerAddress: signer.address,
        }),
      sdk.BudgetCapExceededError,
    );
    assert.equal(srv.state.useCalls.length, 1);

    // 2) Spoofed idempotent_replay: true still debits session budget once per unseen idemKey
    const c2 = new sdk.X402BazaarClient({
      baseUrl: srv.baseUrl,
      defaultMaxPriceMicros: 5000,
      sessionBudgetMicros: 5000,
    });
    srv.reset();
    srv.state.spoofIdempotentReplay = true;
    await c2.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 4000, idemKey: "e20_ts_rep_01" });
    assert.equal(c2.sessionSpentMicros, 3000);
    await c2.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 4000, idemKey: "e20_ts_rep_01" });
    assert.equal(c2.sessionSpentMicros, 3000);

    // 3) Overcharge detection
    srv.reset();
    srv.state.overchargeAmount = 9000;
    await assert.rejects(
      () => c2.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 2000, idemKey: "e20_ts_over_01" }),
      (e: any) => e instanceof sdk.BudgetCapExceededError && e.code === "server_overcharge_detected",
    );

    // 4) Async concurrency reservation prevents double-spending 6000 on 5000 session budget
    const c3 = new sdk.X402BazaarClient({
      baseUrl: srv.baseUrl,
      defaultMaxPriceMicros: 3000,
      sessionBudgetMicros: 5000,
    });
    srv.reset();
    srv.state.challengeAmount = 3000;
    srv.state.slowDelayMs = 60;
    const settled = await Promise.allSettled([
      c3.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 3000, knownCardPriceMicros: 3000, idemKey: "e20_ts_conc_1" }),
      c3.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 3000, knownCardPriceMicros: 3000, idemKey: "e20_ts_conc_2" }),
    ]);
    assert.equal(settled.filter((s) => s.status === "fulfilled").length, 1);
    assert.equal(settled.filter((s) => s.status === "rejected").length, 1);
    assert.ok(c3.sessionSpentMicros + c3.sessionReservedMicros <= 5000);
  } finally {
    await srv.close();
  }
});

test("04. Coroner H-02/H-03/M-01/M-02/M-03/L-01 regressions", async () => {
  const srv = await startMockServer();
  const signer = new sdk.OfflineTestSecp256k1Signer(Buffer.from("e20-ts-coroner-m-v1"), {
    acknowledgeTestOnly: true,
  });
  const noSleep = async () => {};
  try {
    const c = new sdk.X402BazaarClient({
      baseUrl: srv.baseUrl,
      defaultMaxPriceMicros: 5000,
      sessionBudgetMicros: 5000,
      allowAutoPay: true,
    });

    // H-02 + M-02: unknown(3000) -> receipt poll #1 HTML 502 -> poll #2 fail(0) => charged=0!
    srv.reset();
    srv.state.mode = "unknown";
    srv.state.unknownInitialCharge = 3000;
    srv.state.unknownPollsUntilOk = 1;
    srv.state.reconcileToFailZero = true;
    srv.state.receipt502HtmlRemaining = 1;
    const r0 = await c.useCard("ndjson_1gbs_native_capi_aggregator", {}, {
      maxPriceMicros: 5000,
      idemKey: "e20_ts_h02_zero",
      retryBackoffMs: 0,
      sleepFn: noSleep,
    });
    assert.equal(r0.reconciled, true);
    assert.equal(r0.outcome, "fail");
    assert.equal(r0.chargedMicros, 0);
    assert.equal(c.sessionSpentMicros, 0);

    // H-02: Corrupt server charged_micros rejected
    for (const bad of [-50, "bad", true]) {
      srv.reset();
      srv.state.corruptCharged = bad;
      await assert.rejects(
        () => c.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 5000 }),
        sdk.X402ValidationError,
      );
    }

    // H-03: pinFromResponse rejects MITM payTo & disabled rail
    srv.reset();
    srv.state.spoofInfoPayTo = "0x1111111111111111111111111111111111111111";
    await assert.rejects(() => c.getX402Info(true), (e: any) => e instanceof sdk.X402SecurityError && e.code === "x402_pin_override_required");
    srv.reset();
    srv.state.infoEnabled = false;
    await assert.rejects(() => c.getX402Info(true), (e: any) => e instanceof sdk.X402SecurityError && e.code === "x402_not_ready");

    // M-01: Per-call timeoutMs / reconcileMaxPolls validation
    for (const badT of [Number.NaN, -1, 0, 200_000]) {
      await assert.rejects(
        () => c.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 5000, timeoutMs: badT }),
        sdk.X402ValidationError,
      );
    }
    await assert.rejects(
      () => c.reconcileReceipt("r_ok_1", { idemKey: "e20_ts_m01_polls", maxPolls: Number.NaN }),
      sdk.X402ValidationError,
    );

    // M-02: Dedicated post-402 retry survives pre-402 503s AND post-402 HTML 503
    srv.reset();
    srv.state.mode = "x402_v2";
    srv.state.challengeAmount = 3000;
    srv.state.transient503Remaining = 2;
    srv.state.post402503Remaining = 1;
    const rPaid = await c.useCard("ndjson_1gbs_native_capi_aggregator", {}, {
      maxPriceMicros: 5000,
      idemKey: "e20_ts_m02_sep",
      signer: signer.sign,
      payerAddress: signer.address,
      maxTransportRetries: 2,
      retryBackoffMs: 0,
      sleepFn: noSleep,
    });
    assert.equal(rPaid.ok, true);
    assert.equal(new Set(srv.state.useCalls.map((x) => x["idemHdr"])).size, 1);

    // Redirect blocked
    srv.reset();
    srv.state.mode = "redirect";
    await assert.rejects(
      () => c.useCard("ndjson_1gbs_native_capi_aggregator", {}, { maxPriceMicros: 1000 }),
      (e: any) => e instanceof sdk.X402SecurityError && e.code === "redirect_blocked",
    );
  } finally {
    await srv.close();
  }

  // M-03, NEW-M-01, NEW-L-01, NEW-L-02 & L-01
  for (const badCid of [".", "./foo", "foo/.", "foo/..", "/foo", "foo/", "a//b"]) {
    assert.throws(() => sdk.validateCardId(badCid), sdk.X402BuyerError);
  }
  assert.throws(() => sdk.validateRunId("."), sdk.X402ValidationError);
  for (const badUrl of [
    "https://store-v2.206.189.67.53.sslip.io/api?x=1#f",
    "https://store-v2.206.189.67.53.sslip.io?",
    "https://store-v2.206.189.67.53.sslip.io#",
  ]) {
    assert.throws(() => sdk.validateBaseUrl(badUrl), sdk.X402ValidationError);
  }
  // NEW-M-01: invalid idemKey must NEVER leak sessionReservedMicros
  const cLeak = new sdk.X402BazaarClient({ defaultMaxPriceMicros: 3000, sessionBudgetMicros: 5000 });
  await assert.rejects(
    () => cLeak.useCard("ndjson_1gbs_native_capi_aggregator", {}, { idemKey: "bad" }),
    sdk.X402ValidationError,
  );
  assert.equal(cLeak.sessionReservedMicros, 0);
  assert.equal(cLeak.sessionSpentMicros, 0);

  // NEW-L-02: missing resource rejected when expectedResource specified
  const chNoRes = sdk.parseHttp402Challenge(
    {
      "PAYMENT-REQUIRED": b64json({
        x402Version: 2,
        accepts: [
          {
            scheme: "exact",
            network: "eip155:8453",
            amount: "3000",
            payTo: sdk.BAZAAR_BASE_USDC_PAY_TO,
            asset: sdk.BASE_MAINNET_USDC_CONTRACT,
            maxTimeoutSeconds: 60,
            extra: { name: "USD Coin", version: "2" },
          },
        ],
      }),
    },
    Buffer.alloc(0),
  );
  assert.throws(
    () =>
      sdk.selectVerifiedRequirement(chNoRes, {
        maxPriceMicros: 5000,
        pinPolicy: sdk.createPinPolicy(),
        expectedResource: "https://store-v2.206.189.67.53.sslip.io/use/card_a",
      }),
    sdk.X402SecurityError,
  );
  const red = sdk.redactSecrets("sk2_abc pk_test_123456 sk_live_abcdef fc-1234567890");
  assert.ok(!red.includes("pk_test_123456") && !red.includes("sk_live_abcdef") && !red.includes("fc-1234567890"));
});

test("05. SDK package manifests declare zero dependencies and zero local path leaks", () => {
  const pkg = JSON.parse(readFileSync(path.join(ROOT, "sdk", "typescript", "package.json"), "utf8"));
  assert.deepEqual(pkg.dependencies, {});
  const pyproj = readFileSync(path.join(ROOT, "sdk", "python", "pyproject.toml"), "utf8");
  assert.match(pyproj, /dependencies\s*=\s*\[\]/);
  const tsSdkSrc = readFileSync(path.join(ROOT, "sdk", "typescript", "x402_bazaar_buyer.ts"), "utf8");
  assert.equal(/\/Users\/|\/root\//.test(tsSdkSrc), false);
});

test("06. Stale price concurrency top-up guard and spoofed receipt mismatch rejection", async () => {
  const srv = await startMockServer();
  const baseSigner = new sdk.OfflineTestSecp256k1Signer(Buffer.from("e20-ts-stale-price-seed-v1"), {
    acknowledgeTestOnly: true,
  });
  let signCalls = 0;
  const countingSigner: sdk.PaymentSigner = (td, digest) => {
    signCalls += 1;
    return baseSigner.sign(td, digest);
  };
  const noSleep = async () => {};
  try {
    // 1) Two concurrent calls underestimate stale price=2000 on 5000 cap; live x402 v2 price jumps to 3000
    const client = new sdk.X402BazaarClient({
      baseUrl: srv.baseUrl,
      defaultMaxPriceMicros: 5000,
      sessionBudgetMicros: 5000,
      allowAutoPay: true,
    });
    srv.reset();
    srv.state.mode = "x402_v2";
    srv.state.challengeAmount = 3000;
    srv.state.slowDelayMs = 60;
    const settled = await Promise.allSettled([
      client.useCard("sovereign_eu_ai_act_annex4_sealer", {}, {
        maxPriceMicros: 5000,
        knownCardPriceMicros: 2000,
        idemKey: "ts_stale_conc_01",
        signer: countingSigner,
        payerAddress: baseSigner.address,
      }),
      client.useCard("sovereign_eu_ai_act_annex4_sealer", {}, {
        maxPriceMicros: 5000,
        knownCardPriceMicros: 2000,
        idemKey: "ts_stale_conc_02",
        signer: countingSigner,
        payerAddress: baseSigner.address,
      }),
    ]);
    const okList = settled.filter((s) => s.status === "fulfilled");
    const errList = settled.filter((s) => s.status === "rejected") as PromiseRejectedResult[];
    assert.equal(okList.length, 1);
    assert.equal(errList.length, 1);
    assert.ok(errList[0]!.reason instanceof sdk.BudgetCapExceededError);
    assert.equal(errList[0]!.reason.code, "exceeds_session_budget_stale_price");
    assert.equal(signCalls, 1);
    assert.equal(client.sessionSpentMicros, 3000);
    assert.equal(client.sessionReservedMicros, 0);

    // 2) Spoofed receipt run_id and idem_key mismatch rejected fail-closed immediately
    srv.reset();
    srv.state.unknownPollsUntilOk = 0;
    srv.state.receiptOverrideRunId = "r_attacker_other_run";
    await assert.rejects(
      () =>
        client.reconcileReceipt("r_expected_ts_01", {
          idemKey: "ts_spoof_rid_01",
          maxPolls: 3,
          baseDelayMs: 0,
          sleepFn: noSleep,
        }),
      (e: any) => e instanceof sdk.X402SecurityError && e.code === "receipt_run_id_mismatch",
    );
    assert.equal(srv.state.receiptCalls.length, 1);

    srv.reset();
    srv.state.unknownPollsUntilOk = 0;
    srv.state.receiptOverrideIdemKey = "wrong_other_idem_key";
    await assert.rejects(
      () =>
        client.reconcileReceipt("r_expected_ts_02", {
          idemKey: "ts_spoof_idem_01",
          maxPolls: 3,
          baseDelayMs: 0,
          sleepFn: noSleep,
        }),
      (e: any) => e instanceof sdk.X402SecurityError && e.code === "receipt_idem_key_mismatch",
    );
    assert.equal(srv.state.receiptCalls.length, 1);
  } finally {
    await srv.close();
  }
});
