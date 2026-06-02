"""
Place an outbound call from your Telnyx number to any destination.
The AI assistant answers immediately when the call is picked up.

Usage:
  python make_call.py +14155259855
  python make_call.py                  # defaults to CALL_TO in .env
"""

import os
import sys

from dotenv import load_dotenv
import telnyx

load_dotenv()

client = telnyx.Telnyx(api_key=os.environ["TELNYX_API_KEY"])

CALL_CONTROL_APP_ID = "2972991509801993360"  # voice-agent-demo (outbound profile: Default)
FROM_NUMBER         = os.environ["TELNYX_PHONE_NUMBER"]
ASSISTANT_ID        = os.environ["ASSISTANT_ID"]


def dial(to: str) -> None:
    print(f"Dialing {to} from {FROM_NUMBER} ...")
    call = client.calls.dial(
        connection_id=CALL_CONTROL_APP_ID,
        to=to,
        from_=FROM_NUMBER,
        assistant={"id": ASSISTANT_ID},
    )
    data = call.data
    print(f"  call_control_id : {data.call_control_id}")
    print(f"  call_leg_id     : {data.call_leg_id}")
    print(f"  call_session_id : {data.call_session_id}")
    print("Call initiated — pick up and speak to the AI assistant!")


if __name__ == "__main__":
    destination = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("CALL_TO", "")
    if not destination:
        print("Usage: python make_call.py +1XXXXXXXXXX")
        sys.exit(1)
    dial(destination)
