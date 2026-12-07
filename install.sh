#!/usr/bin/env sh
# Causal Bazaar 1-line zero-dependency installer (POSIX sh).
# Works both piped (`curl -fsSL https://store-v2.206.189.67.53.sslip.io/install.sh | sh`)
# and from a local checkout (`sh install.sh` or `bash install.sh`).
set -eu

STORE_URL="${BAZAAR_STORE_URL:-https://store-v2.206.189.67.53.sslip.io}"
RAW_BASE_URL="${BAZAAR_RAW_BASE_URL:-https://raw.githubusercontent.com/pjrpjr/causal-bazaar/main}"
KEYRING_DIR="${BAZAAR_KEYRING_DIR:-$HOME/.causal-store-v2}"
BIN_DIR="${BAZAAR_BIN_DIR:-$HOME/.local/bin}"
HERMES_DIR="${BAZAAR_HERMES_DIR:-$HOME/.hermes}"
CLAUDE_DIR="${BAZAAR_CLAUDE_DIR:-$HOME/.claude}"
CODEX_DIR="${BAZAAR_CODEX_DIR:-$HOME/.codex}"
CURSOR_DIR="${BAZAAR_CURSOR_DIR:-$HOME/.cursor}"
ANTIGRAVITY_DIR="${BAZAAR_ANTIGRAVITY_DIR:-$HOME/.gemini/config}"
AGENTS_DIR="${BAZAAR_AGENTS_DIR:-$HOME/.agents}"

EXPLICIT_CLAUDE_DIR=0
EXPLICIT_CODEX_DIR=0
EXPLICIT_CURSOR_DIR=0
EXPLICIT_ANTIGRAVITY_DIR=0
EXPLICIT_AGENTS_DIR=0
ALL_AGENTS=0
DRY_RUN=0
RUN_LOGIN=0
SKIP_HERMES=0
SKIP_AGENT_SKILLS=0
CONTAINER_MODE=0
TOKEN_INLINE=""
TOKEN_FILE=""
TOKEN_STDIN=0
ALLOW_IN_GIT=0
TMP_BUNDLE=""

cleanup() {
  if [ -n "${TMP_BUNDLE}" ] && [ -d "${TMP_BUNDLE}" ]; then
    rm -rf "${TMP_BUNDLE}"
  fi
}
trap cleanup EXIT INT TERM

usage() {
  cat <<'EOF'
Usage:
  curl -fsSL https://store-v2.206.189.67.53.sslip.io/install.sh | sh
  curl -fsSL https://store-v2.206.189.67.53.sslip.io/install.sh | sh -s -- [options]
  sh ./install.sh [options]

Options:
  --store-url <url>        Causal Bazaar URL (default: https://store-v2.206.189.67.53.sslip.io)
  --raw-base-url <url>     Remote bundle raw base URL when piped via curl | sh
  --keyring-dir <dir>      0600 keyring & runtime directory (default: ~/.causal-store-v2)
  --bin-dir <dir>          Directory for `bazaar` CLI symlink (default: ~/.local/bin)
  --antigravity-dir <dir>  Antigravity config root (default: ~/.gemini/config)
  --agents-dir <dir>       Shared ~/.agents root (default: ~/.agents)
  --claude-dir <dir>       Claude Code root directory (default: ~/.claude)
  --codex-dir <dir>        Codex root directory (default: ~/.codex)
  --cursor-dir <dir>       Cursor root directory (default: ~/.cursor)
  --hermes-dir <dir>       Hermes root directory (default: ~/.hermes)
  --all-agents             Inject SKILL.md into Antigravity, Claude, Codex & Cursor unconditionally
  --container              Headless container setup: install CLI + skills, skip interactive prompts
  --token <token>          Quietly install buyer token into 0600 <keyring-dir>/buyer_key
  --token-file <path>      Quietly install buyer token from <path> into 0600 <keyring-dir>/buyer_key
  --token-stdin            Quietly read buyer token from stdin into 0600 <keyring-dir>/buyer_key
  --allow-in-git           Bypass check blocking keyring creation inside a Git working tree
  --skip-hermes            Skip installing ~/.hermes/skills/causal-bazaar/{SKILL.md,bazaar_cli.py}
  --skip-agent-skills      Skip installing Antigravity/Claude/Codex/Cursor SKILL.md bundles
  --login                  Immediately launch `bazaar login` after installation
  --dry-run                Print planned actions without modifying any files
  -h, --help               Show this help message
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --store-url)
      STORE_URL="$2"
      shift 2
      ;;
    --raw-base-url)
      RAW_BASE_URL="$2"
      shift 2
      ;;
    --keyring-dir)
      KEYRING_DIR="$2"
      shift 2
      ;;
    --bin-dir)
      BIN_DIR="$2"
      shift 2
      ;;
    --antigravity-dir)
      ANTIGRAVITY_DIR="$2"
      EXPLICIT_ANTIGRAVITY_DIR=1
      shift 2
      ;;
    --agents-dir)
      AGENTS_DIR="$2"
      EXPLICIT_AGENTS_DIR=1
      shift 2
      ;;
    --hermes-dir)
      HERMES_DIR="$2"
      shift 2
      ;;
    --claude-dir)
      CLAUDE_DIR="$2"
      EXPLICIT_CLAUDE_DIR=1
      shift 2
      ;;
    --codex-dir)
      CODEX_DIR="$2"
      EXPLICIT_CODEX_DIR=1
      shift 2
      ;;
    --cursor-dir)
      CURSOR_DIR="$2"
      EXPLICIT_CURSOR_DIR=1
      shift 2
      ;;
    --all-agents)
      ALL_AGENTS=1
      shift
      ;;
    --container)
      CONTAINER_MODE=1
      shift
      ;;
    --token)
      TOKEN_INLINE="$2"
      shift 2
      ;;
    --token-file)
      TOKEN_FILE="$2"
      shift 2
      ;;
    --token-stdin)
      TOKEN_STDIN=1
      shift
      ;;
    --allow-in-git)
      ALLOW_IN_GIT=1
      shift
      ;;
    --skip-hermes)
      SKIP_HERMES=1
      shift
      ;;
    --skip-agent-skills)
      SKIP_AGENT_SKILLS=1
      shift
      ;;
    --login)
      RUN_LOGIN=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '%s\n' "[causal-bazaar install] Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

