"""
Step 1 — Create your Telnyx AI Voice Assistant.

Usage:
  cp .env.example .env       # add your TELNYX_API_KEY
  python create_assistant.py

After this runs, follow the printed instructions to link a phone number.
"""

import json
import os

from dotenv import load_dotenv
import telnyx

load_dotenv()

client = telnyx.Telnyx(api_key=os.environ["TELNYX_API_KEY"])


def main() -> None:
    print("Creating Telnyx AI Voice Assistant...\n")

    assistant = client.ai.assistants.create(
        name="Voice Demo Agent",
        model="openai/gpt-4o",
        instructions=(
            "You are a friendly AI voice assistant on a live phone call. "
            "Keep every response to 1-2 short sentences — the caller is on the phone "
            "and long pauses feel awkward. "
            "If asked what you are, say you are an AI assistant powered by Telnyx and GPT-4o. "
            "Be upbeat, helpful, and conversational. You can answer general questions, "
            "tell a quick joke, or explain what Telnyx does."
        ),
        greeting=(
            "Hello! You've reached the Telnyx AI voice demo. How can I help you today?"
        ),
        voice_settings={"voice": "Telnyx.KokoroTTS.bm_george"},
        transcription={
            "model": "deepgram/flux",
            "language": "en",
            "settings": {
                "eot_threshold": 0.8,
                "eager_eot_threshold": 0.3,
                "eot_timeout_ms": 800,
                "numerals": True,
            },
        },
        interruption_settings={
            "enable": True,
            "disable_greeting_interruption": True,
        },
        telephony_settings={
            "noise_suppression": "krisp",
            "supports_unauthenticated_web_calls": True,
            "time_limit_secs": 300,
            "user_idle_timeout_secs": 30,
            "recording_settings": {"enabled": True, "format": "mp3", "channels": "single"},
        },
    )

    print(f"  ID:    {assistant.id}")
    print(f"  Name:  {assistant.name}")
    print(f"  Model: {assistant.model}")

    # Fetch the ready-to-serve TeXML for this assistant.
    # The SDK returns the XML as a JSON-encoded string, so decode it once.
    print("\nFetching TeXML...")
    texml_raw = client.ai.assistants.get_texml(assistant_id=assistant.id)
    texml = json.loads(texml_raw) if texml_raw.startswith('"') else texml_raw
    print(f"  Preview: {texml[:120].strip()}...")

    # Persist both values so call_server.py can start without extra config.
    config = {"assistant_id": assistant.id, "texml": texml}
    with open(".assistant.json", "w") as f:
        json.dump(config, f, indent=2)
    print("  Saved → .assistant.json")

    # Print setup instructions
    sep = "=" * 60
    print(f"\n{sep}")
    print("NEXT STEPS")
    print(sep)
    print(f"\n1. Add to your .env file:")
    print(f"     ASSISTANT_ID={assistant.id}")
    print(f"\n2. Start the call server:")
    print(f"     uvicorn call_server:app --port 8080 --reload")
    print(f"\n3. Expose it publicly with ngrok (separate terminal):")
    print(f"     ngrok http 8080")
    print(f"\n4. In Telnyx portal → Phone Numbers → your number → Voice:")
    print(f"     Voice URL:    https://<your-ngrok-subdomain>.ngrok.io/texml")
    print(f"     Voice Method: POST")
    print(f"\n5. Call your Telnyx number — the AI picks up immediately!")
    print(f"\n6. (Optional) Test via browser without a phone:")
    print(f"     http://localhost:8080/chat?message=Hello")
    print(sep)


if __name__ == "__main__":
    main()
