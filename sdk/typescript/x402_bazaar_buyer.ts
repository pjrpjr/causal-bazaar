/**
 * Zero-Dependency TypeScript / Node x402 Paid-Card Buyer SDK for Causal Bazaar (store-v2).
 *
 * Security & Protocol Guarantees:
 *  - Zero third-party runtime dependencies (Node.js 22.6+/24+ built-ins only: `node:crypto` + native `fetch`).
 *  - Uses erasable TypeScript syntax so Node v24 executes `.ts` directly with zero build/node_modules,
 *    and passes `tsc --strict --noEmit` with `allowImportingTsExtensions: true`.
 *  - Never reads real private keys from disk or env; uses an explicit injected `PaymentSigner` callback.
 *  - Pure-BigInt Ethereum Keccak-256 (0x01 padding) + EIP-712 `TransferWithAuthorization` builder
 *    verified bit-exact against live Base Mainnet USDC (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`,
 *    `DOMAIN_SEPARATOR = 0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f`).
 *  - Hard `maxPriceMicros` & synchronous pre-`await` `sessionBudgetMicros` reservation ledger
 *    enforced fail-closed across pre-flight, request body, HTTP 402 quote check, unresolved
 *    `unknown` lock-in, anti-spoofed `idempotent_replay`, and post-charge overcharge audit.
 *  - Immutable `Idempotency-Key` across transport/402 retries; `unknown` outcomes NEVER
 *    re-invoke `POST /use/{card_id}` and instead reconcile via `GET /receipt/{run_id}`.
 *  - Anti-spoofing pinning, `redirect: "manual"`, HTTPS enforcement for remote hosts,
 *    prototype-safe JSON parsing, canonical standard/URL-safe base64 decoding, and secret redaction.
 */

import { createHash, createHmac, randomBytes } from "node:crypto";

export const SDK_VERSION = "1.1.0";
export const DEFAULT_BASE_URL = "https://store-v2.206.189.67.53.sslip.io";
export const BASE_MAINNET_CHAIN_ID = 8453;
export const BASE_MAINNET_NETWORK = "eip155:8453";
export const BASE_MAINNET_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913";
export const BASE_MAINNET_USDC_NAME = "USD Coin";
export const BASE_MAINNET_USDC_VERSION = "2";
export const BASE_MAINNET_USDC_DECIMALS = 6;
export const BASE_MAINNET_USDC_DOMAIN_SEPARATOR =
  "0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f";
export const BAZAAR_BASE_USDC_PAY_TO = "0x3A12566500467fa34987BB54791E450680Aa4d7B";

export const MAX_SAFE_MICROS = Number.MAX_SAFE_INTEGER; // 2^53 - 1
export const MAX_402_HEADER_BYTES = 64 * 1024;
export const MAX_RESPONSE_BYTES = 4 * 1024 * 1024;
export const MAX_DEFAULT_AUTH_TTL_SEC = 300;

const EVM_ADDR_RE = /^0x[0-9a-fA-F]{40}$/;
const BYTES32_RE = /^0x[0-9a-fA-F]{64}$/;
const SIG65_RE = /^0x[0-9a-fA-F]{130}$/;
const IDEM_KEY_RE = /^[A-Za-z0-9._:-]{8,128}$/;
const CARD_ID_RE = /^[A-Za-z0-9._:@/-]{1,160}$/;
const RUN_ID_RE = /^[A-Za-z0-9._-]{1,128}$/;
const STRICT_B64_CHARS_RE = /^[A-Za-z0-9+/_-]+={0,2}$/;
const SECURITY_SINGLETON_B64_HEADERS = new Set([
  "payment-required",
  "x-payment-required",
  "payment-response",
  "x-payment-response",
]);

const SECRET_PATTERNS: readonly RegExp[] = [
  /\bsk2_[A-Za-z0-9._-]+\b/g,
  /\bBearer\s+[A-Za-z0-9._~+/=-]+\b/gi,
  /\b(?:ghp|dtn|e2b|jina|bb_live|hb|pk_test|pk_live|sk_test|sk_live)_[A-Za-z0-9._-]+\b/g,
  /\bfc-[A-Za-z0-9._-]{8,}\b/g,
];

export function redactSecrets(text: string): string {
  let out = String(text);
  for (const pat of SECRET_PATTERNS) {
    out = out.replace(pat, "[REDACTED]");
  }
  return out;
}

function safeJsonParse(text: string): unknown {
  return JSON.parse(text, (key, value) => {
    if (key === "__proto__" || key === "constructor" || key === "prototype") {
      return undefined;
    }
    return value;
  });
}

// ---------------------------------------------------------------------------
// Typed Errors
// ---------------------------------------------------------------------------

export class X402BuyerError extends Error {
  readonly code: string;
  constructor(message: string, code = "x402_error") {
    super(redactSecrets(message));
    this.name = "X402BuyerError";
    this.code = code;
  }
}

export class X402ValidationError extends X402BuyerError {
  constructor(message: string, code = "validation_error") {
    super(message, code);
    this.name = "X402ValidationError";
  }
}

export class X402SecurityError extends X402BuyerError {
  constructor(message: string, code = "security_error") {
    super(message, code);
    this.name = "X402SecurityError";
  }
}

export class BudgetCapExceededError extends X402BuyerError {
  readonly requiredMicros: number;
  readonly maxPriceMicros: number;
  readonly challenge?: PaymentChallenge;

  constructor(
    message: string,
    opts: {
      requiredMicros: number;
      maxPriceMicros: number;
      challenge?: PaymentChallenge;
      code?: string;
    },
  ) {
    super(message, opts.code ?? "exceeds_max_price_micros");
    this.name = "BudgetCapExceededError";
    this.requiredMicros = opts.requiredMicros;
    this.maxPriceMicros = opts.maxPriceMicros;
    this.challenge = opts.challenge;
  }
}

export class PaymentRequiredError extends X402BuyerError {
  readonly challenge: PaymentChallenge;
  constructor(message: string, challenge: PaymentChallenge, code = "payment_required") {
    super(message, code);
    this.name = "PaymentRequiredError";
    this.challenge = challenge;
  }
}

export class X402HttpError extends X402BuyerError {
  readonly status: number;
  readonly body: unknown;
  readonly rawHttpSha256: string;

  constructor(
    message: string,
    opts: { status: number; body?: unknown; rawHttpSha256?: string; code?: string },
  ) {
    super(message, opts.code ?? "http_error");
    this.name = "X402HttpError";
    this.status = opts.status;
    this.body = opts.body;
    this.rawHttpSha256 = opts.rawHttpSha256 ?? "";
  }
}

// ---------------------------------------------------------------------------
// Pure-BigInt Ethereum Keccak-256 (0x01 padding, NOT NIST SHA3-256)
// ---------------------------------------------------------------------------

const MASK64 = 0xffffffffffffffffn;
const KECCAK_RC: readonly bigint[] = [
  0x0000000000000001n, 0x0000000000008082n, 0x800000000000808an, 0x8000000080008000n,
  0x000000000000808bn, 0x0000000080000001n, 0x8000000080008081n, 0x8000000000008009n,
  0x000000000000008an, 0x0000000000000088n, 0x0000000080008009n, 0x000000008000000an,
  0x000000008000808bn, 0x800000000000008bn, 0x8000000000008089n, 0x8000000000008003n,
  0x8000000000008002n, 0x8000000000000080n, 0x000000000000800an, 0x800000008000000an,
  0x8000000080008081n, 0x8000000000008080n, 0x0000000080000001n, 0x8000000080008008n,
];
const KECCAK_ROT: readonly (readonly bigint[])[] = [
  [0n, 36n, 3n, 41n, 18n],
  [1n, 44n, 10n, 45n, 2n],
  [62n, 6n, 43n, 15n, 61n],
  [28n, 55n, 25n, 21n, 56n],
  [27n, 20n, 39n, 8n, 14n],
];

function rotl64(v: bigint, s: bigint): bigint {
  if (s === 0n) return v & MASK64;
  return ((v << s) | (v >> (64n - s))) & MASK64;
}

function keccakF1600(lanes: bigint[]): void {
  const c = new Array<bigint>(5);
  const d = new Array<bigint>(5);
  const b = new Array<bigint>(25);
  for (let round = 0; round < 24; round++) {
    for (let x = 0; x < 5; x++) {
      c[x] = lanes[x]! ^ lanes[x + 5]! ^ lanes[x + 10]! ^ lanes[x + 15]! ^ lanes[x + 20]!;
    }
    for (let x = 0; x < 5; x++) {
      d[x] = c[(x + 4) % 5]! ^ rotl64(c[(x + 1) % 5]!, 1n);
    }
    for (let x = 0; x < 5; x++) {
      const dx = d[x]!;
      for (let y = 0; y < 25; y += 5) {
        lanes[x + y] = lanes[x + y]! ^ dx;
      }
    }
    for (let x = 0; x < 5; x++) {
      for (let y = 0; y < 5; y++) {
        b[y + 5 * ((2 * x + 3 * y) % 5)] = rotl64(lanes[x + 5 * y]!, KECCAK_ROT[x]![y]!);
      }
    }
    for (let y = 0; y < 25; y += 5) {
      const t0 = b[y]!;
      const t1 = b[y + 1]!;
      const t2 = b[y + 2]!;
      const t3 = b[y + 3]!;
      const t4 = b[y + 4]!;
      lanes[y] = t0 ^ ((~t1 & MASK64) & t2);
      lanes[y + 1] = t1 ^ ((~t2 & MASK64) & t3);
      lanes[y + 2] = t2 ^ ((~t3 & MASK64) & t4);
      lanes[y + 3] = t3 ^ ((~t4 & MASK64) & t0);
      lanes[y + 4] = t4 ^ ((~t0 & MASK64) & t1);
    }
    lanes[0] = lanes[0]! ^ KECCAK_RC[round]!;
  }
}

export function keccak256(data: Uint8Array | Buffer): Buffer {
  if (!(data instanceof Uint8Array)) {
    throw new X402ValidationError("keccak256 input must be Uint8Array", "invalid_bytes");
  }
  const rate = 136;
  const lanes = new Array<bigint>(25).fill(0n);
  const padLen = rate - (data.length % rate);
  const padded = Buffer.alloc(data.length + padLen);
  padded.set(data, 0);
  if (padLen === 1) {
    padded[data.length] = 0x81;
  } else {
    padded[data.length] = 0x01;
    padded[padded.length - 1] = 0x80;
  }
  for (let off = 0; off < padded.length; off += rate) {
    for (let i = 0; i < rate / 8; i++) {
      let lane = 0n;
      for (let j = 0; j < 8; j++) {
        lane |= BigInt(padded[off + i * 8 + j]!) << BigInt(j * 8);
      }
      lanes[i] = lanes[i]! ^ lane;
    }
    keccakF1600(lanes);
  }
  const out = Buffer.alloc(32);
  for (let i = 0; i < 4; i++) {
    let lane = lanes[i]!;
    for (let j = 0; j < 8; j++) {
      out[i * 8 + j] = Number((lane >> BigInt(j * 8)) & 0xffn);
    }
  }
  return out;
}

export function keccak256Hex(data: Uint8Array | Buffer): string {
  return "0x" + keccak256(data).toString("hex");
}

function sha256Hex(data: Uint8Array | Buffer): string {
  return createHash("sha256").update(data).digest("hex");
}