TOKEN_SOURCES=0
if [ -n "${TOKEN_INLINE}" ]; then TOKEN_SOURCES=$((TOKEN_SOURCES + 1)); fi
if [ -n "${TOKEN_FILE}" ]; then TOKEN_SOURCES=$((TOKEN_SOURCES + 1)); fi
if [ "${TOKEN_STDIN}" -eq 1 ]; then TOKEN_SOURCES=$((TOKEN_SOURCES + 1)); fi
if [ "${TOKEN_SOURCES}" -gt 1 ]; then
  printf '%s\n' "[causal-bazaar install] ERROR: pass at most one of --token, --token-file, or --token-stdin." >&2
  exit 2
fi

if ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' "[causal-bazaar install] ERROR: python3 (3.12+) is required." >&2
  exit 1
fi

STORE_URL="${STORE_URL%/}"
RAW_BASE_URL="${RAW_BASE_URL%/}"
KR_BIN_DIR="${KEYRING_DIR}/bin"
ENV_SH="${KEYRING_DIR}/env.sh"
BUYER_KEY="${KEYRING_DIR}/buyer_key"
SEAT_KEY="${KEYRING_DIR}/edge_seat_key"

HERMES_SKILL_DIR="${HERMES_DIR}/skills/causal-bazaar"
CLAUDE_SKILL_DIR="${CLAUDE_DIR}/skills/causal-bazaar"
CODEX_SKILL_DIR="${CODEX_DIR}/skills/causal-bazaar"
CURSOR_SKILL_DIR="${CURSOR_DIR}/skills/causal-bazaar"
ANTIGRAVITY_SKILL_DIR="${ANTIGRAVITY_DIR}/skills/causal-bazaar"
AGENTS_SKILL_DIR="${AGENTS_DIR}/skills/causal-bazaar"

# Determine whether running from a local repo checkout or standalone (`curl ... | sh`).
BUNDLE_MODE="remote"
SCRIPT_DIR=""
if [ -f "$0" ]; then
  _cand_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || true)"
  if [ -n "${_cand_dir}" ] \
    && [ -f "${_cand_dir}/cli/bazaar.py" ] \
    && [ -f "${_cand_dir}/bridge/bazaar_edge_hand.py" ] \
    && [ -f "${_cand_dir}/integrations/mcp/mcp_stdio_bridge.py" ] \
    && [ -f "${_cand_dir}/integrations/hermes/SKILL.md" ] \
    && [ -f "${_cand_dir}/SKILL.md" ]; then
    BUNDLE_MODE="local"
    SCRIPT_DIR="${_cand_dir}"
  fi
