
from datetime import timedelta
from email.utils import parsedate_to_datetime

import httpx

from nvda.store import now


def retry_delay(response, fallback):
    value = response.headers.get("Retry-After", "") if response is not None else ""
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                return max(0.0, (parsedate_to_datetime(value) - now()).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return fallback


class Market:
    def __init__(self, settings, transport=None):
        self.clock_offset = timedelta()
        self.client = httpx.Client(base_url=settings.url, transport=transport,
                                   headers={"Authorization": f"Bearer {settings.token}"},
                                   follow_redirects=False, timeout=3)

    def close(self):
        self.client.close()

    def server_now(self):
        return now() + self.clock_offset

    def get(self, path, **kwargs):
        response = self.client.get(f"/v1/{path}", **kwargs)
        if response.headers.get("Date"):
            try:
                server_time = parsedate_to_datetime(response.headers["Date"])
                if server_time.tzinfo is not None:
                    # HTTP Date has whole-second precision. Reserve one second.
                    self.clock_offset = server_time - now() + timedelta(seconds=1)
            except (ValueError, TypeError, OverflowError):
                pass
        return response

    def post(self, kind, payload, remaining):
        path = {"prediction": "predictions", "evidence": "agent-events"}[kind]
        return self.client.post(f"/v1/{path}", json=payload, timeout=max(0.05, min(3, remaining)))
