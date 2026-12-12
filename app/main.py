import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .cluster import Cluster
from .config import Config
from .database import Database, event
from .failover import dns_loop
from .monitor import monitor_loop, revision
from .notifications import incident_loop
from .pages import router
from .settings import Settings
from .status import get_status

logger = logging.getLogger("uvicorn.mesh")


def task_done(task):
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error(
            "Background task failed: task=%s error=%s",
            task.get_coro().__name__,
            type(error).__name__,
            exc_info=error if Config.DEBUG else None,
        )

@asynccontextmanager
async def lifespan(app):
    logger.setLevel(logging.DEBUG if Config.DEBUG else logging.INFO)
    logger.info(
        "Starting node: node=%s peers=%s interval=%ss timeout=%ss max_age=%ss",
        Config.NODE_ID,
        len(Config.PEERS),
        Config.INTERVAL,
        Config.TIMEOUT,
        Config.MAX_MEASUREMENT_AGE,
    )
    database = Database(Config.DATABASE)
    settings = Settings(database)
    app.state.database = database
    app.state.settings = settings
    async with httpx.AsyncClient(timeout=Config.TIMEOUT) as client:
        cluster = Cluster(database, settings, client)
        app.state.cluster = cluster
        tasks = [
            asyncio.create_task(
                monitor_loop(client, database, lambda: settings.get("monitors"))
            ),
            asyncio.create_task(incident_loop(client, database, settings, cluster)),
        ]
        if Config.PEERS:
            tasks += [
                asyncio.create_task(cluster.sync_loop()),
                asyncio.create_task(cluster.election_loop()),
            ]
            if Config.DNS_ENABLED:
                tasks.append(asyncio.create_task(dns_loop(cluster, client)))
        for task in tasks:
            task.add_done_callback(task_done)
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            database.close()


app = FastAPI(lifespan=lifespan, title="uptime-mesh", version="0.1.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=Config.SESSION_SECRET,
    https_only=Config.DASHBOARD_HTTPS_ONLY,
    max_age=86400,
)
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static"
)
app.include_router(router)


@app.middleware("http")
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Uptime-Mesh-Node"] = Config.NODE_ID
    return response


@app.get("/api/status")
async def status(request: Request):
    state = request.app.state
    return get_status(state.database, state.settings.get("monitors"), state.cluster)


@app.post("/api/push/{monitor_id}")
async def push(monitor_id: str, request: Request):
    state = request.app.state
    monitor = next(
        (
            item
            for item in state.settings.get("monitors")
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
    state.database.add_events(
        [event("heartbeat", monitor_id, Config.NODE_ID, revision=revision(monitor))]
    )
    return {"success": True}


def internal_cluster(request):
    cluster = request.app.state.cluster
    authorization = request.headers.get("Authorization", "").encode()
    expected = cluster.headers["Authorization"].encode()
    if (
        not Config.PEERS
        or request.headers.get("X-Cluster-ID") != cluster.cluster_id
        or not secrets.compare_digest(authorization, expected)
    ):
        raise HTTPException(403, "Invalid cluster credentials or membership")
    return cluster


@app.get("/api/internal/sync")
async def sync(request: Request, cursor: int = 0, database_id: str = ""):
    return internal_cluster(request).sync_data(cursor, database_id)


class Vote(BaseModel):
    candidate: str
    term: int = Field(gt=0)


@app.post("/api/internal/vote")
async def vote(request: Request, ballot: Vote):
    cluster = internal_cluster(request)
    granted = cluster.grant(ballot.candidate, ballot.term)
    return {"node_id": Config.NODE_ID, "granted": granted, "term": cluster.vote["term"]}


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=Config.PORT,
        access_log=False,
    )