fi

# Auto-detect installed coding agents (without polluting host $HOME when a test overrides claude/codex dirs).
CUSTOM_ISOLATED_TEST=0
if [ "${EXPLICIT_CLAUDE_DIR}" -eq 1 ] || [ "${EXPLICIT_CODEX_DIR}" -eq 1 ]; then
  CUSTOM_ISOLATED_TEST=1
fi

INJECT_ANTIGRAVITY=0
INJECT_AGENTS=0
INJECT_CURSOR=0
INJECT_CLAUDE=1
INJECT_CODEX=1

if [ "${ALL_AGENTS}" -eq 1 ]; then
  INJECT_ANTIGRAVITY=1
  INJECT_CURSOR=1
  if [ -d "${AGENTS_DIR}" ] || [ "${EXPLICIT_AGENTS_DIR}" -eq 1 ]; then
    INJECT_AGENTS=1
  fi
else
  if [ "${EXPLICIT_ANTIGRAVITY_DIR}" -eq 1 ]; then
    INJECT_ANTIGRAVITY=1
  elif [ "${CUSTOM_ISOLATED_TEST}" -eq 0 ]; then
    if [ -d "${ANTIGRAVITY_DIR}" ] || [ -d "$HOME/.gemini" ] || command -v agy >/dev/null 2>&1; then
      INJECT_ANTIGRAVITY=1
    fi
  fi
  if [ "${EXPLICIT_AGENTS_DIR}" -eq 1 ]; then
    INJECT_AGENTS=1
  elif [ "${CUSTOM_ISOLATED_TEST}" -eq 0 ] && [ -d "${AGENTS_DIR}" ]; then
    INJECT_AGENTS=1
  fi
  if [ "${EXPLICIT_CURSOR_DIR}" -eq 1 ]; then
    INJECT_CURSOR=1
  elif [ "${CUSTOM_ISOLATED_TEST}" -eq 0 ]; then
    if [ -d "${CURSOR_DIR}" ] || [ -d "/Applications/Cursor.app" ] || command -v cursor >/dev/null 2>&1; then
      INJECT_CURSOR=1
    fi
  fi
fi

if [ "${ALLOW_IN_GIT}" -eq 0 ]; then
  _chk="${KEYRING_DIR}"
  while [ -n "${_chk}" ] && [ "${_chk}" != "/" ] && [ "${_chk}" != "." ]; do
    if [ -e "${_chk}/.git" ]; then
      printf '%s\n' "[causal-bazaar install] ERROR: refusing to create keyring inside Git working tree (${_chk}); keep 0600 keys outside repos (use ~/.causal-store-v2)." >&2
      exit 2
    fi
    _next="$(dirname -- "${_chk}")"
    if [ "${_next}" = "${_chk}" ]; then
      break
    fi
    _chk="${_next}"
  done
fi

if [ "${DRY_RUN}" -eq 1 ]; then
  printf '%s\n' "[causal-bazaar install] DRY RUN (no files modified):"
  printf '%s\n' "  0. Bundle source: ${BUNDLE_MODE} ($(if [ "${BUNDLE_MODE}" = "local" ]; then printf '%s' "${SCRIPT_DIR}"; else printf '%s' "${RAW_BASE_URL}"; fi))"
  printf '%s\n' "  1. Create 0700 keyring dir: ${KEYRING_DIR}"
  printf '%s\n' "  2. Install CLI, 10s Edge Bridge & Stdio MCP Bridge -> ${KR_BIN_DIR}/{bazaar,bazaar_edge_hand.py,mcp_stdio_bridge.py}"
  printf '%s\n' "  3. Link executable -> ${BIN_DIR}/bazaar"
  printf '%s\n' "  4. Write 0600 env helper -> ${ENV_SH} (STORE_URL=${STORE_URL})"
  if [ "${TOKEN_SOURCES}" -eq 1 ]; then
    printf '%s\n' "  4b. Install 0600 buyer token quietly -> ${BUYER_KEY}"
  fi
  if [ "${SKIP_HERMES}" -eq 0 ]; then
    printf '%s\n' "  5. Install Ambient Hermes Skill -> ${HERMES_SKILL_DIR}/{SKILL.md,bazaar_cli.py}"
  fi
  if [ "${SKIP_AGENT_SKILLS}" -eq 0 ]; then
    _targets="${CLAUDE_SKILL_DIR}/SKILL.md, ${CODEX_SKILL_DIR}/SKILL.md"
    if [ "${INJECT_ANTIGRAVITY}" -eq 1 ]; then _targets="${_targets}, ${ANTIGRAVITY_SKILL_DIR}/SKILL.md"; fi
    if [ "${INJECT_AGENTS}" -eq 1 ]; then _targets="${_targets}, ${AGENTS_SKILL_DIR}/SKILL.md"; fi
    if [ "${INJECT_CURSOR}" -eq 1 ]; then _targets="${_targets}, ${CURSOR_SKILL_DIR}/SKILL.md"; fi
    printf '%s\n' "  6. Inject Agent SKILL.md -> ${_targets}"
  fi
  exit 0
