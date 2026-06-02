"""
Step 2 — Webhook server for the Telnyx AI Voice Agent demo.

How it works:
  - Telnyx calls POST /texml when an inbound call arrives.
  - We return the TeXML for this assistant; Telnyx executes it, which connects
    the caller to the AI assistant (STT → LLM → TTS loop handled by Telnyx).
  - POST /events receives real-time call events for console logging.
  - GET  /chat lets you test the assistant by text without picking up a phone.

Run:
  uvicorn call_server:app --port 8080 --reload

Then in a second terminal:
  ngrok http 8080

Set the ngrok URL as your Telnyx phone number's Voice URL → https://xxx/texml
"""

import json
import os
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
import telnyx

from latency_tracker import LatencyTracker

load_dotenv()

client = telnyx.Telnyx(api_key=os.environ["TELNYX_API_KEY"])

# Pull assistant config: prefer .env, fall back to .assistant.json written by create_assistant.py
_cfg_path = Path(".assistant.json")
_cfg = json.loads(_cfg_path.read_text()) if _cfg_path.exists() else {}
ASSISTANT_ID: str = os.environ.get("ASSISTANT_ID") or _cfg.get("assistant_id", "")
_cached_texml: str = _cfg.get("texml", "")  # pre-fetched XML; refreshed lazily if empty

TELNYX_API_KEY: str = os.environ["TELNYX_API_KEY"]
CREDENTIAL_CONNECTION_ID = "2972984700450112580"  # Default credential connection
INFERENCE_URL = "https://api.telnyx.com/v2/ai/chat/completions"
SYSTEM_PROMPT = (
    "You are a friendly AI voice assistant on a live phone call. "
    "Keep every response to 1-2 short sentences — the caller is on the phone "
    "and long pauses feel awkward. "
    "If asked what you are, say you are an AI assistant powered by Telnyx and GPT-4o. "
    "Be upbeat, helpful, and conversational."
)

# In-memory conversation history keyed by conversation_id.
# Each value is a list of {"role": ..., "content": ...} messages.
_conversations: dict[str, list[dict[str, Any]]] = defaultdict(list)

tracker = LatencyTracker()

app = FastAPI(title="Telnyx Voice Agent Demo")


def _log(tag: str, msg: str = "") -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}]  {tag:<24} {msg}")


# ── /texml — serve AI assistant TeXML on every inbound call ────────────────────
#
# Telnyx POSTs here when someone calls your number. We return the TeXML that
# instructs Telnyx to hand the call to the AI assistant. Telnyx then drives the
# entire STT → GPT-4o → TTS loop; our server is not involved in the conversation.

@app.api_route("/texml", methods=["GET", "POST"])
async def texml_handler(request: Request) -> Response:
    if not ASSISTANT_ID:
        return PlainTextResponse(
            "ASSISTANT_ID is not set — run create_assistant.py first", status_code=500
        )

    # Log caller info from Telnyx request params
    if request.method == "POST":
        form = await request.form()
        from_num = form.get("From", "unknown")
        to_num   = form.get("To",   "unknown")
    else:
        from_num = request.query_params.get("From", "unknown")
        to_num   = request.query_params.get("To",   "unknown")

    _log("CALL INCOMING", f"{from_num}  →  {to_num}")

    # Use cached TeXML; re-fetch from Telnyx API if cache is empty (e.g. first cold start)
    global _cached_texml
    if not _cached_texml:
        try:
            raw = client.ai.assistants.get_texml(assistant_id=ASSISTANT_ID)
            # SDK returns XML as a JSON-encoded string; decode it once if needed
            _cached_texml = json.loads(raw) if raw.startswith('"') else raw
            _log("TEXML FETCHED", f"assistant={ASSISTANT_ID}")
        except telnyx.APIStatusError as e:
            _log("TEXML ERROR", f"{e.status_code}: {e.message}")
            return PlainTextResponse(f"TeXML fetch failed: {e.message}", status_code=502)

    _log("TEXML RETURNED", f"assistant={ASSISTANT_ID}")
    return Response(content=_cached_texml, media_type="text/xml")


# ── /events — real-time call event log + latency tracking ──────────────────────
#
# Set this as the "Webhook URL" in your Telnyx Call Control Application
# (portal → Call Control → Applications → your app → Webhook URL).
# Every call event is logged to stdout; latency metrics are written to
# call_latency.log in JSON Lines format.