// ---------------------------------------------------------------------------
// Validation, EIP-55 Address Checksum & Sanitization
// ---------------------------------------------------------------------------

export function toChecksumAddress(address: string): string {
  if (typeof address !== "string" || !EVM_ADDR_RE.test(address)) {
    throw new X402ValidationError(`invalid EVM address format: ${String(address)}`, "invalid_address");
  }
  const lower = address.slice(2).toLowerCase();
  const digest = keccak256(Buffer.from(lower, "ascii")).toString("hex");
  let out = "0x";
  for (let i = 0; i < 40; i++) {
    const ch = lower[i]!;
    const nib = parseInt(digest[i]!, 16);
    out += ch >= "a" && ch <= "f" && nib >= 8 ? ch.toUpperCase() : ch;
  }
  return out;
}

export function normalizeEvmAddress(address: string, allowZero = false): string {
  if (typeof address !== "string" || !EVM_ADDR_RE.test(address)) {
    throw new X402ValidationError(`invalid EVM address: ${String(address)}`, "invalid_address");
  }
  const body = address.slice(2);
  const checksummed = toChecksumAddress(address);
  if (body !== body.toLowerCase() && body !== body.toUpperCase() && address !== checksummed) {
    throw new X402SecurityError(`EIP-55 checksum mismatch for address ${address}`, "invalid_checksum_address");
  }
  if (!allowZero && checksummed.toLowerCase() === "0x" + "0".repeat(40)) {
    throw new X402SecurityError("zero EVM address is forbidden", "zero_address");
  }
  return checksummed;
}

export function validateBudgetMicros(value: unknown, fieldName = "maxPriceMicros"): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0 || value > MAX_SAFE_MICROS) {
    throw new X402ValidationError(
      `${fieldName} must be an exact non-negative safe integer, got ${String(value)}`,
      "invalid_budget_cap",
    );
  }
  return value;
}

function validateStrictIntRange(value: unknown, lo: number, hi: number, fieldName: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < lo || value > hi) {
    throw new X402ValidationError(`${fieldName} must be an integer in [${lo}, ${hi}], got ${String(value)}`, "invalid_integer");
  }
  return value;
}

function validateTimeoutMs(value: unknown, fieldName = "timeoutMs"): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0 || value > 120_000) {
    throw new X402ValidationError(`${fieldName} must be finite in (0, 120000]`, "invalid_timeout");
  }
  return value;
}

function validateNonNegDelayMs(value: unknown, fieldName = "delayMs"): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 60_000) {
    throw new X402ValidationError(`${fieldName} must be finite in [0, 60000]`, "invalid_delay");
  }
  return value;
}

function extractNonNegMicros(
  obj: Record<string, unknown>,
  keys: readonly string[],
  defaultVal = 0,
): { present: boolean; value: number } {
  for (const key of keys) {
    const v = obj[key];
    if (v !== undefined && v !== null) {
      return { present: true, value: validateBudgetMicros(v, key) };
    }
  }
  return { present: false, value: validateBudgetMicros(defaultVal, "defaultMicros") };
}

function validateUint256BigInt(value: number | bigint, fieldName = "value"): bigint {
  let bi: bigint;
  if (typeof value === "bigint") {
    bi = value;
  } else if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) {
    bi = BigInt(value);
  } else {
    throw new X402ValidationError(`${fieldName} must be exact non-negative integer`, "invalid_uint256");
  }
  if (bi < 0n || bi >= (1n << 256n)) {
    throw new X402ValidationError(`${fieldName} out of uint256 range`, "invalid_uint256");
  }
  return bi;
}

export function validateIdemKey(idemKey?: string | null): string {
  if (idemKey === undefined || idemKey === null) {
    return `x402_${randomBytes(16).toString("hex")}`;
  }
  if (typeof idemKey !== "string" || !IDEM_KEY_RE.test(idemKey)) {
    throw new X402ValidationError(
      "idemKey must match ^[A-Za-z0-9._:-]{8,128}$ (no whitespace or CRLF)",
      "invalid_idem_key",
    );
  }
  return idemKey;
}

export function validateCardId(cardId: string): string {
  if (typeof cardId !== "string" || !CARD_ID_RE.test(cardId)) {
    throw new X402ValidationError("invalid cardId format", "invalid_card_id");
  }
  const segments = cardId.split("/");
  if (segments.some((seg) => seg === "" || seg === "." || seg === ".." || seg.includes(".."))) {
    throw new X402SecurityError("cardId contains forbidden path traversal segment", "invalid_card_id");
  }
  return cardId;
}

export function validateRunId(runId: string): string {
  if (typeof runId !== "string" || !RUN_ID_RE.test(runId) || runId === "." || runId === ".." || runId.includes("..")) {
    throw new X402ValidationError("invalid runId format", "invalid_run_id");
  }
  return runId;
}

export function canonicalizeNetwork(network: string): string {
  if (typeof network !== "string") {
    throw new X402ValidationError("network must be a string", "invalid_network");
  }
  const norm = network.trim().toLowerCase();
  if (norm === "eip155:8453" || norm === "base" || norm === "base-mainnet") {
    return BASE_MAINNET_NETWORK;
  }
  if (norm === "eip155:84532" || norm === "base-sepolia") {
    return "eip155:84532";
  }
  return norm;
}

export function validateBaseUrl(baseUrl: string): string {
  if (typeof baseUrl !== "string" || !baseUrl.trim()) {
    throw new X402ValidationError("baseUrl is required", "invalid_url");
  }
  const raw = baseUrl.trim();
  if (/[\r\n\t \x00]/.test(raw)) {
    throw new X402ValidationError("baseUrl contains forbidden whitespace/control chars", "invalid_url");
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new X402ValidationError("invalid baseUrl syntax", "invalid_url");
  }
  if (parsed.username || parsed.password) {
    throw new X402SecurityError("credentials in URL are forbidden", "invalid_url");
  }
  if (raw.includes("?") || raw.includes("#") || parsed.search || parsed.hash) {
    throw new X402ValidationError("baseUrl must not contain query string or fragment", "invalid_url");
  }
  const host = parsed.hostname.toLowerCase();
  if (!host) {
    throw new X402ValidationError("baseUrl missing host", "invalid_url");
  }
  if (parsed.protocol === "https:") {
    return raw.replace(/\/+$/, "");
  }
  if (parsed.protocol === "http:" && (host === "127.0.0.1" || host === "localhost" || host === "[::1]" || host === "::1")) {
    return raw.replace(/\/+$/, "");
  }
  throw new X402SecurityError(
    `refusing insecure non-HTTPS remote URL protocol=${parsed.protocol} host=${host}`,
    "insecure_url",
  );
}

function normalizeResourceUrl(url: string): string {
  try {
    const parsed = new URL(url.trim());
    const decodedPath = decodeURIComponent(parsed.pathname).replace(/\/+$/, "");
    return `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}${decodedPath}`;
  } catch {
    return "";
  }
}

// ---------------------------------------------------------------------------
// EIP-712 + ERC-3009 TransferWithAuthorization
// ---------------------------------------------------------------------------

export const EIP712_DOMAIN_TYPEHASH = keccak256(
  Buffer.from("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)", "utf8"),
);
export const TRANSFER_WITH_AUTHORIZATION_TYPEHASH = keccak256(
  Buffer.from(
    "TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)",
    "utf8",
  ),
);

function bigIntToBytes32(val: bigint): Buffer {
  const hex = val.toString(16).padStart(64, "0");
  return Buffer.from(hex, "hex");
}

function bytesToBigInt(buf: Uint8Array): bigint {
  return BigInt("0x" + Buffer.from(buf).toString("hex"));
}

function abiUint256(val: number | bigint): Buffer {
  return bigIntToBytes32(validateUint256BigInt(val));
}

function abiAddress(addr: string): Buffer {
  const norm = normalizeEvmAddress(addr, false);
  const out = Buffer.alloc(32);
  Buffer.from(norm.slice(2), "hex").copy(out, 12);
  return out;
}

function abiBytes32(hexVal: string): Buffer {
  if (typeof hexVal !== "string" || !BYTES32_RE.test(hexVal)) {
    throw new X402ValidationError("nonce must be 32-byte 0x hex string", "invalid_nonce");
  }
  return Buffer.from(hexVal.slice(2), "hex");
}

export function computeEip712DomainSeparator(opts?: {
  name?: string;
  version?: string;
  chainId?: number;
  verifyingContract?: string;
}): Buffer {
  const name = opts?.name ?? BASE_MAINNET_USDC_NAME;
  const version = opts?.version ?? BASE_MAINNET_USDC_VERSION;
  const chainId = validateStrictIntRange(opts?.chainId ?? BASE_MAINNET_CHAIN_ID, 1, MAX_SAFE_MICROS, "chainId");
  const verifyingContract = opts?.verifyingContract ?? BASE_MAINNET_USDC_CONTRACT;
  const encoded = Buffer.concat([
    EIP712_DOMAIN_TYPEHASH,
    keccak256(Buffer.from(name, "utf8")),
    keccak256(Buffer.from(version, "utf8")),
    abiUint256(chainId),
    abiAddress(verifyingContract),
  ]);
  return keccak256(encoded);
}

export interface EIP712TransferAuthorization {
  readonly fromAddress: string;
  readonly toAddress: string;
  readonly valueMicros: number;
  readonly validAfter: number;
  readonly validBefore: number;
  readonly nonce: string;
  readonly chainId: number;
  readonly verifyingContract: string;
  readonly tokenName: string;
  readonly tokenVersion: string;
  readonly domainSeparator: string;
  readonly structHash: string;
  readonly digest: string;
  readonly typedData: Record<string, unknown>;
}