fi

fetch_remote_file() {
  _rel="$1"
  _dest="$2"
  _url="${RAW_BASE_URL}/${_rel}"
  mkdir -p "$(dirname -- "${_dest}")"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 2 --connect-timeout 10 --max-time 30 "${_url}" -o "${_dest}"
  else
    python3 -c '
import sys, urllib.request
url, dest = sys.argv[1], sys.argv[2]
req = urllib.request.Request(url, headers={"User-Agent": "causal-bazaar-installer/2.2.0"})
with urllib.request.urlopen(req, timeout=30) as resp:
    data = resp.read()
if not data:
    raise SystemExit("empty response from " + url)
with open(dest, "wb") as fh:
    fh.write(data)
' "${_url}" "${_dest}"
  fi
  if [ ! -s "${_dest}" ]; then
    printf '%s\n' "[causal-bazaar install] ERROR: downloaded empty file from ${_url}" >&2
    exit 1
  fi
}

if [ "${BUNDLE_MODE}" = "remote" ]; then
  TMP_BUNDLE="$(mktemp -d "${TMPDIR:-/tmp}/causal-bazaar-install.XXXXXX")"
  SCRIPT_DIR="${TMP_BUNDLE}"
  fetch_remote_file "cli/bazaar.py" "${SCRIPT_DIR}/cli/bazaar.py"
  fetch_remote_file "bridge/bazaar_edge_hand.py" "${SCRIPT_DIR}/bridge/bazaar_edge_hand.py"
  fetch_remote_file "integrations/mcp/mcp_stdio_bridge.py" "${SCRIPT_DIR}/integrations/mcp/mcp_stdio_bridge.py"
  fetch_remote_file "integrations/hermes/SKILL.md" "${SCRIPT_DIR}/integrations/hermes/SKILL.md"
  fetch_remote_file "SKILL.md" "${SCRIPT_DIR}/SKILL.md"
fi

SRC_CLI="${SCRIPT_DIR}/cli/bazaar.py"
SRC_BRIDGE="${SCRIPT_DIR}/bridge/bazaar_edge_hand.py"
SRC_STDIO_BRIDGE="${SCRIPT_DIR}/integrations/mcp/mcp_stdio_bridge.py"
SRC_HERMES_SKILL="${SCRIPT_DIR}/integrations/hermes/SKILL.md"
SRC_UNIVERSAL_SKILL="${SCRIPT_DIR}/SKILL.md"

for _req_file in "${SRC_CLI}" "${SRC_BRIDGE}" "${SRC_STDIO_BRIDGE}" "${SRC_HERMES_SKILL}" "${SRC_UNIVERSAL_SKILL}"; do
  if [ ! -f "${_req_file}" ]; then
    printf '%s\n' "[causal-bazaar install] ERROR: missing bundle file: ${_req_file}" >&2
    exit 1
  fi
done

RAW_BUYER_TOKEN=""
if [ -n "${TOKEN_INLINE}" ]; then
  RAW_BUYER_TOKEN="${TOKEN_INLINE}"
elif [ -n "${TOKEN_FILE}" ]; then
  if [ ! -f "${TOKEN_FILE}" ]; then
    printf '%s\n' "[causal-bazaar install] ERROR: --token-file not found: ${TOKEN_FILE}" >&2
    exit 1
  fi
  RAW_BUYER_TOKEN="$(python3 -c 'import sys; from pathlib import Path; print(Path(sys.argv[1]).read_text(encoding="utf-8").strip())' "${TOKEN_FILE}")"
