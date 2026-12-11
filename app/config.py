import json
import os
import re

from pydantic import BaseModel, Field, model_validator
from typing import Literal
from urllib.parse import urlsplit


class Monitor(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1)
    type: Literal["http", "tcp", "ping", "push"] = "http"
    target: str = ""
    group: str = "Services"
    expected_status: int = Field(default=200, ge=100, le=599)
    keyword: str = ""
    port: int = Field(default=0, ge=0, le=65535)
    heartbeat_timeout: int = Field(default=60, gt=0)
    token: str = ""

    @model_validator(mode="after")
    def validate_target(self):
        if self.type == "http":
            url = urlsplit(self.target)
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValueError("HTTP monitors require an HTTP or HTTPS URL")
        if self.type in ("tcp", "ping"):
            if not self.target or self.target.startswith("-"):
                raise ValueError("TCP and ping monitors require a host")
        if self.type == "tcp" and not self.port:
            raise ValueError("TCP monitors require a port")
        if self.type == "push" and len(self.token) < 16:
            raise ValueError("Push monitors require a token of at least 16 characters")
        return self


def parse_monitors(value):
    monitors = [Monitor.model_validate(item) for item in value]
    if len({monitor.id for monitor in monitors}) != len(monitors):
        raise ValueError("Monitor IDs must be unique")
    return [monitor.model_dump() for monitor in monitors]


class Config:
    NODE_ID = os.getenv("NODE_ID", "node-test")
    DATABASE = os.getenv("DATABASE", "data/uptime.db")
    PORT = int(os.getenv("PORT", 8000))
    INTERVAL = int(os.getenv("INTERVAL", 5))
    TIMEOUT = float(os.getenv("TIMEOUT", 3))
    MAX_MEASUREMENT_AGE = int(os.getenv("MAX_MEASUREMENT_AGE", 15))

    MONITORS = os.getenv("MONITORS")
    WEBSITE = os.getenv("WEBSITE", "https://example.com")
    EXPECTED_STATUS = int(os.getenv("EXPECTED_STATUS", 200))
    DEFAULT_MONITORS = parse_monitors(
        [
            {
                "id": "website",
                "name": "Website",
                "target": WEBSITE,
                "expected_status": EXPECTED_STATUS,
            }
        ]
    )
    ENV_MONITORS = (
        parse_monitors(json.loads(MONITORS))
        if MONITORS is not None
        else (
            DEFAULT_MONITORS
            if "WEBSITE" in os.environ or "EXPECTED_STATUS" in os.environ
            else None
        )
    )

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", NODE_ID):
        raise ValueError("NODE_ID must use letters, numbers, underscores or hyphens")
    if min(INTERVAL, TIMEOUT, MAX_MEASUREMENT_AGE) <= 0:
        raise ValueError("Monitoring times must be positive")