export function buildUsdcTransferAuthorization(params: {
  fromAddress: string;
  toAddress: string;
  valueMicros: number;
  maxPriceMicros: number;
  validAfter?: number;
  validBefore?: number;
  nonce?: string;
  nowTs?: number;
  maxTtlSeconds?: number;
  chainId?: number;
  verifyingContract?: string;
  tokenName?: string;
  tokenVersion?: string;
}): EIP712TransferAuthorization {
  const cap = validateBudgetMicros(params.maxPriceMicros, "maxPriceMicros");
  const val = validateBudgetMicros(params.valueMicros, "valueMicros");
  if (val <= 0) {
    throw new X402ValidationError("USDC authorization valueMicros must be > 0", "invalid_amount");
  }
  if (val > cap) {
    throw new BudgetCapExceededError(
      `USDC authorization value (${val} micros) exceeds maxPriceMicros (${cap} micros)`,
      { requiredMicros: val, maxPriceMicros: cap },
    );
  }

  const normFrom = normalizeEvmAddress(params.fromAddress, false);
  const normTo = normalizeEvmAddress(params.toAddress, false);
  const normContract = normalizeEvmAddress(params.verifyingContract ?? BASE_MAINNET_USDC_CONTRACT, false);
  const chainId = validateStrictIntRange(params.chainId ?? BASE_MAINNET_CHAIN_ID, 1, MAX_SAFE_MICROS, "chainId");
  const tokenName = params.tokenName ?? BASE_MAINNET_USDC_NAME;
  const tokenVersion = params.tokenVersion ?? BASE_MAINNET_USDC_VERSION;

  const nowSec =
    params.nowTs === undefined ? Math.floor(Date.now() / 1000) : validateBudgetMicros(params.nowTs, "nowTs");
  const ttlLimit = validateStrictIntRange(
    params.maxTtlSeconds ?? MAX_DEFAULT_AUTH_TTL_SEC,
    1,
    3600,
    "maxTtlSeconds",
  );

  const va =
    params.validAfter === undefined
      ? Math.max(0, nowSec - 30)
      : validateBudgetMicros(params.validAfter, "validAfter");
  const vb =
    params.validBefore === undefined
      ? nowSec + Math.min(60, ttlLimit)
      : validateBudgetMicros(params.validBefore, "validBefore");

  if (va >= vb) {
    throw new X402SecurityError("validAfter must be strictly less than validBefore", "invalid_validity_window");
  }
  if (vb <= nowSec) {
    throw new X402SecurityError("validBefore is already expired", "expired_authorization");
  }
  if (vb - nowSec > ttlLimit) {
    throw new X402SecurityError(
      `authorization TTL (${vb - nowSec}s) exceeds maxTtlSeconds (${ttlLimit}s)`,
      "excessive_authorization_ttl",
    );
  }

  const normNonce = (params.nonce ?? "0x" + randomBytes(32).toString("hex")).toLowerCase();
  const nonceBuf = abiBytes32(normNonce);

  const domainSep = computeEip712DomainSeparator({
    name: tokenName,
    version: tokenVersion,
    chainId,
    verifyingContract: normContract,
  });
  const structHash = keccak256(
    Buffer.concat([
      TRANSFER_WITH_AUTHORIZATION_TYPEHASH,
      abiAddress(normFrom),
      abiAddress(normTo),
      abiUint256(val),
      abiUint256(va),
      abiUint256(vb),
      nonceBuf,
    ]),
  );
  const digest = keccak256(Buffer.concat([Buffer.from([0x19, 0x01]), domainSep, structHash]));

  const typedData: Record<string, unknown> = {
    types: {
      EIP712Domain: [
        { name: "name", type: "string" },
        { name: "version", type: "string" },
        { name: "chainId", type: "uint256" },
        { name: "verifyingContract", type: "address" },
      ],
      TransferWithAuthorization: [
        { name: "from", type: "address" },
        { name: "to", type: "address" },
        { name: "value", type: "uint256" },
        { name: "validAfter", type: "uint256" },
        { name: "validBefore", type: "uint256" },
        { name: "nonce", type: "bytes32" },
      ],
    },
    primaryType: "TransferWithAuthorization",
    domain: {
      name: tokenName,
      version: tokenVersion,
      chainId,
      verifyingContract: normContract,
    },
    message: {
      from: normFrom,
      to: normTo,
      value: String(val),
      validAfter: String(va),
      validBefore: String(vb),
      nonce: normNonce,
    },
  };

  return {
    fromAddress: normFrom,
    toAddress: normTo,
    valueMicros: val,
    validAfter: va,
    validBefore: vb,
    nonce: normNonce,
    chainId,
    verifyingContract: normContract,
    tokenName,
    tokenVersion,
    domainSeparator: "0x" + domainSep.toString("hex"),
    structHash: "0x" + structHash.toString("hex"),
    digest: "0x" + digest.toString("hex"),
    typedData,
  };
}

// ---------------------------------------------------------------------------
// Pure-BigInt secp256k1 ecrecover + Offline-Test-Only RFC-6979 Signer
// ---------------------------------------------------------------------------

const SECP_P = 0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffefffffc2fn;
const SECP_N = 0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141n;
const SECP_HALF_N = SECP_N >> 1n;
const SECP_G: readonly [bigint, bigint] = [
  0x79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798n,
  0x483ada7726a3c4655da4fbfc0e1108a8fd17b448a68554199c47d08ffb10d4b8n,
];

function mod(a: bigint, m: bigint): bigint {
  const r = a % m;
  return r >= 0n ? r : r + m;
}

function modPow(base: bigint, exp: bigint, m: bigint): bigint {
  let res = 1n;
  let b = mod(base, m);
  let e = exp;
  while (e > 0n) {
    if (e & 1n) res = (res * b) % m;
    b = (b * b) % m;
    e >>= 1n;
  }
  return res;
}

function modInv(a: bigint, m: bigint): bigint {
  let t = 0n;
  let newT = 1n;
  let r = m;
  let newR = mod(a, m);
  while (newR !== 0n) {
    const q = r / newR;
    [t, newT] = [newT, t - q * newT];
    [r, newR] = [newR, r - q * newR];
  }
  if (r !== 1n) throw new X402SecurityError("modular inverse does not exist", "invalid_signature");
  return t < 0n ? t + m : t;
}

type Point = readonly [bigint, bigint] | null;

function pointAdd(p1: Point, p2: Point): Point {
  if (!p1) return p2;
  if (!p2) return p1;
  const [x1, y1] = p1;
  const [x2, y2] = p2;
  let lam: bigint;
  if (x1 === x2) {
    if (mod(y1 + y2, SECP_P) === 0n) return null;
    lam = mod(3n * x1 * x1 * modInv(2n * y1, SECP_P), SECP_P);
  } else {
    lam = mod((y2 - y1) * modInv(x2 - x1, SECP_P), SECP_P);
  }
  const x3 = mod(lam * lam - x1 - x2, SECP_P);
  const y3 = mod(lam * (x1 - x3) - y1, SECP_P);
  return [x3, y3];
}

function pointMul(kRaw: bigint, pt: readonly [bigint, bigint] = SECP_G): Point {
  let k = mod(kRaw, SECP_N);
  if (k === 0n) return null;
  let res: Point = null;
  let addend: Point = pt;
  while (k > 0n) {
    if (k & 1n) res = pointAdd(res, addend);
    addend = pointAdd(addend, addend);
    k >>= 1n;
  }
  return res;
}

function pubkeyToAddress(pt: readonly [bigint, bigint]): string {
  const raw = Buffer.concat([bigIntToBytes32(pt[0]), bigIntToBytes32(pt[1])]);
  return toChecksumAddress("0x" + keccak256(raw).subarray(12).toString("hex"));
}

function rfc6979Sign(privInt: bigint, digest32: Buffer): { r: bigint; s: bigint; v: number } {
  const x = bigIntToBytes32(privInt);
  const z = bytesToBigInt(digest32);
  const h1 = bigIntToBytes32(mod(z, SECP_N));
  let vBuf: Buffer = Buffer.alloc(32, 0x01);
  let kBuf: Buffer = Buffer.alloc(32, 0x00);
  kBuf = createHmac("sha256", kBuf).update(Buffer.concat([vBuf, Buffer.from([0x00]), x, h1])).digest();
  vBuf = createHmac("sha256", kBuf).update(vBuf).digest();
  kBuf = createHmac("sha256", kBuf).update(Buffer.concat([vBuf, Buffer.from([0x01]), x, h1])).digest();
  vBuf = createHmac("sha256", kBuf).update(vBuf).digest();
  for (;;) {
    vBuf = createHmac("sha256", kBuf).update(vBuf).digest();
    const cand = bytesToBigInt(vBuf);
    if (cand >= 1n && cand < SECP_N) {
      const rPt = pointMul(cand, SECP_G);
      if (rPt) {
        const r = mod(rPt[0], SECP_N);
        if (r !== 0n) {
          let s = mod(modInv(cand, SECP_N) * (z + r * privInt), SECP_N);
          if (s !== 0n) {
            let recid = Number(rPt[1] & 1n);
            if (s > SECP_HALF_N) {
              s = SECP_N - s;
              recid ^= 1;
            }
            return { r, s, v: 27 + recid };
          }
        }
      }
    }
    kBuf = createHmac("sha256", kBuf).update(Buffer.concat([vBuf, Buffer.from([0x00])])).digest();
    vBuf = createHmac("sha256", kBuf).update(vBuf).digest();
  }
}

export function ecrecoverAddress(digestHex: string, signatureHex: string): string {
  if (typeof digestHex !== "string" || !BYTES32_RE.test(digestHex)) {
    throw new X402ValidationError("invalid 32-byte digest hex", "invalid_digest");
  }
  if (typeof signatureHex !== "string" || !SIG65_RE.test(signatureHex)) {
    throw new X402SecurityError("signature must be 65-byte 0x hex (r||s||v)", "invalid_signature");
  }
  const sig = Buffer.from(signatureHex.slice(2), "hex");
  const r = bytesToBigInt(sig.subarray(0, 32));
  const s = bytesToBigInt(sig.subarray(32, 64));
  const v = sig[64]!;
  if (r < 1n || r >= SECP_N || s < 1n || s > SECP_HALF_N) {
    throw new X402SecurityError("signature (r, s) invalid or high-S malleable", "invalid_signature");
  }
  let recid: number;
  if (v === 27 || v === 28) recid = v - 27;
  else if (v === 0 || v === 1) recid = v;
  else throw new X402SecurityError(`invalid recovery id v=${v}`, "invalid_signature");

  const x = r;
  const ySq = mod(modPow(x, 3n, SECP_P) + 7n, SECP_P);
  let y = modPow(ySq, (SECP_P + 1n) >> 2n, SECP_P);
  if (mod(y * y, SECP_P) !== ySq) {
    throw new X402SecurityError("signature R point not on secp256k1", "invalid_signature");
  }
  if (Number(y & 1n) !== recid) y = SECP_P - y;
  const rPt: readonly [bigint, bigint] = [x, y];
  const z = BigInt(digestHex);
  const rInv = modInv(r, SECP_N);
  const u1 = mod(-z * rInv, SECP_N);
  const u2 = mod(s * rInv, SECP_N);
  const qPt = pointAdd(pointMul(u1, SECP_G), pointMul(u2, rPt));
  if (!qPt) {
    throw new X402SecurityError("ecrecover produced point at infinity", "invalid_signature");
  }
  return pubkeyToAddress(qPt);
}

export type PaymentSigner = (
  typedData: Record<string, unknown>,
  digestHex: string,
) => Promise<string> | string;

export class OfflineTestSecp256k1Signer {
  readonly address: string;
  readonly #priv: bigint;

  /**
   * TEST-ONLY deterministic offline secp256k1 signer for EIP-712 unit tests.
   * NEVER use with real mainnet funds or real private keys.
   */
  constructor(syntheticSeedBytes: Uint8Array, opts: { acknowledgeTestOnly: boolean }) {
    if (!opts?.acknowledgeTestOnly) {
      throw new X402SecurityError(
        "OfflineTestSecp256k1Signer is strictly test-only; pass { acknowledgeTestOnly: true }",
        "test_signer_guard",
      );
    }
    if (!(syntheticSeedBytes instanceof Uint8Array) || syntheticSeedBytes.length < 16) {
      throw new X402ValidationError("syntheticSeedBytes must be >= 16 bytes", "invalid_seed");
    }
    const derived = bytesToBigInt(
      createHash("sha256")
        .update(Buffer.concat([Buffer.from("E20_OFFLINE_TEST_ONLY:", "utf8"), Buffer.from(syntheticSeedBytes)]))
        .digest(),
    );
    const priv = (derived % (SECP_N - 1n)) + 1n;
    this.#priv = priv;
    const pub = pointMul(priv, SECP_G);
    if (!pub) throw new X402SecurityError("invalid derived key", "invalid_seed");
    this.address = pubkeyToAddress(pub);
  }

