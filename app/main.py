import asyncio
import secrets
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request

from .config import Config
from .database import Database, event
from .monitor import monitor_loop, revision
from .status import get_status


def get_monitors(database):
    return (
        Config.ENV_MONITORS
        if Config.ENV_MONITORS is not None
        else database.get("monitors", Config.DEFAULT_MONITORS)
    )


@asynccontextmanager
async def lifespan(app):
    database = Database(Config.DATABASE)
    app.state.database = database
    async with httpx.AsyncClient(timeout=Config.TIMEOUT) as client:
        task = asyncio.create_task(
            monitor_loop(client, database, lambda: get_monitors(database))
        )
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            database.close()


app = FastAPI(lifespan=lifespan)


@app.get("/")
@app.get("/api/status")
async def status(request: Request):
    database = request.app.state.database
    return get_status(database, get_monitors(database))


@app.post("/api/push/{monitor_id}")
async def push(monitor_id: str, request: Request):
    database = request.app.state.database
    monitor = next(
        (
            item
            for item in get_monitors(database)
            if item["id"] == monitor_id and item["type"] == "push"
        ),
        None,
    )
    if not monitor:
        raise HTTPException(404, "Push monitor not found")
    authorization = request.headers.get("Authorization", "")
    expected = "Bearer " + monitor["token"]
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Invalid heartbeat token")
    database.add_events(
        [event("heartbeat", monitor_id, Config.NODE_ID, revision=revision(monitor))]
    )
    return {"success": True}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=Config.PORT)
