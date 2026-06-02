# Telnyx AI Voice Agent

A production-ready AI voice agent built on Telnyx. Accepts inbound phone calls and outbound WebRTC calls, routes them to a GPT-4o powered assistant with real-time STT (deepgram/flux), TTS (KokoroTTS), and latency logging.

---

## Stack

| Layer | Technology |
|---|---|
| Voice infrastructure | Telnyx Call Control + TeXML |
| LLM | GPT-4o (via Telnyx inference) |
| STT | Deepgram flux (turn-taking, EOT detection) |
| TTS | Telnyx KokoroTTS `bm_george` |
| Server | FastAPI + uvicorn |
| Browser calls | Telnyx WebRTC SDK (`@telnyx/webrtc`) |

---

## Project structure

```
.
├── call_server.py       # Main FastAPI server (all routes)
├── latency_tracker.py   # Per-call latency metrics → call_latency.log
├── create_assistant.py  # One-time setup: create the AI assistant
├── make_call.py         # Place an outbound call from the CLI
├── webrtc.html          # Browser WebRTC UI (served at /webrtc)
├── requirements.txt
├── .env                 # API keys and config (never commit)
└── run.sh               # Start + smoke-test the server
```

---

## Prerequisites

- Python 3.11+
- A [Telnyx](https://telnyx.com) account with:
  - API key
  - A phone number

---

## Setup

**1. Install dependencies**
```bash
pip install -r requirements.txt
```

**2. Configure environment**
```bash
cp .env.example .env
# Fill in TELNYX_API_KEY and TELNYX_PHONE_NUMBER
```

**3. Create the AI assistant** *(run once)*
```bash
python create_assistant.py
# Prints the ASSISTANT_ID — add it to .env
```

**4. Start the server**
```bash
bash run.sh
# or manually: uvicorn call_server:app --port 8080 --reload
```

---

## Endpoints

| Method | Route | Description |
|---|---|---|
| `GET/POST` | `/texml` | TeXML webhook — Telnyx calls this on inbound calls |
| `POST` | `/events` | Call Control webhook — real-time event log + latency tracking |
| `GET` | `/chat` | Text chat test: `/chat?message=Hello` |
| `GET` | `/latency` | Aggregated latency stats (avg/min/max per metric) |
| `GET` | `/latency/log` | Raw latency log records |
| `GET` | `/webrtc` | Browser WebRTC call UI |
| `GET` | `/api/credential` | Issues fresh SIP credentials for WebRTC |
| `GET` | `/health` | Liveness check |

---

## Inbound calls (PSTN)

1. Start the server and expose it publicly:
   ```bash
   bash run.sh
   ngrok http 8080          # separate terminal
   ```
2. In the Telnyx portal → **Phone Numbers → your number → Voice**:
   - **Voice URL**: `https://<ngrok-id>.ngrok.io/texml`
   - **Method**: `POST`
3. Call your Telnyx number — the AI picks up.

---

## Outbound calls (CLI)

```bash
python make_call.py +14155259855
```

The AI assistant calls the destination immediately. The call is placed from `TELNYX_PHONE_NUMBER` defined in `.env`.

---

## Browser calls (WebRTC)

Open [http://localhost:8080/webrtc](http://localhost:8080/webrtc).

- SIP registers in the background on page load (no delay on button click)
- Click **Start Call** → connects via WebRTC/Opus directly to the AI assistant
- No PSTN routing — lower latency, wideband audio

---

## Latency tracking

Every call event flowing through `/events` is logged to `call_latency.log` (JSON Lines).

Key metrics:

| Metric | What it measures |
|---|---|
| `answer_latency_ms` | Ring time — `call.initiated` → `call.answered` |
| `first_response_ms` | Cold-start — `call.answered` → first `call.speak.started` |
| `turn_latency_ms` | **Full pipeline** — STT + LLM + TTS per turn (key metric) |
| `speak_duration_ms` | How long the agent spoke each turn |
| `call_duration_ms` | Total call length |

View stats:
```bash
curl http://localhost:8080/latency
curl http://localhost:8080/latency/log
cat call_latency.log
```

---

## Configuration

All tuning lives in `.env` and `create_assistant.py`.

To change voice, STT settings, or LLM — edit `create_assistant.py` and re-run, or update the assistant directly via the Telnyx API.

Available KokoroTTS voices: `bm_george`, `bf_emma`, `af_sarah`, `af_sky`, `am_adam`, `af_heart`