  sign: PaymentSigner = (_typedData: Record<string, unknown>, digestHex: string): string => {
    if (!BYTES32_RE.test(digestHex)) {
      throw new X402ValidationError("invalid digestHex", "invalid_digest");
    }
    const digest32 = Buffer.from(digestHex.slice(2), "hex");
    const { r, s, v } = rfc6979Sign(this.#priv, digest32);
    return "0x" + Buffer.concat([bigIntToBytes32(r), bigIntToBytes32(s), Buffer.from([v])]).toString("hex");
  };
}

// ---------------------------------------------------------------------------
// Protocol Types, HTTP 402 Parsing, Pinning & Outbound Header Assembly
// ---------------------------------------------------------------------------

export interface X402PinPolicy {
  readonly expectedPayTo: string;
  readonly expectedNetwork: string;
  readonly expectedChainId: number;
  readonly expectedAssetContract: string;
  readonly expectedScheme: string;
  readonly expectedTokenName: string;
  readonly expectedTokenVersion: string;
  readonly maxAuthorizationTtlSec: number;
}

export function createPinPolicy(overrides?: Partial<X402PinPolicy>): X402PinPolicy {
  const expectedPayTo = normalizeEvmAddress(overrides?.expectedPayTo ?? BAZAAR_BASE_USDC_PAY_TO);
  const expectedNetwork = canonicalizeNetwork(overrides?.expectedNetwork ?? BASE_MAINNET_NETWORK);
  const expectedChainId = validateStrictIntRange(
    overrides?.expectedChainId ?? BASE_MAINNET_CHAIN_ID,
    1,
    MAX_SAFE_MICROS,
    "expectedChainId",
  );
  const expectedAssetContract = normalizeEvmAddress(overrides?.expectedAssetContract ?? BASE_MAINNET_USDC_CONTRACT);
  const expectedScheme = (overrides?.expectedScheme ?? "exact").trim().toLowerCase();
  const expectedTokenName = overrides?.expectedTokenName ?? BASE_MAINNET_USDC_NAME;
  const expectedTokenVersion = overrides?.expectedTokenVersion ?? BASE_MAINNET_USDC_VERSION;
  const maxAuthorizationTtlSec = validateStrictIntRange(
    overrides?.maxAuthorizationTtlSec ?? MAX_DEFAULT_AUTH_TTL_SEC,
    1,
    3600,
    "maxAuthorizationTtlSec",
  );
  if (expectedNetwork.startsWith("eip155:") && expectedNetwork !== `eip155:${expectedChainId}`) {
    throw new X402ValidationError(
      `expectedNetwork (${expectedNetwork}) does not match expectedChainId (${expectedChainId})`,
      "invalid_pin_policy",
    );
  }
  if (!expectedScheme || !expectedTokenName || !expectedTokenVersion) {
    throw new X402ValidationError("pinPolicy scheme/tokenName/tokenVersion must be non-empty", "invalid_pin_policy");
  }
  return {
    expectedPayTo,
    expectedNetwork,
    expectedChainId,
    expectedAssetContract,
    expectedScheme,
    expectedTokenName,
    expectedTokenVersion,
    maxAuthorizationTtlSec,
  };
}

export interface X402Descriptor {
  readonly enabled: boolean;
  readonly readiness: string;
  readonly x402Version: number;
  readonly scheme: string;
  readonly network: string;
  readonly chainId: number;
  readonly assetSymbol: string;
  readonly assetDecimals: number;
  readonly assetContract: string;
  readonly payTo: string;
  readonly minAmountMicros: number;
  readonly verifyEndpoint: string;
  readonly trustPolicy: Record<string, unknown>;
  readonly rawHttpSha256: string;
}

export interface X402PaymentRequirement {
  readonly scheme: string;
  readonly network: string;
  readonly amountMicros: number;
  readonly payTo: string;
  readonly assetContract: string;
  readonly resource: string;
  readonly maxTimeoutSeconds: number;
  readonly tokenName: string;
  readonly tokenVersion: string;
  readonly raw: Record<string, unknown>;
}

export interface PaymentChallenge {
  readonly protocol: "bazaar_native_402" | "x402_v1" | "x402_v2";
  readonly x402Version: number;
  readonly errorCode: string;
  readonly message: string;
  readonly cardId: string;
  readonly cardPriceMicros: number | null;
  readonly maxPriceMicros: number | null;
  readonly abortedBeforeInvoke: boolean;
  readonly chargedMicros: number;
  readonly accepts: readonly X402PaymentRequirement[];
  readonly rawHttpSha256: string;
}

export interface ReconcileResult {
  readonly runId: string;
  readonly idemKey: string;
  readonly outcome: string;
  readonly reconciled: boolean;
  readonly polls: number;
  readonly receipt: Record<string, unknown>;
  readonly rawHttpSha256: string;
}

export interface InvokeResult {
  readonly ok: boolean;
  readonly cardId: string;
  readonly idemKey: string;
  readonly runId: string;
  readonly outcome: string;
  readonly chargedMicros: number;
  readonly idempotentReplay: boolean;
  readonly reconciled: boolean;
  readonly reconcilePolls: number;
  readonly output: unknown;
  readonly receiptSig: string;
  readonly paymentResponse: Record<string, unknown> | null;
  readonly rawHttpSha256: string;
  readonly rawResponse: Record<string, unknown>;
}

function decodeStrictBase64(stripped: string, headerName: string): Buffer {
  if (!STRICT_B64_CHARS_RE.test(stripped)) {
    throw new X402ValidationError(`${headerName} invalid base64 characters`, "invalid_402_header");
  }
  if ((stripped.includes("-") || stripped.includes("_")) && (stripped.includes("+") || stripped.includes("/"))) {
    throw new X402ValidationError(`${headerName} mixes standard and URL-safe base64`, "invalid_402_header");
  }
  const std = stripped.replaceAll("-", "+").replaceAll("_", "/");
  const unpadded = std.replace(/=+$/, "");
  const padCount = std.length - unpadded.length;
  if (unpadded.includes("=") || unpadded.length % 4 === 1) {
    throw new X402ValidationError(`${headerName} malformed base64 padding`, "invalid_402_header");
  }
  const expectedPad = (4 - (unpadded.length % 4)) % 4;
  if (padCount !== 0 && padCount !== expectedPad) {
    throw new X402ValidationError(`${headerName} non-canonical base64 padding`, "invalid_402_header");
  }
  const padded = unpadded + "=".repeat(expectedPad);
  const decoded = Buffer.from(padded, "base64");
  if (decoded.toString("base64") !== padded) {
    throw new X402ValidationError(`${headerName} non-canonical trailing base64 bits`, "invalid_402_header");
  }
  return decoded;
}

function decodeBase64JsonHeader(rawHeader: string, headerName: string): Record<string, unknown> {
  if (typeof rawHeader !== "string") {
    throw new X402ValidationError(`${headerName} must be a string`, "invalid_402_header");
  }
  const stripped = rawHeader.trim();
  if (!stripped || Buffer.byteLength(stripped, "utf8") > MAX_402_HEADER_BYTES) {
    throw new X402SecurityError(
      `${headerName} empty or exceeds ${MAX_402_HEADER_BYTES} bytes`,
      "oversized_402_header",
    );
  }
  let text: string;
  if (stripped.startsWith("{")) {
    text = stripped;
  } else {
    const decoded = decodeStrictBase64(stripped, headerName);
    if (decoded.length > MAX_402_HEADER_BYTES) {
      throw new X402SecurityError(`${headerName} decoded payload exceeds cap`, "oversized_402_header");
    }
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(decoded);
    } catch {
      throw new X402ValidationError(`${headerName} invalid UTF-8 payload`, "invalid_402_header");
    }
  }
  let obj: unknown;
  try {
    obj = safeJsonParse(text);
  } catch {
    throw new X402ValidationError(`${headerName} invalid JSON payload`, "invalid_402_header");
  }
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
    throw new X402ValidationError(`${headerName} JSON root must be an object`, "invalid_402_header");
  }
  return obj as Record<string, unknown>;
}

function parseStrictAmount(rawVal: unknown, fieldName: string): number {
  if (typeof rawVal === "number") {
    return validateBudgetMicros(rawVal, fieldName);
  }
  if (typeof rawVal === "string" && /^[0-9]{1,18}$/.test(rawVal.trim())) {
    const n = Number(rawVal.trim());
    return validateBudgetMicros(n, fieldName);
  }
  throw new X402ValidationError(`${fieldName} must be a non-negative integer string/number`, "invalid_amount");
}

function parseAcceptsList(payload: Record<string, unknown>, version: number): X402PaymentRequirement[] {
  const rawAccepts = payload["accepts"];
  if (!Array.isArray(rawAccepts) || rawAccepts.length === 0) {
    throw new X402ValidationError("x402 challenge missing non-empty accepts[]", "invalid_402_challenge");
  }
  if (rawAccepts.length > 32) {
    throw new X402SecurityError("x402 accepts[] exceeds maximum 32 entries", "oversized_402_challenge");
  }
  const topRes = payload["resource"];
  const defaultRes =
    topRes && typeof topRes === "object" && !Array.isArray(topRes)
      ? String((topRes as Record<string, unknown>)["url"] ?? "")
      : String(topRes ?? "");

  const out: X402PaymentRequirement[] = [];
  for (const item of rawAccepts) {
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      throw new X402ValidationError("x402 accepts entry must be object", "invalid_402_challenge");
    }
    const rec = item as Record<string, unknown>;
    const scheme = String(rec["scheme"] ?? "").trim().toLowerCase();
    const network = canonicalizeNetwork(String(rec["network"] ?? ""));
    const amtRaw = version >= 2 && "amount" in rec ? rec["amount"] : (rec["maxAmountRequired"] ?? rec["amount"]);
    const amountMicros = parseStrictAmount(amtRaw, "amount");
    const payTo = normalizeEvmAddress(String(rec["payTo"] ?? ""), false);
    const assetRaw = rec["asset"];
    const assetContract =
      assetRaw && typeof assetRaw === "object" && !Array.isArray(assetRaw)
        ? normalizeEvmAddress(
            String((assetRaw as Record<string, unknown>)["contract"] ?? (assetRaw as Record<string, unknown>)["address"] ?? ""),
            false,
          )
        : normalizeEvmAddress(String(assetRaw ?? ""), false);

    const timeoutSec = validateStrictIntRange(rec["maxTimeoutSeconds"] ?? 60, 1, 3600, "maxTimeoutSeconds");
    // Fail-closed: NEVER synthesize missing EIP-712 token name/version metadata
    const extra =
      rec["extra"] && typeof rec["extra"] === "object" && !Array.isArray(rec["extra"])
        ? (rec["extra"] as Record<string, unknown>)
        : {};
    const tokenName = typeof extra["name"] === "string" ? extra["name"] : "";
    const tokenVersion = typeof extra["version"] === "string" ? extra["version"] : "";
    const resource = String(rec["resource"] ?? defaultRes);
    out.push({
      scheme,
      network,
      amountMicros,
      payTo,
      assetContract,
      resource,
      maxTimeoutSeconds: timeoutSec,
      tokenName,
      tokenVersion,
      raw: { ...rec },
    });
  }
  return out;
}

