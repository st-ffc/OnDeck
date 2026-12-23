"""WebSocket hub for instant player refreshes and emergency alert broadcasts."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from fastapi import WebSocket

from . import db

MAX_TOTAL_CONNECTIONS = 500
MAX_PER_SCREEN_CONNECTIONS = 8
MAX_PER_SCREEN_PREVIEWS = 8
SEND_TIMEOUT_SEC = 5.0


class PlayerWSHub:
    def __init__(self) -> None:
        self._connections: Dict[str, Set[WebSocket]] = {}
        self._previews: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def can_accept(self, screen_id: str) -> bool:
        sid = str(screen_id)
        async with self._lock:
            total = sum(len(s) for s in self._connections.values())
            if total >= MAX_TOTAL_CONNECTIONS:
                return False
            if len(self._connections.get(sid, set())) >= MAX_PER_SCREEN_CONNECTIONS:
                return False
            return True

    async def connect(self, screen_id: str, ws: WebSocket, subprotocol: Optional[str] = None) -> bool:
        sid = str(screen_id)
        if not await self.can_accept(sid):
            await ws.close(code=1008, reason="Connection limit reached")
            return False
        if subprotocol:
            await ws.accept(subprotocol=subprotocol)
        else:
            await ws.accept()
        async with self._lock:
            self._connections.setdefault(sid, set()).add(ws)
        await asyncio.to_thread(self._mark_screen_status, sid, "online")
        return True

    async def connect_preview(self, screen_id: str, ws: WebSocket) -> bool:
        sid = str(screen_id)
        async with self._lock:
            total = sum(len(s) for s in self._previews.values())
            if total >= MAX_TOTAL_CONNECTIONS or len(self._previews.get(sid, set())) >= MAX_PER_SCREEN_PREVIEWS:
                await ws.close(code=1008, reason="Preview connection limit reached")
                return False
        await ws.accept()
        async with self._lock:
            self._previews.setdefault(sid, set()).add(ws)
        return True

    async def disconnect(self, screen_id: str, ws: WebSocket) -> None:
        sid = str(screen_id)
        became_empty = False
        async with self._lock:
            conns = self._connections.get(sid)
            if conns:
                conns.discard(ws)
                if not conns:
                    self._connections.pop(sid, None)
                    became_empty = True
        if became_empty:
            await asyncio.to_thread(self._mark_screen_status, sid, "offline")

    async def disconnect_preview(self, screen_id: str, ws: WebSocket) -> None:
        sid = str(screen_id)
        async with self._lock:
            conns = self._previews.get(sid)
            if conns:
                conns.discard(ws)
                if not conns:
                    self._previews.pop(sid, None)

    def connected_screen_ids(self) -> List[str]:
        return sorted(self._connections.keys())

    def is_connected(self, screen_id: str) -> bool:
        return bool(self._connections.get(str(screen_id)))

    async def broadcast(self, event: Dict[str, Any], target_screen_ids: Optional[Set[str]] = None) -> int:
        payload = json.dumps(event)
        targets: List[tuple[str, WebSocket, bool]] = []
        async with self._lock:
            for sid, conns in list(self._connections.items()):
                if target_screen_ids is not None and sid not in target_screen_ids:
                    continue
                for ws in list(conns):
                    targets.append((sid, ws, False))
            for sid, conns in list(self._previews.items()):
                if target_screen_ids is not None and sid not in target_screen_ids:
                    continue
                for ws in list(conns):
                    targets.append((sid, ws, True))

        if not targets:
            return 0

        async def _send_one(sid: str, ws: WebSocket, is_prev: bool):
            try:
                await asyncio.wait_for(ws.send_text(payload), timeout=SEND_TIMEOUT_SEC)
                return True, (sid, ws, is_prev)
            except Exception:
                return False, (sid, ws, is_prev)

        results = await asyncio.gather(*(_send_one(s, w, p) for s, w, p in targets))
        sent = 0
        dead: List[tuple[str, WebSocket, bool]] = []
        for ok, item in results:
            if ok:
                if not item[2]:
                    sent += 1
            else:
                dead.append(item)
        for sid, ws, is_prev in dead:
            if is_prev:
                await self.disconnect_preview(sid, ws)
            else:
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
