import asyncio
import time
import uuid

import httpx

from .config import Config


async def check_website(client: httpx.AsyncClient, url: str) -> dict:
    started = time.monotonic()

    result = {
        "id": str(uuid.uuid4()),
        "node_id": Config.NODE_ID,
        "website": url,
        "timestamp": None,
        "success": False,
        "status_code": None,
        "response_time_ms": None,
        "error": None,
    }

    try:
        response = await client.get(url)

        result["status_code"] = response.status_code

        if response.status_code != Config.EXPECTED_STATUS:
            result["error"] = "Unexpected status code"
        else:
            result["success"] = True

    except httpx.HTTPError as exc:
        result["error"] = type(exc).__name__

    result["response_time_ms"] = round((time.monotonic() - started) * 1000, 2)
    result["timestamp"] = time.time()

    return result