export function parseHttp402Challenge(
  headers: Record<string, string>,
  rawBody: Uint8Array | Buffer,
): PaymentChallenge {
  const buf = Buffer.from(rawBody);
  const sha = sha256Hex(buf);
  const low: Record<string, string> = {};
  for (const [k, v] of Object.entries(headers ?? {})) {
    low[k.toLowerCase()] = v;
  }

  if (low["payment-required"]?.trim()) {
    const obj = decodeBase64JsonHeader(low["payment-required"], "PAYMENT-REQUIRED");
    const verRaw = validateStrictIntRange(obj["x402Version"] ?? 2, 1, 2, "x402Version");
    const accepts = parseAcceptsList(obj, verRaw);
    return {
      protocol: verRaw >= 2 ? "x402_v2" : "x402_v1",
      x402Version: verRaw,
      errorCode: "x402_payment_required",
      message: String(obj["error"] ?? "HTTP 402 PAYMENT-REQUIRED"),
      cardId: "",
      cardPriceMicros: accepts[0]!.amountMicros,
      maxPriceMicros: null,
      abortedBeforeInvoke: true,
      chargedMicros: 0,
      accepts,
      rawHttpSha256: sha,
    };
  }

  if (low["x-payment-required"]?.trim()) {
    const obj = decodeBase64JsonHeader(low["x-payment-required"], "X-PAYMENT-REQUIRED");
    const verRaw = validateStrictIntRange(obj["x402Version"] ?? 1, 1, 2, "x402Version");
    const accepts = parseAcceptsList(obj, verRaw);
    return {
      protocol: verRaw >= 2 ? "x402_v2" : "x402_v1",
      x402Version: verRaw,
      errorCode: "x402_payment_required",
      message: String(obj["error"] ?? "HTTP 402 X-PAYMENT-REQUIRED"),
      cardId: "",
      cardPriceMicros: accepts[0]!.amountMicros,
      maxPriceMicros: null,
      abortedBeforeInvoke: true,
      chargedMicros: 0,
      accepts,
      rawHttpSha256: sha,
    };
  }

  if (buf.length > MAX_402_HEADER_BYTES) {
    throw new X402SecurityError("HTTP 402 body exceeds 64 KiB cap", "oversized_402_body");
  }
  let bodyObj: unknown;
  try {
    const txt = new TextDecoder("utf-8", { fatal: true }).decode(buf);
    bodyObj = safeJsonParse(txt);
  } catch {
    throw new X402ValidationError("HTTP 402 response body is not valid UTF-8 JSON", "invalid_402_body");
  }
  if (!bodyObj || typeof bodyObj !== "object" || Array.isArray(bodyObj)) {
    throw new X402ValidationError("HTTP 402 JSON body must be an object", "invalid_402_body");
  }
  const rec = bodyObj as Record<string, unknown>;

  if (Array.isArray(rec["accepts"])) {
    const verRaw = validateStrictIntRange(rec["x402Version"] ?? 1, 1, 2, "x402Version");
    const accepts = parseAcceptsList(rec, verRaw);
    return {
      protocol: verRaw >= 2 ? "x402_v2" : "x402_v1",
      x402Version: verRaw,
      errorCode: "x402_payment_required",
      message: String(rec["error"] ?? "HTTP 402 Payment Required"),
      cardId: "",
      cardPriceMicros: accepts[0]!.amountMicros,
      maxPriceMicros: null,
      abortedBeforeInvoke: true,
      chargedMicros: 0,
      accepts,
      rawHttpSha256: sha,
    };
  }

  const cardPrice =
    rec["card_price_micros"] !== undefined && rec["card_price_micros"] !== null
      ? validateBudgetMicros(rec["card_price_micros"], "card_price_micros")
      : null;
  const maxPrice =
    rec["max_price_micros"] !== undefined && rec["max_price_micros"] !== null
      ? validateBudgetMicros(rec["max_price_micros"], "max_price_micros")
      : null;
  const charged =
    rec["charged_micros"] !== undefined && rec["charged_micros"] !== null
      ? validateBudgetMicros(rec["charged_micros"], "charged_micros")
      : 0;

  return {
    protocol: "bazaar_native_402",
    x402Version: 1,
    errorCode: String(rec["code"] ?? "payment_required"),
    message: String(rec["error"] ?? "HTTP 402 Payment Required"),
    cardId: String(rec["card_id"] ?? ""),
    cardPriceMicros: cardPrice,
    maxPriceMicros: maxPrice,
    abortedBeforeInvoke: Boolean(rec["aborted_before_invoke"] ?? charged === 0),
    chargedMicros: charged,
    accepts: [],
    rawHttpSha256: sha,
  };
}

export function selectVerifiedRequirement(
  challenge: PaymentChallenge,
  opts: { maxPriceMicros: number; pinPolicy: X402PinPolicy; expectedResource?: string },
): X402PaymentRequirement {
  const cap = validateBudgetMicros(opts.maxPriceMicros, "maxPriceMicros");
  if (!challenge.accepts.length) {
    throw new X402ValidationError("402 challenge has no x402 accepts[] entries", "no_x402_accepts");
  }
  const wantResNorm = opts.expectedResource ? normalizeResourceUrl(opts.expectedResource) : "";
  const secRejects: string[] = [];
  const budgetRejects: number[] = [];
  const pin = opts.pinPolicy;
  for (const req of challenge.accepts) {
    if (req.scheme !== pin.expectedScheme) {
      secRejects.push(`scheme=${req.scheme}`);
      continue;
    }
    if (req.network !== pin.expectedNetwork) {
      secRejects.push(`network=${req.network}`);
      continue;
    }
    if (req.assetContract !== pin.expectedAssetContract) {
      secRejects.push(`asset=${req.assetContract}`);
      continue;
    }
    if (req.payTo !== pin.expectedPayTo) {
      secRejects.push(`payTo=${req.payTo}`);
      continue;
    }
    if (!req.tokenName || !req.tokenVersion) {
      secRejects.push("missing_eip712_extra_token_metadata");
      continue;
    }
    if (req.tokenName !== pin.expectedTokenName || req.tokenVersion !== pin.expectedTokenVersion) {
      secRejects.push(`token=${req.tokenName}/${req.tokenVersion}`);
      continue;
    }
    if (wantResNorm) {
      if (!req.resource || normalizeResourceUrl(req.resource) !== wantResNorm) {
        secRejects.push(`resource_mismatch=${req.resource}`);
        continue;
      }
    }
    if (req.amountMicros <= 0) {
      secRejects.push("amount<=0");
      continue;
    }
    if (req.amountMicros > cap) {
      budgetRejects.push(req.amountMicros);
      continue;
    }
    return req;
  }
  if (budgetRejects.length > 0) {
    const minReq = Math.min(...budgetRejects);
    throw new BudgetCapExceededError(
      `x402 required amount (${minReq} micros) exceeds maxPriceMicros (${cap} micros); aborted before signing`,
      { requiredMicros: minReq, maxPriceMicros: cap, challenge },
    );
  }
  throw new X402SecurityError(
    "No x402 payment requirement matched pinned security policy: " + secRejects.slice(0, 4).join("; "),
    "x402_pin_mismatch",
  );
}

function canonicalJsonStringify(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return "[" + value.map(canonicalJsonStringify).join(",") + "]";
  }
  const obj = value as Record<string, unknown>;
  const keys = Object.keys(obj).sort();
  return "{" + keys.map((k) => `${JSON.stringify(k)}:${canonicalJsonStringify(obj[k])}`).join(",") + "}";
}

export async function buildX402PaymentHeader(opts: {
  requirement: X402PaymentRequirement;
  x402Version: number;
  payerAddress: string;
  maxPriceMicros: number;
  signer: PaymentSigner;
  pinPolicy: X402PinPolicy;
  nowTs?: number;
  nonce?: string;
  verifySignature?: boolean;
}): Promise<{
  headerName: "X-PAYMENT" | "PAYMENT-SIGNATURE";
  headerValue: string;
  authorization: EIP712TransferAuthorization;
}> {
  const { requirement, x402Version, pinPolicy } = opts;
  if (x402Version !== 1 && x402Version !== 2) {
    throw new X402ValidationError(`unsupported x402Version=${x402Version}`, "invalid_402_version");
  }
  if (
    requirement.payTo !== pinPolicy.expectedPayTo ||
    requirement.network !== pinPolicy.expectedNetwork ||
    requirement.assetContract !== pinPolicy.expectedAssetContract ||
    requirement.scheme !== pinPolicy.expectedScheme ||
    requirement.tokenName !== pinPolicy.expectedTokenName ||
    requirement.tokenVersion !== pinPolicy.expectedTokenVersion ||
    requirement.amountMicros <= 0
  ) {
    throw new X402SecurityError("requirement violated pinPolicy before signing", "x402_pin_mismatch");
  }
  const nowSec =
    opts.nowTs === undefined ? Math.floor(Date.now() / 1000) : validateBudgetMicros(opts.nowTs, "nowTs");
  const effTtl = Math.min(requirement.maxTimeoutSeconds, pinPolicy.maxAuthorizationTtlSec);
  const auth = buildUsdcTransferAuthorization({
    fromAddress: opts.payerAddress,
    toAddress: requirement.payTo,
    valueMicros: requirement.amountMicros,
    maxPriceMicros: opts.maxPriceMicros,
    validAfter: Math.max(0, nowSec - 30),
    validBefore: nowSec + effTtl,
    nonce: opts.nonce,
    nowTs: nowSec,
    maxTtlSeconds: pinPolicy.maxAuthorizationTtlSec,
    chainId: pinPolicy.expectedChainId,
    verifyingContract: requirement.assetContract,
    tokenName: requirement.tokenName,
    tokenVersion: requirement.tokenVersion,
  });

  const sigHex = await opts.signer(auth.typedData, auth.digest);
  if (typeof sigHex !== "string" || !SIG65_RE.test(sigHex)) {
    throw new X402SecurityError("signer returned invalid 65-byte hex signature", "invalid_signature");
  }
  if (opts.verifySignature ?? true) {
    const recovered = ecrecoverAddress(auth.digest, sigHex);
    if (recovered !== auth.fromAddress) {
      throw new X402SecurityError(
        `signature ecrecover mismatch: recovered ${recovered} != payer ${auth.fromAddress}`,
        "signature_mismatch",
      );
    }
  }

  const authPayload = {
    from: auth.fromAddress,
    to: auth.toAddress,
    value: String(auth.valueMicros),
    validAfter: String(auth.validAfter),
    validBefore: String(auth.validBefore),
    nonce: auth.nonce,
  };

  let envelope: Record<string, unknown>;
  let headerName: "X-PAYMENT" | "PAYMENT-SIGNATURE";
  if (x402Version === 2) {
    envelope = {
      x402Version: 2,
      resource: { url: requirement.resource },
      accepted: {
        scheme: requirement.scheme,
        network: requirement.network,
        amount: String(requirement.amountMicros),
        asset: requirement.assetContract,
        payTo: requirement.payTo,
        maxTimeoutSeconds: requirement.maxTimeoutSeconds,
        extra: { name: requirement.tokenName, version: requirement.tokenVersion },
      },
      payload: {
        signature: sigHex.toLowerCase(),
        authorization: authPayload,
      },
    };
    headerName = "PAYMENT-SIGNATURE";
  } else {
    envelope = {
      x402Version: 1,
      scheme: requirement.scheme,
      network: requirement.network,
      payload: {
        signature: sigHex.toLowerCase(),
        authorization: authPayload,
      },
    };
    headerName = "X-PAYMENT";
  }

  const headerValue = Buffer.from(canonicalJsonStringify(envelope), "utf8").toString("base64");
  return { headerName, headerValue, authorization: auth };
}

