import json
import os
import re
import secrets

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


class Notification(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1)
    type: Literal["email", "webhook"] = "webhook"
    url: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = ""
    password: str = ""
    sender: str = ""
    recipient: str = ""

    @model_validator(mode="after")
    def validate_channel(self):
        if self.type == "webhook":
            url = urlsplit(self.url)
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValueError("Webhooks require an HTTP or HTTPS URL")
        elif not all((self.smtp_host, self.sender, self.recipient)):
            raise ValueError("Email requires a host, sender and recipient")
        return self


def parse_notifications(value):
    channels = [Notification.model_validate(item) for item in value]
    if len({channel.id for channel in channels}) != len(channels):
        raise ValueError("Notification IDs must be unique")
    return [channel.model_dump() for channel in channels]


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

    if min(INTERVAL, TIMEOUT, MAX_MEASUREMENT_AGE) <= 0:
        raise ValueError("Monitoring times must be positive")

    PEERS = json.loads(os.getenv("PEERS", "{}"))
    CLUSTER_TOKEN = os.getenv("CLUSTER_TOKEN", "")
    SYNC_CONFIG = os.getenv("SYNC_CONFIG", "true").lower() == "true"

    CF_API_TOKEN = os.getenv("CF_API_TOKEN", "")
    CF_ZONE_ID = os.getenv("CF_ZONE_ID", "")
    CF_RECORD_ID = os.getenv("CF_RECORD_ID", "")
    DNS_TARGET = os.getenv("DNS_TARGET", "")
    DNS_ENABLED = bool(CF_API_TOKEN or CF_ZONE_ID or CF_RECORD_ID or DNS_TARGET)

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", NODE_ID):
        raise ValueError("NODE_ID must use letters, numbers, underscores or hyphens")
    if not isinstance(PEERS, dict) or NODE_ID in PEERS:
        raise ValueError("PEERS must map other node IDs to their API URLs")
    for url in PEERS.values():
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            raise ValueError("Peer URLs must use HTTP or HTTPS")
    if PEERS and len(CLUSTER_TOKEN) < 16:
        raise ValueError("Cluster nodes require a shared CLUSTER_TOKEN")
    if DNS_ENABLED and not all((CF_API_TOKEN, CF_ZONE_ID, CF_RECORD_ID, DNS_TARGET)):
        raise ValueError("All four DNS settings are required to enable failover")

    NOTIFICATIONS = os.getenv("NOTIFICATIONS")
    ENV_NOTIFICATIONS = (
        parse_notifications(json.loads(NOTIFICATIONS))
        if NOTIFICATIONS is not None
        else None
    )
    DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "")
    SESSION_SECRET = os.getenv("SESSION_SECRET", secrets.token_urlsafe(32))
    DASHBOARD_HTTPS_ONLY = os.getenv("DASHBOARD_HTTPS_ONLY", "false").lower() == "true"
