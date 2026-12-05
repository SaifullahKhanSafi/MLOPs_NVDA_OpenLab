
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    mode: str
    roll: str
    session: str
    url: str
    token: str
    poll: float
    limit: int
    dataset: Path
    evidence: Path
    public_url: str = ""

    @classmethod
    def environment(cls):
        env = os.environ
        settings = cls(
            env.get("DATA_MODE", "offline"), env.get("ROLL_NO", ""),
            env.get("SESSION_ID", ""), env.get("MARKET_API_URL", "").rstrip("/"),
            env.get("MARKET_API_TOKEN", ""), float(env.get("POLL_SECONDS", "5")),
            int(env.get("BARS_LIMIT", "750")), Path(env.get("DATASET_PATH", "data/nvda.csv")),
            Path(env.get("EVIDENCE_PATH", "runtime")),
            env.get("PUBLIC_APP_URL", "").strip().rstrip("/"),
        )
        if settings.public_url:
            public = urlsplit(settings.public_url)
            if (public.scheme not in ("http", "https") or not public.hostname
                    or public.username or public.password or public.query or public.fragment):
                raise ValueError("PUBLIC_APP_URL must be an HTTP(S) URL without credentials, query or fragment")
        if settings.mode not in ("offline", "replay"):
            raise ValueError("DATA_MODE must be offline or replay")
        if not 0.1 <= settings.poll <= 3600 or not 1 <= settings.limit <= 1500:
            raise ValueError("Invalid POLL_SECONDS or BARS_LIMIT")
        if settings.mode == "replay":
            if not all((settings.roll, settings.session, settings.url, settings.token)):
                raise ValueError("Replay requires ROLL_NO, SESSION_ID, MARKET_API_URL and MARKET_API_TOKEN")
            url = urlsplit(settings.url)
            local = url.hostname in ("localhost", "127.0.0.1", "::1")
            if ((url.scheme != "https" and not (local and url.scheme == "http"))
                    or not url.hostname or url.username or url.password or url.query or url.fragment
                    or url.path.endswith("/v1")):
                raise ValueError("MARKET_API_URL must be an HTTPS base URL (HTTP allowed for loopback tests)")
        return settings
