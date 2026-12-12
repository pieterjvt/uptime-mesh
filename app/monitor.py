import asyncio
import hashlib
import json
import logging
import time

import httpx

from .config import Config
from .database import event

logger = logging.getLogger("uvicorn.mesh")


def revision(monitor):
    fields = (
        "type",
        "target",
        "port",
        "expected_status",
        "keyword",
        "heartbeat_timeout",
        "token",
    )
    values = [monitor[key] for key in fields]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


async def check_website(client, monitor):
    response = await client.get(monitor["target"])
    if response.status_code != monitor["expected_status"]:
        return response.status_code, "Unexpected status code"
    if monitor["keyword"] and monitor["keyword"] not in response.text:
        return response.status_code, "Keyword not found"
    return response.status_code, None


async def check_tcp(monitor):
    _, writer = await asyncio.open_connection(monitor["target"], monitor["port"])
    writer.close()
    await writer.wait_closed()


async def check_ping(monitor):
    process = await asyncio.create_subprocess_exec(
        "ping",
        "-c",
        "1",
        "--",
        monitor["target"],
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        return await process.wait()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def check_monitor(client, database, monitor):
    started = time.monotonic()
    fingerprint = revision(monitor)
    status_code = None
    error = None

    try:
        async with asyncio.timeout(Config.TIMEOUT):
            if monitor["type"] == "http":
                status_code, error = await check_website(client, monitor)
            elif monitor["type"] == "tcp":
                await check_tcp(monitor)
            elif monitor["type"] == "ping":
                code = await check_ping(monitor)
                if code == 1:
                    error = "No ping response"
                elif code != 0:
                    error = "Ping command failed"
            elif monitor["type"] == "push":
                heartbeat = database.latest(
                    "heartbeat", monitor["id"], revision=fingerprint
                )
                if (
                    not heartbeat
                    or time.time() - heartbeat["timestamp"]
                    > monitor["heartbeat_timeout"]
                ):
                    error = "Heartbeat missing or expired"
    except (httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError) as exc:
        error = type(exc).__name__

    logger.debug(
        "Monitor checked: monitor=%s type=%s success=%s status=%s error=%s",
        monitor["id"],
        monitor["type"],
        error is None,
        status_code,
        error,
    )

    return event(
        "measurement",
        monitor["id"],
        Config.NODE_ID,
        revision=fingerprint,
        success=error is None,
        status_code=status_code,
        error=error,
        response_time_ms=(
            None
            if monitor["type"] == "push"
            else round((time.monotonic() - started) * 1000, 2)
        ),
    )


async def monitor_loop(client, database, get_monitors):
    while True:
        started = time.monotonic()
        checks = [
            check_monitor(client, database, monitor) for monitor in get_monitors()
        ]
        for check in asyncio.as_completed(checks):
            database.add_events([await check])
        logger.debug(
            "Monitoring cycle completed: duration=%.2fs",
            time.monotonic() - started,
        )
        await asyncio.sleep(max(0, Config.INTERVAL - (time.monotonic() - started)))
