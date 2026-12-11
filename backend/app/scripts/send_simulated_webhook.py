"""Send a signed webhook to a running app, the way the provider would.

    python -m app.scripts.send_simulated_webhook --booking <uuid> --type payment.succeeded

The point is that it signs the body with the same helper the endpoint verifies
with, so the loop a real provider closes is closed here too: a body, a signature,
a timestamp, a retry that is ignored.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

from app.core.config import get_settings
from app.services import webhook_signature


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a simulated payment webhook.")
    parser.add_argument("--booking", help="booking id the event refers to")
    parser.add_argument("--type", default="payment.succeeded", dest="event_type")
    parser.add_argument("--url", default=None, help="defaults to <app_base_url>/api/payments/webhook")
    parser.add_argument("--repeat", action="store_true", help="send the same event twice")
    args = parser.parse_args()

    settings = get_settings()
    url = args.url or f"{settings.app_base_url.rstrip('/')}/api/payments/webhook"
    body = json.dumps(
        {
            "id": f"evt_sim_{uuid.uuid4().hex[:16]}",
            "type": args.event_type,
            "data": {
                "booking_id": args.booking,
                "reference": f"SIMULATED-{uuid.uuid4().hex[:16].upper()}",
                "amount": "0.00",
            },
        }
    ).encode()
    header = webhook_signature.sign(settings.payment_webhook_secret, body)
    for attempt in (1, 2) if args.repeat else (1,):
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "X-Simulated-Signature": header},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                print(attempt, response.status, response.read().decode())
        except urllib.error.HTTPError as error:
            print(attempt, error.code, error.read().decode())
        time.sleep(0.2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
