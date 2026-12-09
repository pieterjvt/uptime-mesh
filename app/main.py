import os
import httpx
import asyncio

from .config import Config

async def fetch_url(client, url) -> httpx.Response | None:
    try:
        response = await client.get(url)
        response.raise_for_status()
        return response
    except httpx.HTTPError as exc:
        print(f"Request to {url} failed: {exc}")
        return None


async def main():
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            response = await fetch_url(client, Config.WEBSITE)
            if response is not None:
                print("Status:", response.status_code)

            await asyncio.sleep(Config.INTERVAL)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")
