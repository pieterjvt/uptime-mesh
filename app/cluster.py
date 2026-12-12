import asyncio
import hashlib
import json
import logging
import random
import time

import httpx

from .config import Config

logger = logging.getLogger("uvicorn.mesh")
SYNC_INTERVAL = 2
PEER_TIMEOUT = 2
LEASE = 10
LEASE_MARGIN = 2


class Cluster:
    def __init__(self, database, settings, client):
        self.database = database
        self.settings = settings
        self.client = client
        self.nodes = sorted([Config.NODE_ID, *Config.PEERS])
        self.quorum = len(self.nodes) // 2 + 1
        self.cluster_id = hashlib.sha256(json.dumps(self.nodes).encode()).hexdigest()
        self.headers = {
            "Authorization": "Bearer " + Config.CLUSTER_TOKEN,
            "X-Cluster-ID": self.cluster_id,
        }
        self.peers = {}
        self.vote = database.get("vote", {"term": 0, "candidate": None})
        self.seen_term = self.vote["term"]
        # A restarted voter waits out any lease it might have granted before stopping.
        self.grant_until = time.monotonic() + LEASE if self.vote["candidate"] else 0
        self.leader_until = 0
        self.next_attempt = time.monotonic() + random.uniform(0.2, 1.5)

    @property
    def is_leader(self):
        return not Config.PEERS or time.monotonic() < self.leader_until

    @property
    def leader(self):
        if self.is_leader:
            return Config.NODE_ID
        leaders = [
            node
            for node, peer in self.peers.items()
            if peer["leader"] and time.monotonic() - peer["seen"] < SYNC_INTERVAL * 3
        ]
        return leaders[0] if len(leaders) == 1 else None

    def node_status(self):
        leader = self.leader
        return [
            {
                "id": node,
                "online": node == Config.NODE_ID
                or (
                    node in self.peers
                    and time.monotonic() - self.peers[node]["seen"] < SYNC_INTERVAL * 3
                ),
                "leader": node == leader,
                "last_seen_age": (
                    0
                    if node == Config.NODE_ID
                    else (
                        round(time.monotonic() - self.peers[node]["seen"], 2)
                        if node in self.peers
                        else None
                    )
                ),
            }
            for node in self.nodes
        ]

    async def request(self, node, method, path, **kwargs):
        try:
            async with asyncio.timeout(PEER_TIMEOUT):
                response = await self.client.request(
                    method,
                    Config.PEERS[node].rstrip("/") + path,
                    headers=self.headers,
                    **kwargs,
                )
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.debug(
                "Peer request failed: node=%s method=%s path=%s error=%s",
                node,
                method,
                path,
                type(exc).__name__,
            )
            return None

    async def sync_peer(self, node):
        cursor = self.database.get("cursor:" + node, {"cursor": 0, "database_id": ""})
        result = await self.request(node, "GET", "/api/internal/sync", params=cursor)
        if not result or result["node_id"] != node:
            return
        self.peers[node] = {"seen": time.monotonic(), "leader": result["leader"]}
        self.seen_term = max(self.seen_term, result["term"])
        self.database.add_events(result["events"])
        self.database.set(
            "cursor:" + node,
            {
                "cursor": result["cursor"],
                "database_id": result["database_id"],
            },
        )
        self.settings.merge(result["settings"])
        if result["events"]:
            logger.debug(
                "Peer synchronized: node=%s events=%s cursor=%s",
                node,
                len(result["events"]),
                result["cursor"],
            )

    async def sync_loop(self):
        while True:
            await asyncio.gather(*(self.sync_peer(node) for node in Config.PEERS))
            await asyncio.sleep(SYNC_INTERVAL)

    def sync_data(self, cursor, database_id):
        return {
            **self.database.export(cursor, database_id),
            "node_id": Config.NODE_ID,
            "leader": self.is_leader,
            "term": self.vote["term"],
            "settings": self.settings.export(),
        }

    def grant(self, candidate, term):
        now = time.monotonic()
        proposed = {"candidate": candidate, "term": term}
        if candidate not in self.nodes or term < self.vote["term"]:
            return False
        if proposed != self.vote:
            if now < self.grant_until or term == self.vote["term"]:
                return False
            self.database.set("vote", proposed)
            self.vote = proposed
        self.seen_term = max(self.seen_term, term)
        self.grant_until = now + LEASE
        if candidate != Config.NODE_ID:
            self.next_attempt = self.grant_until + random.uniform(0.2, 1.5)
        return True

    async def campaign(self, term):
        started = time.monotonic()
        if not self.grant(Config.NODE_ID, term):
            return
        results = await asyncio.gather(
            *(
                self.request(
                    node,
                    "POST",
                    "/api/internal/vote",
                    json={"candidate": Config.NODE_ID, "term": term},
                )
                for node in Config.PEERS
            )
        )
        votes = 1
        for node, result in zip(Config.PEERS, results):
            if result and result["node_id"] == node:
                self.seen_term = max(self.seen_term, result["term"])
                votes += int(result["granted"])
        # A majority grants an exclusive lease. Use the send time, not the reply time.
        deadline = started + LEASE - LEASE_MARGIN
        if votes >= self.quorum and time.monotonic() < deadline:
            if not self.is_leader:
                logger.info(
                    "Elected leader: node=%s term=%s votes=%s",
                    Config.NODE_ID,
                    term,
                    votes,
                )
            self.leader_until = deadline
        elif not self.is_leader and self.vote == {
            "candidate": Config.NODE_ID,
            "term": term,
        }:
            # A failed candidate can release its own lease without granting authority.
            self.grant_until = 0

    async def election_loop(self):
        was_leader = False
        while True:
            now = time.monotonic()
            if self.is_leader:
                await self.campaign(self.vote["term"])
            elif now >= self.grant_until and now >= self.next_attempt:
                await self.campaign(self.seen_term + 1)
                wait_until = max(time.monotonic(), self.grant_until)
                self.next_attempt = wait_until + random.uniform(0.5, 2)
            if was_leader and not self.is_leader:
                logger.warning("Lost leadership: node=%s", Config.NODE_ID)
            was_leader = self.is_leader
            await asyncio.sleep(0.5 if not self.is_leader else SYNC_INTERVAL)
