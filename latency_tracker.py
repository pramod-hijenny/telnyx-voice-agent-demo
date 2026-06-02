"""
Tracks per-call latency metrics from Telnyx Call Control webhook events.
Writes one JSON record per metric to call_latency.log (JSON Lines format).

Metrics captured
────────────────
  answer_latency_ms   call.initiated → call.answered          (ring time)
  first_response_ms   call.answered  → first call.speak.started  (cold-start AI latency)
  turn_latency_ms     call.transcription (final, caller) → call.speak.started
                      ← KEY METRIC: full STT + LLM + TTS pipeline delay per turn
  speak_duration_ms   call.speak.started → call.speak.ended   (how long AI spoke)
  call_duration_ms    call.answered  → call.hangup             (total call length)

Log format (one JSON object per line in call_latency.log)
─────────────────────────────────────────────────────────
  {"ts":"2025-06-01T15:00:01.234Z","metric":"turn_latency_ms","value_ms":1423,
   "call_id":"v3:abc...","turn":2,"transcript":"What is Telnyx?"}
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG_PATH = Path("call_latency.log")


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ms(a: datetime, b: datetime) -> int:
    return round((b - a).total_seconds() * 1000)


class LatencyTracker:
    """Stateful tracker — one instance shared across the FastAPI process."""

    def __init__(self) -> None:
        self._state: dict[str, dict[str, Any]] = {}

    # ── public API ────────────────────────────────────────────────────────────

    def on_event(
        self,
        event_type: str,
        payload: dict,
        occurred_at_str: str | None = None,
    ) -> None:
        """Process one Telnyx Call Control webhook event."""
        call_id = payload.get("call_control_id", "unknown")
        ts = _parse_ts(occurred_at_str) or _now()

        state = self._state.setdefault(call_id, {
            "from": payload.get("from", ""),
            "to":   payload.get("to",   ""),
            "turns": 0,
        })

        match event_type:
            case "call.initiated":
                state.update({
                    "initiated_at": ts,
                    "from": payload.get("from", state["from"]),
                    "to":   payload.get("to",   state["to"]),
                })

            case "call.answered":
                state["answered_at"] = ts
                if "initiated_at" in state:
                    self._record({
                        "metric":   "answer_latency_ms",
                        "value_ms": _ms(state["initiated_at"], ts),
                        "call_id":  call_id,
                        "from":     state["from"],
                        "to":       state["to"],
                    })

            case "call.transcription":
                td = payload.get("transcription_data", {})
                # Only start the turn timer on the FINAL transcript from the caller
                if td.get("is_final") and td.get("channel") in ("caller", None):
                    state["last_transcript_at"] = ts
                    state["last_transcript"]    = td.get("transcript", "")

            case "call.speak.started":
                # First AI response after the call was answered
                if "answered_at" in state and "first_speak_at" not in state:
                    state["first_speak_at"] = ts
                    self._record({
                        "metric":   "first_response_ms",
                        "value_ms": _ms(state["answered_at"], ts),
                        "call_id":  call_id,
                    })

                # Turn latency — most important metric for voice agents
                if "last_transcript_at" in state:
                    state["turns"] += 1
                    self._record({
                        "metric":     "turn_latency_ms",
                        "value_ms":   _ms(state["last_transcript_at"], ts),
                        "call_id":    call_id,
                        "turn":       state["turns"],
                        "transcript": state.get("last_transcript", ""),
                    })
                    state.pop("last_transcript_at", None)
                    state.pop("last_transcript",    None)

                state["speak_started_at"] = ts

            case "call.speak.ended":
                if "speak_started_at" in state:
                    self._record({
                        "metric":   "speak_duration_ms",
                        "value_ms": _ms(state["speak_started_at"], ts),
                        "call_id":  call_id,
                        "turn":     state["turns"],
                    })
                    state.pop("speak_started_at", None)

            case "call.hangup":
                if "answered_at" in state:
                    self._record({
                        "metric":      "call_duration_ms",
                        "value_ms":    _ms(state["answered_at"], ts),
                        "call_id":     call_id,
                        "total_turns": state["turns"],
                        "from":        state["from"],
                        "to":          state["to"],
                    })
                self._state.pop(call_id, None)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _record(self, fields: dict) -> None:
        record = {"ts": _now().isoformat(), **fields}
        with open(LOG_PATH, "a") as f:
            f.write(json.dumps(record) + "\n")

    # ── summary reader ────────────────────────────────────────────────────────

    @staticmethod
    def log_path() -> Path:
        return LOG_PATH

    @staticmethod
    def read_log() -> list[dict]:
        if not LOG_PATH.exists():
            return []
        records = []
        for line in LOG_PATH.read_text().splitlines():
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return records

    @staticmethod
    def summary() -> dict:
        """Compute per-metric averages / min / max across all logged calls."""
        records = LatencyTracker.read_log()
        buckets: dict[str, list[int]] = {}
        for r in records:
            m = r.get("metric", "")
            v = r.get("value_ms")
            if m and v is not None:
                buckets.setdefault(m, []).append(v)

        result = {}
        for metric, values in buckets.items():
            result[metric] = {
                "count": len(values),
                "avg_ms": round(sum(values) / len(values)),
                "min_ms": min(values),
                "max_ms": max(values),
            }
        return result
