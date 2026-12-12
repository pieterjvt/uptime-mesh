import asyncio
import logging
import time

import httpx

from .config import Config

logger = logging.getLogger("uvicorn.error")


async def dns_loop(cluster, client):
    url = (
        f"https://api.cloudflare.com/client/v4/zones/{Config.CF_ZONE_ID}"
        f"/dns_records/{Config.CF_RECORD_ID}"
    )
    headers = {"Authorization": "Bearer " + Config.CF_API_TOKEN}
    while True:
        if cluster.is_leader:
            try:
                async with asyncio.timeout(Config.DNS_TIMEOUT):
                    response = await client.get(url, headers=headers)
                    response.raise_for_status()
                    record = response.json()
                    if not record["success"]:
                        raise ValueError("Cloudflare could not read the record")
                    # Do not begin a DNS write near the end of the leadership lease.
                    if (
                        record["result"]["content"] != Config.DNS_TARGET
                        and cluster.leader_until - time.monotonic() > Config.DNS_TIMEOUT
                    ):
                        logger.info(
                            "DNS takeover attempt: node=%s term=%s target=%s",
                            Config.NODE_ID,
                            cluster.vote["term"],
                            Config.DNS_TARGET,
                        )
                        response = await client.patch(
                            url,
                            headers=headers,
                            json={"content": Config.DNS_TARGET},
                        )
                        response.raise_for_status()
                        if not response.json()["success"]:
                            raise ValueError("Cloudflare did not update the record")
                        logger.info("DNS takeover successful: node=%s", Config.NODE_ID)
            except (httpx.HTTPError, TimeoutError, ValueError) as exc:
                logger.warning("DNS update failed: %s", type(exc).__name__)
        await asyncio.sleep(Config.DNS_INTERVAL)