export function parsePaymentResponseHeader(headers: Record<string, string>): Record<string, unknown> | null {
  const low: Record<string, string> = {};
  for (const [k, v] of Object.entries(headers ?? {})) low[k.toLowerCase()] = v;
  for (const h of ["payment-response", "x-payment-response"]) {
    if (low[h]?.trim()) {
      return decodeBase64JsonHeader(low[h]!, h.toUpperCase());
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// Hardened Zero-Dependency Fetch Client (No-Redirect, Session Reservation Ledger)
// ---------------------------------------------------------------------------

export interface X402ClientOptions {
  baseUrl?: string;
  bearerToken?: string;
  defaultMaxPriceMicros?: number;
  sessionBudgetMicros?: number;
  pinPolicy?: X402PinPolicy;
  allowAutoPay?: boolean;
  timeoutMs?: number;
  userAgent?: string;
}

export interface UseCardOptions {
  maxPriceMicros?: number;
  idemKey?: string;
  knownCardPriceMicros?: number;
  timeoutMs?: number;
  signer?: PaymentSigner;
  payerAddress?: string;
  maxTransportRetries?: number;
  reconcileUnknown?: boolean;
  reconcileMaxPolls?: number;
  retryBackoffMs?: number;
  nowTs?: number;
  nonce?: string;
  sleepFn?: (ms: number) => Promise<void>;
}

const defaultSleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

export class X402BazaarClient {
  readonly baseUrl: string;
  readonly #bearerToken: string;
  readonly defaultMaxPriceMicros: number | null;
  readonly sessionBudgetMicros: number | null;
  sessionSpentMicros = 0;
  sessionReservedMicros = 0;
  pinPolicy: X402PinPolicy;
  readonly allowAutoPay: boolean;
  readonly timeoutMs: number;
  readonly userAgent: string;
  readonly #paidIdemKeys = new Set<string>();
  readonly #accountedIdemKeys = new Map<string, number>();
  readonly #unknownLocks = new Map<string, number>();

  constructor(opts: X402ClientOptions = {}) {
    this.baseUrl = validateBaseUrl(opts.baseUrl ?? DEFAULT_BASE_URL);
    this.#bearerToken = X402BazaarClient.#cleanBearer(opts.bearerToken);
    this.defaultMaxPriceMicros =
      opts.defaultMaxPriceMicros !== undefined
        ? validateBudgetMicros(opts.defaultMaxPriceMicros, "defaultMaxPriceMicros")
        : null;
    this.sessionBudgetMicros =
      opts.sessionBudgetMicros !== undefined
        ? validateBudgetMicros(opts.sessionBudgetMicros, "sessionBudgetMicros")
        : null;
    this.pinPolicy = opts.pinPolicy ?? createPinPolicy();
    this.allowAutoPay = Boolean(opts.allowAutoPay ?? false);
    this.timeoutMs = validateTimeoutMs(opts.timeoutMs ?? 30_000, "timeoutMs");
    this.userAgent = opts.userAgent ?? `x402-bazaar-buyer-ts/${SDK_VERSION}`;
  }

  static #cleanBearer(token?: string): string {
    if (token === undefined || token === null) return "";
    if (typeof token !== "string") {
      throw new X402ValidationError("bearerToken must be a string", "invalid_token");
    }
    let tok = token.trim();
    if (tok.toLowerCase().startsWith("bearer ")) tok = tok.slice(7).trim();
    if (/[\r\n\x00\s]/.test(tok)) {
      throw new X402ValidationError("bearerToken contains illegal whitespace/control chars", "invalid_token");
    }
    return tok;
  }

  toString(): string {
    return `X402BazaarClient(baseUrl=${this.baseUrl}, auth=${this.#bearerToken ? "set" : "none"}, sessionSpentMicros=${this.sessionSpentMicros}, sessionReservedMicros=${this.sessionReservedMicros}, allowAutoPay=${this.allowAutoPay})`;
  }

  async #rawRequest(
    method: string,
    path: string,
    opts?: {
      body?: Record<string, unknown>;
      extraHeaders?: Record<string, string>;
      sendAuth?: boolean;
      timeoutMs?: number;
    },
  ): Promise<{ status: number; headers: Record<string, string>; raw: Buffer; sha256: string }> {
    const url = `${this.baseUrl}${path}`;
    const headers: Record<string, string> = {
      "User-Agent": this.userAgent,
      Accept: "application/json",
      Connection: "close",
    };
    if ((opts?.sendAuth ?? true) && this.#bearerToken) {
      headers["Authorization"] = `Bearer ${this.#bearerToken}`;
    }
    if (opts?.extraHeaders) {
      for (const [k, v] of Object.entries(opts.extraHeaders)) {
        if (/[\r\n\x00]/.test(k) || /[\r\n\x00]/.test(v)) {
          throw new X402SecurityError(`header ${k} contains CRLF/null injection`, "header_injection");
        }
        headers[k] = v;
      }
    }
    let bodyStr: string | undefined;
    if (opts?.body !== undefined) {
      bodyStr = JSON.stringify(opts.body, (_k, v) => {
        if (typeof v === "number" && !Number.isFinite(v)) {
          throw new X402ValidationError("request body contains non-finite number (NaN/Infinity)", "invalid_json");
        }
        return v;
      });
      headers["Content-Type"] = "application/json";
    }

    const effTimeoutMs = opts?.timeoutMs === undefined ? this.timeoutMs : validateTimeoutMs(opts.timeoutMs);
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), effTimeoutMs);
    try {
      const resp = await fetch(url, {
        method,
        headers,
        body: bodyStr,
        redirect: "manual",
        signal: ctrl.signal,
      });
      if (resp.status >= 300 && resp.status < 400) {
        await resp.body?.cancel();
        throw new X402SecurityError(
          `HTTP ${resp.status} redirect blocked to protect Authorization/x402 headers`,
          "redirect_blocked",
        );
      }
      const chunks: Uint8Array[] = [];
      let total = 0;
      if (resp.body) {
        const reader = resp.body.getReader();
        try {
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            if (value) {
              total += value.byteLength;
              if (total > MAX_RESPONSE_BYTES) {
                await reader.cancel();
                throw new X402SecurityError(
                  `HTTP response exceeds ${MAX_RESPONSE_BYTES} bytes`,
                  "oversized_response",
                );
              }
              chunks.push(value);
            }
          }
        } finally {
          reader.releaseLock();
        }
      }
      const raw = Buffer.concat(chunks);
      const respHdrs: Record<string, string> = {};
      resp.headers.forEach((v, k) => {
        const lk = k.toLowerCase();
        if (SECURITY_SINGLETON_B64_HEADERS.has(lk)) {
          const trimmed = v.trim();
          if (trimmed && !trimmed.startsWith("{") && trimmed.includes(",")) {
            throw new X402SecurityError(
              `duplicate security header ${k} detected in HTTP response`,
              "duplicate_security_header",
            );
          }
          if (trimmed.startsWith("{") && trimmed.includes("},")) {
            try {
              safeJsonParse(trimmed);
            } catch {
              throw new X402SecurityError(
                `duplicate security header ${k} detected in HTTP response`,
                "duplicate_security_header",
              );
            }
          }
        }
        respHdrs[k] = v;
      });
      return { status: resp.status, headers: respHdrs, raw, sha256: sha256Hex(raw) };
    } finally {
      clearTimeout(timer);
    }
  }

  static #parseJsonObject(raw: Buffer, context: string): Record<string, unknown> {
    let parsed: unknown;
    try {
      parsed = safeJsonParse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
    } catch {
      throw new X402ValidationError(`${context}: invalid JSON response`, "invalid_json");
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new X402ValidationError(`${context}: expected JSON object`, "invalid_json");
    }
    return parsed as Record<string, unknown>;
  }

  static #tryParseErrorBody(raw: Buffer): unknown {
    try {
      return safeJsonParse(raw.toString("utf8"));
    } catch {
      return raw.subarray(0, 256).toString("utf8");
    }
  }

  async getX402Info(pinFromResponse = false, allowPinOverride = false): Promise<X402Descriptor> {
    const { status, raw, sha256 } = await this.#rawRequest("GET", "/x402/info", { sendAuth: false });
    if (status !== 200) {
      throw new X402HttpError(`/x402/info failed (HTTP ${status})`, {
        status,
        body: X402BazaarClient.#tryParseErrorBody(raw),
        rawHttpSha256: sha256,
      });
    }
    const obj = X402BazaarClient.#parseJsonObject(raw, "/x402/info");
    if (!obj["ok"]) {
      throw new X402HttpError("/x402/info returned ok=false", { status, body: obj, rawHttpSha256: sha256 });
    }
    const asset =
      obj["asset"] && typeof obj["asset"] === "object" && !Array.isArray(obj["asset"])
        ? (obj["asset"] as Record<string, unknown>)
        : {};
    const x402Version = validateStrictIntRange(obj["x402Version"] ?? 1, 1, 2, "x402Version");
    const chainId = validateStrictIntRange(obj["chainId"] ?? BASE_MAINNET_CHAIN_ID, 1, MAX_SAFE_MICROS, "chainId");
    const assetDecimals = validateStrictIntRange(asset["decimals"] ?? BASE_MAINNET_USDC_DECIMALS, 0, 18, "decimals");
    const desc: X402Descriptor = {
      enabled: Boolean(obj["enabled"]),
      readiness: String(obj["readiness"] ?? ""),
      x402Version,
      scheme: String(obj["scheme"] ?? "exact").toLowerCase(),
      network: canonicalizeNetwork(String(obj["network"] ?? BASE_MAINNET_NETWORK)),
      chainId,
      assetSymbol: String(asset["symbol"] ?? "USDC"),
      assetDecimals,
      assetContract: normalizeEvmAddress(String(asset["contract"] ?? BASE_MAINNET_USDC_CONTRACT)),
      payTo: normalizeEvmAddress(String(obj["payTo"] ?? obj["deposit_address"] ?? "")),
      minAmountMicros: validateBudgetMicros(obj["minAmountMicros"] ?? 10_000, "minAmountMicros"),
      verifyEndpoint: validateBaseUrl(String(obj["verifyEndpoint"] ?? `${this.baseUrl}/api/wallet/usdc/verify`)),
      trustPolicy:
        obj["trust_policy"] && typeof obj["trust_policy"] === "object"
          ? { ...(obj["trust_policy"] as Record<string, unknown>) }
          : {},
      rawHttpSha256: sha256,
    };
    if (pinFromResponse) {
      if (!desc.enabled || desc.readiness !== "ready") {
        throw new X402SecurityError(
          `refusing to pin /x402/info: enabled=${desc.enabled}, readiness=${desc.readiness}`,
          "x402_not_ready",
        );
      }
      const newPin = createPinPolicy({
        expectedPayTo: desc.payTo,
        expectedNetwork: desc.network,
        expectedChainId: desc.chainId,
        expectedAssetContract: desc.assetContract,
        expectedScheme: desc.scheme,
        maxAuthorizationTtlSec: this.pinPolicy.maxAuthorizationTtlSec,
      });
      const differs =
        newPin.expectedPayTo !== this.pinPolicy.expectedPayTo ||
        newPin.expectedAssetContract !== this.pinPolicy.expectedAssetContract ||
        newPin.expectedNetwork !== this.pinPolicy.expectedNetwork ||
        newPin.expectedChainId !== this.pinPolicy.expectedChainId ||
        newPin.expectedScheme !== this.pinPolicy.expectedScheme;
      if (differs && !allowPinOverride) {
        throw new X402SecurityError(
          "remote /x402/info differs from existing pinPolicy; pass allowPinOverride=true to accept",
          "x402_pin_override_required",
        );
      }
      this.pinPolicy = newPin;
    }
    return desc;
  }

  async findCards(opts?: {
    query?: string;
    gate?: string;
    limit?: number;
    offset?: number;
    compact?: boolean;
  }): Promise<Record<string, unknown>> {
    const lim = validateBudgetMicros(opts?.limit ?? 20, "limit");
    const off = validateBudgetMicros(opts?.offset ?? 0, "offset");
    const params = new URLSearchParams({ limit: String(lim), offset: String(off) });
    if (opts?.query) params.set("q", opts.query);
    if (opts?.gate) params.set("gate", opts.gate);
    if (opts?.compact) params.set("compact", "1");
    const { status, raw, sha256 } = await this.#rawRequest("GET", `/find?${params.toString()}`, { sendAuth: false });
    if (status !== 200) {
      throw new X402HttpError(`/find failed (HTTP ${status})`, {
        status,
        body: X402BazaarClient.#tryParseErrorBody(raw),
        rawHttpSha256: sha256,
      });
    }
    const obj = X402BazaarClient.#parseJsonObject(raw, "/find");
    return { ...obj, raw_http_sha256: sha256 };
  }

  async getCard(cardId: string): Promise<Record<string, unknown>> {
    const cid = validateCardId(cardId);
    const { status, raw, sha256 } = await this.#rawRequest("GET", `/card/${encodeURIComponent(cid)}`, {
      sendAuth: false,
    });
    if (status !== 200) {
      throw new X402HttpError(`/card/${cid} failed (HTTP ${status})`, {
        status,
        body: X402BazaarClient.#tryParseErrorBody(raw),
        rawHttpSha256: sha256,
      });
    }
    const obj = X402BazaarClient.#parseJsonObject(raw, `/card/${cid}`);
    return { ...obj, raw_http_sha256: sha256 };
  }

  async getReceipt(runId: string): Promise<Record<string, unknown>> {
    const rid = validateRunId(runId);
    const { status, raw, sha256 } = await this.#rawRequest("GET", `/receipt/${encodeURIComponent(rid)}`, {
      sendAuth: true,
    });
    if (status !== 200) {
      throw new X402HttpError(`/receipt/${rid} failed (HTTP ${status})`, {
        status,
        body: X402BazaarClient.#tryParseErrorBody(raw),
        rawHttpSha256: sha256,
      });
    }
    const obj = X402BazaarClient.#parseJsonObject(raw, `/receipt/${rid}`);
    return { ...obj, raw_http_sha256: sha256 };
  }

  async reconcileReceipt(
    runId: string,
    opts: {
      idemKey: string;
      maxPolls?: number;
      baseDelayMs?: number;
      maxDelayMs?: number;
      sleepFn?: (ms: number) => Promise<void>;
    },
  ): Promise<ReconcileResult> {
    const rid = validateRunId(runId);
    const key = validateIdemKey(opts.idemKey);
    const pollsCap = validateStrictIntRange(opts.maxPolls ?? 6, 1, 30, "maxPolls");
    const baseDelay = validateNonNegDelayMs(opts.baseDelayMs ?? 250, "baseDelayMs");
    const maxDelay = validateNonNegDelayMs(opts.maxDelayMs ?? 4000, "maxDelayMs");
    const sleep = opts.sleepFn ?? defaultSleep;

    let lastObj: Record<string, unknown> = {};
    let lastSha = "";
    for (let attempt = 1; attempt <= pollsCap; attempt++) {
      try {
        const obj = await this.getReceipt(rid);
        lastObj = obj;
        lastSha = String(obj["raw_http_sha256"] ?? "");
        const recNode =
          obj["receipt"] && typeof obj["receipt"] === "object" && !Array.isArray(obj["receipt"])
            ? (obj["receipt"] as Record<string, unknown>)
            : obj["run"] && typeof obj["run"] === "object" && !Array.isArray(obj["run"])
              ? (obj["run"] as Record<string, unknown>)
              : obj;
        const recRunId = String(recNode["run_id"] ?? "").trim();
        if (recRunId && recRunId !== rid) {
          throw new X402SecurityError(
            `receipt run_id mismatch: expected ${rid}, got ${recRunId}`,
            "receipt_run_id_mismatch",
          );
        }
        const recIdem = String(recNode["idem_key"] ?? "").trim();
        if (recIdem && recIdem !== key) {
          throw new X402SecurityError(
            `receipt idem_key mismatch: expected ${key}, got ${recIdem}`,
            "receipt_idem_key_mismatch",
          );
        }
        const outcome = String(recNode["outcome"] ?? recNode["status"] ?? "unknown").toLowerCase();
        if (outcome === "ok" || outcome === "fail") {
          const recCharge = extractNonNegMicros(recNode, ["charged_micros", "paid_micros"], 0);
          this.#settleReconciledUnknownLock(key, recCharge.present ? recCharge.value : 0);
          return {
            runId: rid,
            idemKey: key,
            outcome,
            reconciled: true,
            polls: attempt,
            receipt: recNode,
            rawHttpSha256: lastSha,
          };
        }
      } catch (err) {
        if (err instanceof X402SecurityError || err instanceof X402ValidationError) {
          throw err;
        }
        if (err instanceof X402HttpError && (err.status === 400 || err.status === 401 || err.status === 403)) {
          throw err;
        }
      }
      if (attempt < pollsCap) {
        const delay = Math.min(maxDelay, baseDelay * 2 ** (attempt - 1));
        if (delay > 0) await sleep(delay);
      }
    }
    return {
      runId: rid,
      idemKey: key,
      outcome: "unknown",
      reconciled: false,
      polls: pollsCap,
      receipt: lastObj,
      rawHttpSha256: lastSha,
    };
  }

  #reserveSessionBudget(cap: number, knownPrice: number | null): { effectiveCap: number; reservedAmt: number } {
    if (this.sessionBudgetMicros === null) {
      if (knownPrice !== null && knownPrice > cap) {
        throw new BudgetCapExceededError(
          `Known card price (${knownPrice} micros) exceeds maxPriceMicros (${cap} micros); aborted pre-flight`,
          { requiredMicros: knownPrice, maxPriceMicros: cap },
        );
      }
      return { effectiveCap: cap, reservedAmt: 0 };
    }
    const remaining = Math.max(0, this.sessionBudgetMicros - this.sessionSpentMicros - this.sessionReservedMicros);
    const effectiveCap = Math.min(cap, remaining);
    if (knownPrice !== null && knownPrice > effectiveCap) {
      throw new BudgetCapExceededError(
        `Known card price (${knownPrice} micros) exceeds remaining session/call cap (${effectiveCap} micros); aborted pre-flight`,
        { requiredMicros: knownPrice, maxPriceMicros: effectiveCap },
      );
    }
    const reservedAmt = knownPrice !== null ? knownPrice : effectiveCap;
    this.sessionReservedMicros += reservedAmt;
    return { effectiveCap, reservedAmt };
  }

  #settleReconciledUnknownLock(idemKey: string, chargedMicros: number): void {
    if (!this.#unknownLocks.has(idemKey)) return;
    const priorLock = this.#unknownLocks.get(idemKey) ?? 0;
    this.#unknownLocks.delete(idemKey);
    if (this.sessionBudgetMicros !== null && priorLock > 0) {
      this.sessionReservedMicros = Math.max(0, this.sessionReservedMicros - priorLock);
    }
    if (chargedMicros > 0 && !this.#accountedIdemKeys.has(idemKey)) {
      this.#accountedIdemKeys.set(idemKey, chargedMicros);
      this.sessionSpentMicros += chargedMicros;
    }
  }

  #settleSessionBudget(params: {
    idemKey: string;
    reservedAmt: number;
    outcome: string;
    chargedMicros: number;
    signedX402Amount: number;
  }): number | null {
    const { idemKey, reservedAmt, outcome, chargedMicros, signedX402Amount } = params;
    const priorAccounted = this.#accountedIdemKeys.get(idemKey) ?? null;
    if (this.sessionBudgetMicros === null) {
      if (outcome === "unknown") {
        if (priorAccounted === null) {
          const lockAmt = Math.max(chargedMicros, signedX402Amount);
          const prev = this.#unknownLocks.get(idemKey) ?? 0;
          this.#unknownLocks.set(idemKey, Math.max(prev, lockAmt));
        }
        return priorAccounted;
      }
      this.#unknownLocks.delete(idemKey);
      if (chargedMicros > 0 && priorAccounted === null) {
        this.#accountedIdemKeys.set(idemKey, chargedMicros);
        this.sessionSpentMicros += chargedMicros;
      }
      return priorAccounted;
    }
    this.sessionReservedMicros = Math.max(0, this.sessionReservedMicros - reservedAmt);
    if (outcome === "unknown") {
      const lockAmt =
        signedX402Amount > 0 ? Math.max(chargedMicros, signedX402Amount) : Math.max(chargedMicros, reservedAmt);
      if (priorAccounted === null) {
        const prevLock = this.#unknownLocks.get(idemKey) ?? 0;
        if (lockAmt > prevLock) {
          this.#unknownLocks.set(idemKey, lockAmt);
          this.sessionReservedMicros += lockAmt - prevLock;
        } else if (!this.#unknownLocks.has(idemKey)) {
          this.#unknownLocks.set(idemKey, prevLock);
        }
      }
      return priorAccounted;
    }
    const prevLock = this.#unknownLocks.get(idemKey) ?? 0;
    if (prevLock > 0) {
      this.sessionReservedMicros = Math.max(0, this.sessionReservedMicros - prevLock);
    }
    this.#unknownLocks.delete(idemKey);
    // NEVER trust server-asserted idempotent_replay unless THIS client already accounted idemKey!
    if (chargedMicros > 0 && priorAccounted === null) {
      this.#accountedIdemKeys.set(idemKey, chargedMicros);
      this.sessionSpentMicros += chargedMicros;
    }
    return priorAccounted;
  }

  #releaseReservation(reservedAmt: number, lockSignedAmt = 0, idemKey = ""): void {
    if (this.sessionBudgetMicros === null) {
      if (idemKey && lockSignedAmt > 0 && !this.#accountedIdemKeys.has(idemKey)) {
        const prev = this.#unknownLocks.get(idemKey) ?? 0;
        this.#unknownLocks.set(idemKey, Math.max(prev, lockSignedAmt));
      }
      return;
    }
    this.sessionReservedMicros = Math.max(0, this.sessionReservedMicros - reservedAmt);
    if (lockSignedAmt > 0) {
      if (idemKey) {
        if (!this.#accountedIdemKeys.has(idemKey)) {
          const prevLock = this.#unknownLocks.get(idemKey) ?? 0;
          if (lockSignedAmt > prevLock) {
            this.#unknownLocks.set(idemKey, lockSignedAmt);
            this.sessionReservedMicros += lockSignedAmt - prevLock;
          }
        }
      } else {
        this.sessionReservedMicros += lockSignedAmt;
      }
    }
  }

  async useCard(
    cardId: string,
    inputs: Record<string, unknown> = {},
    opts: UseCardOptions = {},
  ): Promise<InvokeResult> {
    const cid = validateCardId(cardId);
    if (!inputs || typeof inputs !== "object" || Array.isArray(inputs)) {
      throw new X402ValidationError("inputs must be a plain object", "invalid_inputs");
    }
    const rawCap = opts.maxPriceMicros === undefined ? this.defaultMaxPriceMicros : opts.maxPriceMicros;
    if (rawCap === null || rawCap === undefined) {
      throw new X402ValidationError(
        "maxPriceMicros is mandatory (pass per-call or set defaultMaxPriceMicros)",
        "missing_budget_cap",
      );
    }
    const cap = validateBudgetMicros(rawCap, "maxPriceMicros");
    const knownPrice =
      opts.knownCardPriceMicros !== undefined
        ? validateBudgetMicros(opts.knownCardPriceMicros, "knownCardPriceMicros")
        : null;
    const effTimeoutMs = opts.timeoutMs === undefined ? this.timeoutMs : validateTimeoutMs(opts.timeoutMs);
    const retriesCap = validateStrictIntRange(opts.maxTransportRetries ?? 2, 0, 5, "maxTransportRetries");
    const reconcilePolls = validateStrictIntRange(opts.reconcileMaxPolls ?? 6, 1, 30, "reconcileMaxPolls");
    const backoffMs = validateNonNegDelayMs(opts.retryBackoffMs ?? 200, "retryBackoffMs");
    const sleep = opts.sleepFn ?? defaultSleep;

    const stableIdem = validateIdemKey(opts.idemKey);
    const path = `/use/${encodeURIComponent(cid)}`;
    const expectedResource = `${this.baseUrl}${path}`;

    // Synchronous reservation BEFORE any await (immediately guarded by try/finally)
    const reservation = this.#reserveSessionBudget(cap, knownPrice);
    const effectiveCap = reservation.effectiveCap;
    let reservedAmt = reservation.reservedAmt;
    let paidRetryUsed = false;
    let signedX402Amount = 0;
    let signedValidBefore = 0;
    let sawUnknownExposure = 0;
    let transportAttempts = 0;
    let settledLedger = false;

    try {
      const body: Record<string, unknown> = {
        input: { ...inputs },
        idem_key: stableIdem,
        max_price_micros: effectiveCap,
        max_cost_micros: effectiveCap,
        timeout_sec: Math.min(60, Math.max(1, effTimeoutMs / 1000)),
      };
      let extraHeaders: Record<string, string> = { "Idempotency-Key": stableIdem };
      for (;;) {
        transportAttempts += 1;
        let resp: { status: number; headers: Record<string, string>; raw: Buffer; sha256: string };
        try {
          resp = await this.#rawRequest("POST", path, {
            body,
            extraHeaders,
            sendAuth: true,
            timeoutMs: effTimeoutMs,
          });
        } catch (err) {
          if (err instanceof X402BuyerError) throw err;
          const canRetry =
            transportAttempts <= retriesCap &&
            (!paidRetryUsed || Math.floor(Date.now() / 1000) < signedValidBefore - 2);
          if (canRetry) {
            const delay = backoffMs * 2 ** (transportAttempts - 1);
            if (delay > 0) await sleep(delay);
            continue;
          }
          throw new X402BuyerError(
            `transport failed after ${transportAttempts} attempts (idemKey=${stableIdem}): ${String(err)}`,
            "transport_error",
          );
        }

        if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
          const canRetry =
            transportAttempts <= retriesCap &&
            (!paidRetryUsed || Math.floor(Date.now() / 1000) < signedValidBefore - 2);
          if (canRetry) {
            const delay = backoffMs * 2 ** (transportAttempts - 1);
            if (delay > 0) await sleep(delay);
            continue;
          }
          throw new X402HttpError(
            `POST ${path} failed with HTTP ${resp.status} after ${transportAttempts} attempts`,
            {
              status: resp.status,
              body: X402BazaarClient.#tryParseErrorBody(resp.raw),
              rawHttpSha256: resp.sha256,
              code: "gateway_unavailable",
            },
          );
        }

        if (resp.status === 402) {
          const challenge = parseHttp402Challenge(resp.headers, resp.raw);
          if (challenge.protocol === "bazaar_native_402") {
            if (
              (challenge.errorCode === "exceeds_max_price_micros" ||
                challenge.errorCode === "exceeds_max_cost_micros" ||
                challenge.errorCode === "stale_price" ||
                challenge.errorCode === "price_changed") &&
              challenge.cardPriceMicros !== null
            ) {
              throw new BudgetCapExceededError(challenge.message, {
                requiredMicros: challenge.cardPriceMicros,
                maxPriceMicros: effectiveCap,
                challenge,
                code: challenge.errorCode,
              });
            }
            throw new PaymentRequiredError(challenge.message, challenge, challenge.errorCode);
          }

          const reqEntry = selectVerifiedRequirement(challenge, {
            maxPriceMicros: effectiveCap,
            pinPolicy: this.pinPolicy,
            expectedResource,
          });
          if (!this.allowAutoPay || !opts.signer || !opts.payerAddress) {
            throw new PaymentRequiredError(
              `HTTP 402 x402 v${challenge.x402Version} payment required (${reqEntry.amountMicros} micros USDC to ${reqEntry.payTo})`,
              challenge,
            );
          }
          if (paidRetryUsed || this.#paidIdemKeys.has(stableIdem)) {
            throw new PaymentRequiredError(
              `Refusing duplicate x402 payment retry for idemKey=${stableIdem}`,
              challenge,
              "duplicate_payment_blocked",
            );
          }
          if (this.sessionBudgetMicros !== null && reqEntry.amountMicros > reservedAmt) {
            const delta = reqEntry.amountMicros - reservedAmt;
            const available = Math.max(0, this.sessionBudgetMicros - this.sessionSpentMicros - this.sessionReservedMicros);
            if (delta > available) {
              throw new BudgetCapExceededError(
                `Live x402 amount (${reqEntry.amountMicros} micros) exceeds remaining session budget (${reservedAmt + available} micros) after stale price estimate (${reservedAmt} micros); aborted before signing`,
                {
                  requiredMicros: reqEntry.amountMicros,
                  maxPriceMicros: reservedAmt + available,
                  challenge,
                  code: "exceeds_session_budget_stale_price",
                },
              );
            }
            this.sessionReservedMicros += delta;
            reservedAmt += delta;
          }
          this.#paidIdemKeys.add(stableIdem);
          let built: Awaited<ReturnType<typeof buildX402PaymentHeader>>;
          try {
            built = await buildX402PaymentHeader({
              requirement: reqEntry,
              x402Version: challenge.x402Version,
              payerAddress: opts.payerAddress,
              maxPriceMicros: effectiveCap,
              signer: opts.signer,
              pinPolicy: this.pinPolicy,
              nowTs: opts.nowTs,
              nonce: opts.nonce,
              verifySignature: true,
            });
          } catch (err) {
            this.#paidIdemKeys.delete(stableIdem);
            throw err;
          }
          extraHeaders = {
            "Idempotency-Key": stableIdem,
            [built.headerName]: built.headerValue,
          };
          paidRetryUsed = true;
          signedX402Amount = reqEntry.amountMicros;
          signedValidBefore = built.authorization.validBefore;
          transportAttempts = 0;
          continue;
        }

        if (resp.status !== 200 && resp.status !== 201 && resp.status !== 409) {
          const errBody = X402BazaarClient.#tryParseErrorBody(resp.raw);
          const errRec = errBody && typeof errBody === "object" ? (errBody as Record<string, unknown>) : null;
          throw new X402HttpError(
            `POST ${path} failed with HTTP ${resp.status}: ${String(errRec?.["error"] ?? errBody)}`,
            {
              status: resp.status,
              body: errBody,
              rawHttpSha256: resp.sha256,
              code: String(errRec?.["code"] ?? "http_error"),
            },
          );
        }

        const obj = X402BazaarClient.#parseJsonObject(resp.raw, `POST ${path}`);
        let outcome = String(obj["outcome"] ?? obj["status"] ?? (obj["ok"] ? "ok" : "fail")).toLowerCase();
        const runId = String(obj["run_id"] ?? "");
        let charged = extractNonNegMicros(obj, ["charged_micros", "paid_micros"], 0).value;
        let reconciled = false;
        let reconcilePollsUsed = 0;
        let output: unknown = obj["output"];
        let receiptSig = String(obj["receipt_sig"] ?? "");
        let finalSha = resp.sha256;
        const paymentResponse = parsePaymentResponseHeader(resp.headers);

        // CRITICAL RULE: on outcome === "unknown", NEVER re-send POST /use; reconcile via GET /receipt/{runId}
        if (outcome === "unknown" && (opts.reconcileUnknown ?? true) && runId) {
          sawUnknownExposure =
            signedX402Amount > 0 ? Math.max(charged, signedX402Amount) : Math.max(charged, reservedAmt);
          const rec = await this.reconcileReceipt(runId, {
            idemKey: stableIdem,
            maxPolls: reconcilePolls,
            baseDelayMs: backoffMs,
            sleepFn: sleep,
          });
          reconciled = rec.reconciled;
          reconcilePollsUsed = rec.polls;
          outcome = rec.outcome;
          if (rec.reconciled) {
            const recCharge = extractNonNegMicros(rec.receipt, ["charged_micros", "paid_micros"], 0);
            if (recCharge.present) charged = recCharge.value;
            if ("output" in rec.receipt) output = rec.receipt["output"];
            if (rec.receipt["receipt_sig"]) receiptSig = String(rec.receipt["receipt_sig"]);
            if (rec.rawHttpSha256) finalSha = rec.rawHttpSha256;
          }
        }

        const priorAccounted = this.#settleSessionBudget({
          idemKey: stableIdem,
          reservedAmt,
          outcome,
          chargedMicros: charged,
          signedX402Amount,
        });
        settledLedger = true;

        const allowedCharge = priorAccounted !== null ? priorAccounted : effectiveCap;
        if (charged > allowedCharge) {
          throw new BudgetCapExceededError(
            `Server reported charged_micros (${charged}) exceeding allowed cap (${allowedCharge})`,
            { requiredMicros: charged, maxPriceMicros: allowedCharge, code: "server_overcharge_detected" },
          );
        }

        return {
          ok: outcome === "ok" || outcome === "recipe",
          cardId: String(obj["card_id"] ?? cid),
          idemKey: stableIdem,
          runId,
          outcome,
          chargedMicros: charged,
          idempotentReplay: Boolean(obj["idempotent_replay"] ?? false),
          reconciled,
          reconcilePolls: reconcilePollsUsed,
          output,
          receiptSig,
          paymentResponse,
          rawHttpSha256: finalSha,
          rawResponse: obj,
        };
      }
    } finally {
      if (!settledLedger) {
        const lockAmt = Math.max(paidRetryUsed ? signedX402Amount : 0, sawUnknownExposure);
        this.#releaseReservation(reservedAmt, lockAmt, stableIdem);
      }
    }
  }
}