elif [ "${TOKEN_STDIN}" -eq 1 ]; then
  RAW_BUYER_TOKEN="$(python3 -c 'import sys; print(sys.stdin.read().strip())')"
fi

if [ "${TOKEN_SOURCES}" -eq 1 ]; then
  if ! printf '%s' "${RAW_BUYER_TOKEN}" | python3 -c '
import sys
tok = sys.stdin.read().strip()
low = tok.lower()
if (
    not tok
    or any(c.isspace() or ord(c) < 32 for c in tok)
    or low in ("none", "null", "undefined", "false", "redacted", "[redacted]")
    or low.startswith("[redacted")
    or "${" in tok
    or len(tok) < 8
):
    sys.exit(1)
'; then
    printf '%s\n' "[causal-bazaar install] ERROR: invalid or empty buyer token supplied via --token/--token-file/--token-stdin." >&2
    exit 2
  fi
fi

mkdir -p "${KR_BIN_DIR}" "${BIN_DIR}"
chmod 700 "${KEYRING_DIR}"

cp "${SRC_CLI}" "${KR_BIN_DIR}/bazaar"
cp "${SRC_BRIDGE}" "${KR_BIN_DIR}/bazaar_edge_hand.py"
cp "${SRC_STDIO_BRIDGE}" "${KR_BIN_DIR}/mcp_stdio_bridge.py"
chmod 755 "${KR_BIN_DIR}/bazaar" "${KR_BIN_DIR}/bazaar_edge_hand.py" "${KR_BIN_DIR}/mcp_stdio_bridge.py"
ln -sf "${KR_BIN_DIR}/bazaar" "${BIN_DIR}/bazaar"

if [ -n "${RAW_BUYER_TOKEN}" ]; then
  umask 077
  TMP_KEY="$(mktemp "${KEYRING_DIR}/.buyer_key.XXXXXX")"
  chmod 600 "${TMP_KEY}"
  printf '%s\n' "${RAW_BUYER_TOKEN}" > "${TMP_KEY}"
  mv -f "${TMP_KEY}" "${BUYER_KEY}"
  chmod 600 "${BUYER_KEY}"
  RAW_BUYER_TOKEN=""
  TOKEN_INLINE=""
fi

umask 077
cat > "${ENV_SH}" <<EOF
# Managed by Causal Bazaar install.sh (mode 0600, zero inline secrets)
export BAZAAR_STORE_URL='${STORE_URL}'
export BAZAAR_KEYRING_DIR='${KEYRING_DIR}'
export BAZAAR_EDGE_SEAT_KEY_FILE='${SEAT_KEY}'
if [ -f '${BUYER_KEY}' ]; then
  export BAZAAR_API_KEY="\$(tr -d '\r\n' < '${BUYER_KEY}')"
elif [ -f '${SEAT_KEY}' ]; then
  export BAZAAR_API_KEY="\$(tr -d '\r\n' < '${SEAT_KEY}')"
fi
EOF
chmod 600 "${ENV_SH}"

if [ "${SKIP_HERMES}" -eq 0 ]; then
  mkdir -p "${HERMES_SKILL_DIR}"
  cp "${SRC_HERMES_SKILL}" "${HERMES_SKILL_DIR}/SKILL.md"
  cp "${SRC_CLI}" "${HERMES_SKILL_DIR}/bazaar_cli.py"
  chmod 644 "${HERMES_SKILL_DIR}/SKILL.md"
  chmod 755 "${HERMES_SKILL_DIR}/bazaar_cli.py"
fi