@app.post("/events")
async def events_handler(request: Request) -> dict:
    body = await request.json()
    data         = body.get("data", {})
    event_type   = data.get("event_type", "unknown")
    occurred_at  = data.get("occurred_at")          # ISO timestamp from Telnyx
    payload      = data.get("payload", {})

    call_id = str(payload.get("call_control_id", ""))[:10]

    # Feed the event into the latency tracker (writes to call_latency.log)
    tracker.on_event(event_type, payload, occurred_at)

    # Console log for real-time visibility
    match event_type:
        case "call.initiated":
            _log("CALL INITIATED",   f"{payload.get('from')} → {payload.get('to')}  [{call_id}]")
        case "call.answered":
            _log("CALL ANSWERED",    f"[{call_id}]")
        case "call.hangup":
            _log("CALL ENDED",       f"[{call_id}]")
        case "call.speak.started":
            _log("AGENT SPEAKING",   f"[{call_id}]")
        case "call.speak.ended":
            _log("AGENT DONE",       f"[{call_id}]")
        case "call.transcription":
            td      = payload.get("transcription_data", {})
            speaker = td.get("channel", "?")
            text    = td.get("transcript", "")
            final   = "✓" if td.get("is_final") else "…"
            _log(f"TRANSCRIPT [{speaker}]{final}", f'"{text}"')
        case _:
            _log("EVENT", event_type)

    return {"status": "ok"}


# ── /latency — latency summary and raw log ─────────────────────────────────────

@app.get("/latency")
async def latency_summary() -> dict:
    """Aggregated latency stats across all logged calls."""
    return {
        "log_file": str(LatencyTracker.log_path()),
        "summary":  tracker.summary(),
    }


@app.get("/latency/log")
async def latency_log(last: int = Query(default=50, description="Return last N records")) -> dict:
    """Raw latency log records (newest last)."""
    records = LatencyTracker.read_log()
    return {
        "total_records": len(records),
        "showing":       min(last, len(records)),
        "records":       records[-last:],
    }


# ── /chat — text-chat with the assistant (no phone needed) ─────────────────────
#
# Uses the Telnyx OpenAI-compatible inference API with full conversation memory.
# Open in a browser:
#   http://localhost:8080/chat?message=Tell+me+a+joke
#
# Keep context across turns by reusing the same conversation_id:
#   http://localhost:8080/chat?message=Follow+up&conversation_id=<uuid-from-prev-response>

@app.get("/chat")
async def chat_handler(
    message: str = Query(default="Hello — what can you do?"),
    conversation_id: str = Query(default=""),
) -> dict:
    conv_id = conversation_id or str(uuid.uuid4())
    _log("CHAT →", f'"{message}"  [conv {conv_id[:8]}]')

    history = _conversations[conv_id]
    history.append({"role": "user", "content": message})

    try:
        async with httpx.AsyncClient(timeout=20) as http:
            resp = await http.post(
                INFERENCE_URL,
                headers={
                    "Authorization": f"Bearer {TELNYX_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "openai/gpt-4o",
                    "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + history,
                },
            )
            resp.raise_for_status()

        reply = resp.json()["choices"][0]["message"]["content"]
        history.append({"role": "assistant", "content": reply})
        _log("AGENT ←", f'"{reply}"')
        return {
            "conversation_id": conv_id,
            "you": message,
            "agent": reply,
            "turns": len(history) // 2,
        }
    except httpx.HTTPStatusError as e:
        _log("CHAT ERROR", f"{e.response.status_code}: {e.response.text[:200]}")
        return {"error": str(e)}
    except Exception as e:
        _log("CHAT ERROR", str(e))
        return {"error": str(e)}


# ── /webrtc — serve WebRTC browser UI ──────────────────────────────────────────

@app.get("/webrtc", response_class=HTMLResponse)
async def webrtc_page() -> HTMLResponse:
    html = Path("webrtc.html").read_text()
    return HTMLResponse(content=html)


# ── /api/credential — fresh SIP credential for WebRTC browser calls ────────────
# Called by webrtc.html on page load. Returns short-lived SIP credentials
# the Telnyx WebRTC JS SDK uses to connect and call the AI assistant.

@app.get("/api/credential")
async def get_credential() -> dict:
    try:
        cred = client.telephony_credentials.create(
            connection_id=CREDENTIAL_CONNECTION_ID,
        )
        _log("WEBRTC CRED", f"issued for {cred.data.sip_username[:20]}...")
        return {
            "sip_username": cred.data.sip_username,
            "sip_password": cred.data.sip_password,
        }
    except Exception as e:
        _log("CRED ERROR", str(e))
        return {"error": str(e)}


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "assistant_id": ASSISTANT_ID or "NOT SET — run create_assistant.py",
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
