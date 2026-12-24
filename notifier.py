import asyncio
import json
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

class Broadcaster:
    def __init__(self):
        self._clients = set()

    def register(self):
        q = asyncio.Queue()
        self._clients.add(q)
        logger.debug(f"SSE client registered. Total clients: {len(self._clients)}")
        return q

    def unregister(self, q):
        self._clients.discard(q)
        logger.debug(f"SSE client unregistered. Total clients: {len(self._clients)}")

    async def broadcast(self, event: str, payload: Dict[str, Any]):
        data = json.dumps({"event": event, "payload": payload})
        logger.info(f"Broadcasting event: {event} to {len(self._clients)} client(s)")
        logger.debug(f"Broadcast payload: {payload.get('name', 'N/A') if isinstance(payload, dict) else 'N/A'}")
        
        for q in list(self._clients):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                logger.warning(f"Queue full for client, skipping broadcast")
                pass

broadcaster = Broadcaster()