if [ "${SKIP_AGENT_SKILLS}" -eq 0 ]; then
  if [ "${INJECT_CLAUDE}" -eq 1 ]; then
    mkdir -p "${CLAUDE_SKILL_DIR}"
    cp "${SRC_UNIVERSAL_SKILL}" "${CLAUDE_SKILL_DIR}/SKILL.md"
    chmod 644 "${CLAUDE_SKILL_DIR}/SKILL.md"
  fi
  if [ "${INJECT_CODEX}" -eq 1 ]; then
    mkdir -p "${CODEX_SKILL_DIR}"
    cp "${SRC_UNIVERSAL_SKILL}" "${CODEX_SKILL_DIR}/SKILL.md"
    chmod 644 "${CODEX_SKILL_DIR}/SKILL.md"
  fi
  if [ "${INJECT_ANTIGRAVITY}" -eq 1 ]; then
    mkdir -p "${ANTIGRAVITY_SKILL_DIR}"
    cp "${SRC_UNIVERSAL_SKILL}" "${ANTIGRAVITY_SKILL_DIR}/SKILL.md"
    chmod 644 "${ANTIGRAVITY_SKILL_DIR}/SKILL.md"
  fi
  if [ "${INJECT_AGENTS}" -eq 1 ]; then
    mkdir -p "${AGENTS_SKILL_DIR}"
    cp "${SRC_UNIVERSAL_SKILL}" "${AGENTS_SKILL_DIR}/SKILL.md"
    chmod 644 "${AGENTS_SKILL_DIR}/SKILL.md"
  fi
  if [ "${INJECT_CURSOR}" -eq 1 ]; then
    mkdir -p "${CURSOR_SKILL_DIR}"
    cp "${SRC_UNIVERSAL_SKILL}" "${CURSOR_SKILL_DIR}/SKILL.md"
    chmod 644 "${CURSOR_SKILL_DIR}/SKILL.md"
  fi
fi

printf '%s\n' "[causal-bazaar] Installed cleanly (${BUNDLE_MODE} bundle):"
printf '%s\n' "  - CLI:          ${BIN_DIR}/bazaar"
printf '%s\n' "  - Edge Bridge:  ${KR_BIN_DIR}/bazaar_edge_hand.py"
printf '%s\n' "  - MCP Bridge:   ${KR_BIN_DIR}/mcp_stdio_bridge.py"
printf '%s\n' "  - Keyring:      ${KEYRING_DIR} (0700, env.sh 0600)"
if [ -f "${BUYER_KEY}" ]; then
  printf '%s\n' "  - Buyer Key:    ${BUYER_KEY} (mode 0600, redacted)"
fi
if [ "${SKIP_HERMES}" -eq 0 ]; then
  printf '%s\n' "  - Hermes Skill: ${HERMES_SKILL_DIR}/{SKILL.md,bazaar_cli.py}"
fi
if [ "${SKIP_AGENT_SKILLS}" -eq 0 ]; then
  if [ "${INJECT_ANTIGRAVITY}" -eq 1 ]; then printf '%s\n' "  - Antigravity:  ${ANTIGRAVITY_SKILL_DIR}/SKILL.md"; fi
  if [ "${INJECT_AGENTS}" -eq 1 ]; then printf '%s\n' "  - Agents Skill: ${AGENTS_SKILL_DIR}/SKILL.md"; fi
  if [ "${INJECT_CLAUDE}" -eq 1 ]; then printf '%s\n' "  - Claude Skill: ${CLAUDE_SKILL_DIR}/SKILL.md"; fi
  if [ "${INJECT_CODEX}" -eq 1 ]; then printf '%s\n' "  - Codex Skill:  ${CODEX_SKILL_DIR}/SKILL.md"; fi
  if [ "${INJECT_CURSOR}" -eq 1 ]; then printf '%s\n' "  - Cursor Skill: ${CURSOR_SKILL_DIR}/SKILL.md"; fi
fi
printf '%s\n' "  - Skills Index: ${STORE_URL}/.well-known/skills/index.json"
printf '%s\n' "  - Hosted MCP:   ${STORE_URL}/mcp/"
printf '%s\n' ""
if [ "${CONTAINER_MODE}" -eq 1 ]; then
  printf '%s\n' "Container verify:"
  printf '%s\n' "  export PATH=\"${BIN_DIR}:\$PATH\" && . \"${ENV_SH}\""
  printf '%s\n' "  ${BIN_DIR}/bazaar balance --keyring-dir \"${KEYRING_DIR}\""
else
  printf '%s\n' "Next steps:"
  printf '%s\n' "  1. Bind account wallet in 1 click:    ${BIN_DIR}/bazaar login --store-url \"${STORE_URL}\""
  printf '%s\n' "  2. Or pay per call with Base USDC:    ${BIN_DIR}/bazaar pay <card_id> --quote"
  printf '%s\n' "  3. Compare live works/calls & price:  ${BIN_DIR}/bazaar compare \"email verify\" --format table"
fi

if [ "${RUN_LOGIN}" -eq 1 ] && [ "${CONTAINER_MODE}" -eq 0 ]; then
  exec python3 "${KR_BIN_DIR}/bazaar" login --store-url "${STORE_URL}" --keyring-dir "${KEYRING_DIR}"
fi
