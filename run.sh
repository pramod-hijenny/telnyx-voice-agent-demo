#!/usr/bin/env bash
set -e

PORT=${PORT:-8080}
BASE="http://localhost:$PORT"

# ── Guards ────────────────────────────────────────────────────────────────────
if [ ! -f .env ]; then
  echo "ERROR: .env not found — copy .env.example and fill in your keys."
  exit 1
fi

source .env

if [ -z "$TELNYX_API_KEY" ]; then
  echo "ERROR: TELNYX_API_KEY is not set in .env"
  exit 1
fi

if [ -z "$ASSISTANT_ID" ]; then
  echo "ASSISTANT_ID not set — run: python create_assistant.py"
  exit 1
fi

# ── Kill any existing server on the port ─────────────────────────────────────
lsof -ti :$PORT | xargs kill -9 2>/dev/null || true
sleep 1

# ── Start server ─────────────────────────────────────────────────────────────
echo "Starting server on port $PORT ..."
python3 -m uvicorn call_server:app --port "$PORT" --reload &
SERVER_PID=$!

# Wait for server to be ready
for i in {1..15}; do
  if curl -sf "$BASE/health" > /dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo ""

# ── Smoke tests ───────────────────────────────────────────────────────────────
PASS=0
FAIL=0

check() {
  local label=$1
  local result=$2
  if [ "$result" = "ok" ]; then
    echo "  PASS  $label"
    PASS=$((PASS + 1))
  else
    echo "  FAIL  $label  ($result)"
    FAIL=$((FAIL + 1))
  fi
}

echo "Running smoke tests..."
echo ""

# 1. Health
STATUS=$(curl -sf "$BASE/health" | python3 -c "import sys,json; d=json.load(sys.stdin); print('ok' if d.get('status')=='ok' else d)" 2>/dev/null || echo "unreachable")
check "/health" "$STATUS"

# 2. TeXML
TEXML=$(curl -sf -X POST "$BASE/texml" | grep -o '<AIAssistant' | head -1 || echo "")
check "/texml  → AIAssistant tag" "$([ -n "$TEXML" ] && echo ok || echo missing)"

# 3. WebRTC credential
CRED=$(curl -sf "$BASE/api/credential" | python3 -c "import sys,json; d=json.load(sys.stdin); print('ok' if 'sip_username' in d else d.get('error','no username'))" 2>/dev/null || echo "unreachable")
check "/api/credential" "$CRED"

# 4. Chat (LLM round-trip)
CHAT=$(curl -sf "$BASE/chat?message=ping" | python3 -c "import sys,json; d=json.load(sys.stdin); print('ok' if 'agent' in d else d.get('error','no agent'))" 2>/dev/null || echo "unreachable")
check "/chat" "$CHAT"

# 5. Latency endpoint
LAT=$(curl -sf "$BASE/latency" | python3 -c "import sys,json; d=json.load(sys.stdin); print('ok' if 'summary' in d else 'bad')" 2>/dev/null || echo "unreachable")
check "/latency" "$LAT"

# 6. WebRTC page
WEB=$(curl -sf "$BASE/webrtc" | grep -o '<title>' | head -1 || echo "")
check "/webrtc" "$([ -n "$WEB" ] && echo ok || echo missing)"

echo ""
echo "Results: $PASS passed, $FAIL failed"
echo ""

if [ $FAIL -gt 0 ]; then
  echo "Fix failing tests before proceeding."
  echo "Server is still running (PID $SERVER_PID) — check logs above."
  echo ""
fi

# ── Open browser ──────────────────────────────────────────────────────────────
echo "Server running → $BASE"
echo "WebRTC UI     → $BASE/webrtc"
echo ""
open "$BASE/webrtc" 2>/dev/null || true

# Keep server in foreground
wait $SERVER_PID
