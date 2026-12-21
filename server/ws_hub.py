"""WebSocket hub for instant player refreshes and emergency alert broadcasts."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from fastapi import WebSocket

from . import db


class PlayerWSHub:
    def __init__(self) -> None:
        self._connections: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, screen_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.setdefault(str(screen_id), set()).add(ws)
        self._mark_screen_status(screen_id, "online")

    async def disconnect(self, screen_id: str, ws: WebSocket) -> None:
        async with self._lock:
            conns = self._connections.get(str(screen_id))
            if conns:
                conns.discard(ws)
                if not conns:
                    self._connections.pop(str(screen_id), None)
                    self._mark_screen_status(screen_id, "offline")

    def connected_screen_ids(self) -> List[str]:
        return sorted(self._connections.keys())

    def is_connected(self, screen_id: str) -> bool:
        return bool(self._connections.get(str(screen_id)))

    async def broadcast(self, event: Dict[str, Any], target_screen_ids: Optional[Set[str]] = None) -> int:
        payload = json.dumps(event)
        sent = 0
        dead: List[tuple[str, WebSocket]] = []
        async with self._lock:
            items = list(self._connections.items())
        for sid, conns in items:
            if target_screen_ids is not None and sid not in target_screen_ids:
                continue
            for ws in list(conns):
                try:
                    await ws.send_text(payload)
                    sent += 1
                except Exception:
                    dead.append((sid, ws))
        for sid, ws in dead:
            await self.disconnect(sid, ws)
        return sent

    async def push_refresh(self, reason: str = "manual", target_screen_ids: Optional[Set[str]] = None) -> int:
        return await self.broadcast(
            {
                "type": "refresh",
                "reason": reason,
                "ts": datetime.now(timezone.utc).isoformat(),
            },
            target_screen_ids=target_screen_ids,
        )

    @staticmethod
    def _mark_screen_status(screen_id: str, status: str) -> None:
        try:
            conn = db.get_conn()
            try:
                now_iso = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "UPDATE screens SET status = ?, last_seen = ? WHERE id = ?",
                    (status, now_iso, str(screen_id)),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass


hub = PlayerWSHub()
