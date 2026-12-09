import os
import httpx
import time
import asyncio

from .config import Config
from .monitor import check_website


async def main():
    async with httpx.AsyncClient(timeout=Config.TIMEOUT) as client:
        while True:
            started = time.monotonic()

            result = await check_website(client, Config.WEBSITE)
            print(result)

            elapsed = time.monotonic() - started

            await asyncio.sleep(
                max(0, Config.INTERVAL - elapsed)
            )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")
