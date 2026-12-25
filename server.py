"""Production FastAPI + WebSocket server for Degen Park Kombat (1v1 Live PvP).

Serves both the static Mini App frontend (`index.html` + `/assets`) and the
60 Hz server-authoritative WebSocket arena (`/ws`) from a single Railway service.

Environment variables:
  BOT_TOKEN            - Telegram BotFather token for initData HMAC-SHA256 verification.
  ALLOW_UNVERIFIED_WS  - Set to "1" to allow browser/dev connections without initData
                         even when BOT_TOKEN is set. (If BOT_TOKEN is unset, unverified
                         connections are allowed automatically for easy local testing.)
  PORT                 - Listening port (provided automatically by Railway).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Set
from urllib.parse import parse_qsl

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from combat import (
    FLOOR_Y,
    STAGE_WIDTH,
    advance_attack_ticks,
    build_debug_boxes,
    decode_bitmask,
    resolve_combat_tick,
    start_attack,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("dpk_server")

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ALLOW_UNVERIFIED_WS = os.environ.get("ALLOW_UNVERIFIED_WS", "0").strip() == "1"

TICK_RATE_HZ = 60
TICK_DT = 1.0 / TICK_RATE_HZ
WALK_SPEED = 4.6
DASH_SPEED = 11.5
JUMP_VELOCITY = -15.0
GRAVITY = 0.78
STAGE_MIN_X = 40.0
STAGE_MAX_X = float(STAGE_WIDTH - 40)
P1_START_X = 260.0
P2_START_X = float(STAGE_WIDTH - 260)
MAX_HP = 100
INIT_DATA_MAX_AGE_SECONDS = 3600


def verify_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int = INIT_DATA_MAX_AGE_SECONDS,
) -> Optional[Dict[str, str]]:
    """Verify Telegram Mini App initData string cryptographically via HMAC-SHA256.

    Returns parsed key/value pairs on success, or None if invalid/expired.
    """
    if not init_data or not bot_token:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    except Exception:
        return None

    received_hash = pairs.pop("hash", None)
    if not received_hash:
        return None

    try:
        auth_date = int(pairs.get("auth_date", "0") or 0)
    except ValueError:
        return None

    if abs(time.time() - auth_date) > max_age_seconds:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(calc_hash, received_hash):
        return None
    return pairs


def _auth_required() -> bool:
    return bool(BOT_TOKEN) and not ALLOW_UNVERIFIED_WS


def _generate_room_code(existing: Set[str]) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(100):
        code = "".join(secrets.choice(alphabet) for _ in range(4))
        if code not in existing:
            return code
    return secrets.token_hex(3).upper()


def _make_fighter(slot: str, fighter_idx: int = 0, name: str = "") -> Dict[str, Any]:
    start_x = P1_START_X if slot == "p1" else P2_START_X
    facing = 1 if slot == "p1" else -1
    return {
        "slot": slot,
        "fighterIndex": int(fighter_idx),
        "name": name or slot.upper(),
        "x": start_x,
        "y": float(FLOOR_Y),
        "vx": 0.0,
        "vy": 0.0,
        "facing": facing,
        "hp": MAX_HP,
        "displayHp": MAX_HP,
        "state": "idle",
        "attack": None,
        "attack_tick": 0,
        "hit_registered": False,
        "hitstun": 0,
        "crouching": False,
        "blocking": False,
        "invuln": 0,
        "inputs": {},
    }


def apply_player_input(fighter: Dict[str, Any], raw_mask: int) -> None:
    """Decode a 10-bit DpkInputCodec mask and update movement/action/jump physics."""
    inputs = decode_bitmask(int(raw_mask))
    fighter["inputs"] = inputs

    grounded = float(fighter["y"]) >= float(FLOOR_Y) - 0.5
    alive = int(fighter.get("hp", 0)) > 0
    in_hitstun = int(fighter.get("hitstun", 0)) > 0

    if alive and not in_hitstun:
        fighter["blocking"] = bool(inputs["block"])
        fighter["crouching"] = bool(inputs["down"]) and grounded and fighter.get("attack") is None

        if fighter.get("attack") is None:
            speed = DASH_SPEED if inputs["dash"] else WALK_SPEED
            move_dir = (-1 if inputs["left"] else 0) + (1 if inputs["right"] else 0)
            fighter["vx"] = float(move_dir * speed)

            if inputs["up"] and grounded:
                fighter["vy"] = JUMP_VELOCITY
                grounded = False
                fighter["state"] = "jump"
            elif move_dir != 0 and not inputs["block"] and grounded:
                fighter["state"] = "dash" if inputs["dash"] else "walk"
            elif inputs["taunt"] and grounded and move_dir == 0:
                fighter["state"] = "taunt"
            elif fighter["crouching"]:
                fighter["state"] = "crouch"
            elif grounded and fighter.get("state") in ("walk", "dash", "crouch", "taunt", "jump"):
                fighter["state"] = "idle"

        # Attack actions matching Degen Park Kombat schema
        if inputs["special"]:
            start_attack(fighter, "special")
        elif inputs["heavy"]:
            start_attack(fighter, "heavy")
        elif inputs["light"]:
            start_attack(fighter, "light")
    else:
        fighter["blocking"] = False

    # Integrate horizontal velocity + clamp stage bounds
    fighter["x"] = max(STAGE_MIN_X, min(STAGE_MAX_X, float(fighter["x"]) + float(fighter.get("vx", 0.0))))
    if fighter.get("attack") is not None or in_hitstun or not alive:
        fighter["vx"] = float(fighter.get("vx", 0.0)) * 0.82

    # Integrate vertical jump/gravity physics
    if not grounded or float(fighter.get("vy", 0.0)) < 0.0:
        fighter["vy"] = float(fighter.get("vy", 0.0)) + GRAVITY
        fighter["y"] = float(fighter["y"]) + float(fighter["vy"])
        if float(fighter["y"]) >= float(FLOOR_Y):
            fighter["y"] = float(FLOOR_Y)
            fighter["vy"] = 0.0
            if alive and not in_hitstun and fighter.get("attack") is None:
                fighter["state"] = "idle"


@dataclass
class Room:
    code: str
    sockets: Dict[str, WebSocket] = field(default_factory=dict)
    players: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    latest_inputs: Dict[str, int] = field(default_factory=dict)
    rematch_ready: Set[str] = field(default_factory=set)
    wins: Dict[str, int] = field(default_factory=lambda: {"p1": 0, "p2": 0})
    round: int = 1
    phase: str = "waiting"  # waiting | active | roundEnd | victory
    tick: int = 0
    debug_hitboxes: bool = False
    active: bool = False
    loop_task: Optional[asyncio.Task[None]] = None

    def next_free_slot(self) -> Optional[str]:
        if "p1" not in self.sockets:
            return "p1"
        if "p2" not in self.sockets:
            return "p2"
        return None

    def serialize_players(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for pid, f in self.players.items():
            out[pid] = {
                "slot": pid,
                "fighterIndex": int(f.get("fighterIndex", 0)),
                "name": f.get("name", pid.upper()),
                "x": round(float(f["x"]), 1),
                "y": round(float(f.get("y", FLOOR_Y)), 1),
                "vx": round(float(f.get("vx", 0.0)), 2),
                "vy": round(float(f.get("vy", 0.0)), 2),
                "facing": int(f.get("facing", 1)),
                "hp": int(f.get("hp", MAX_HP)),
                "state": f.get("state", "idle"),
                "attack": f.get("attack"),
                "attack_tick": int(f.get("attack_tick", 0)),
                "hitstun": int(f.get("hitstun", 0)),
                "crouching": bool(f.get("crouching", False)),
                "blocking": bool(f.get("blocking", False)),
            }
        return out

    async def send(self, slot: str, payload: Dict[str, Any]) -> None:
        ws = self.sockets.get(slot)
        if ws is None:
            return
        try:
            await ws.send_text(json.dumps(payload))
        except Exception:
            pass

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        if not self.sockets:
            return
        encoded = json.dumps(payload)
        dead: list[str] = []
        for slot, ws in list(self.sockets.items()):
            try:
                await ws.send_text(encoded)
            except Exception:
                dead.append(slot)
        for slot in dead:
            self.sockets.pop(slot, None)

    def reset_for_rematch(self) -> None:
        self.rematch_ready.clear()
        self.latest_inputs = {slot: 0 for slot in self.players}
        for slot, old in list(self.players.items()):
            self.players[slot] = _make_fighter(
                slot,
                fighter_idx=int(old.get("fighterIndex", 0)),
                name=str(old.get("name", slot.upper())),
            )
        self.phase = "active" if len(self.sockets) == 2 else "waiting"
        self.tick = 0

    def start_loop_if_needed(self) -> None:
        if self.active and self.loop_task is not None and not self.loop_task.done():
            return
        self.active = True
        self.loop_task = asyncio.create_task(self.run_loop())

    def stop_loop(self) -> None:
        self.active = False
        if self.loop_task is not None and not self.loop_task.done():
            self.loop_task.cancel()
        self.loop_task = None

    async def step_once(self) -> Dict[str, Any]:
        """Run one authoritative simulation tick and return the broadcast payload."""
        events: list[Dict[str, Any]] = []

        if self.phase == "active" and "p1" in self.players and "p2" in self.players:
            for pid, fighter in self.players.items():
                mask = int(self.latest_inputs.get(pid, 0))
                apply_player_input(fighter, mask)

            p1, p2 = self.players["p1"], self.players["p2"]
            if p1.get("attack") is None and p1.get("hitstun", 0) == 0:
                p1["facing"] = 1 if float(p2["x"]) >= float(p1["x"]) else -1
            if p2.get("attack") is None and p2.get("hitstun", 0) == 0:
                p2["facing"] = 1 if float(p1["x"]) >= float(p2["x"]) else -1

            events = resolve_combat_tick(self.players)
            advance_attack_ticks(self.players)

            for ev in events:
                if ev.get("ko"):
                    winner = ev["attacker"]
                    self.wins[winner] = self.wins.get(winner, 0) + 1
                    self.phase = "roundEnd"
                    break

        self.tick += 1
        payload: Dict[str, Any] = {
            "type": "state",
            "room": self.code,
            "tick": self.tick,
            "round": self.round,
            "phase": self.phase,
            "wins": dict(self.wins),
            "players": self.serialize_players(),
            "events": events,
        }
        if self.debug_hitboxes:
            payload["debug_boxes"] = build_debug_boxes(self.players)
        return payload

    async def run_loop(self) -> None:
        try:
            while self.active:
                t0 = time.monotonic()
                if self.phase == "active":
                    payload = await self.step_once()
                    await self.broadcast(payload)
                elapsed = time.monotonic() - t0
                await asyncio.sleep(max(0.001, TICK_DT - elapsed))
        except asyncio.CancelledError:
            pass


class RoomManager:
    def __init__(self) -> None:
        self.rooms: Dict[str, Room] = {}

    def get_or_create_room(self, code: Optional[str] = None) -> Room:
        if code:
            norm = code.strip().upper()[:8]
            if norm in self.rooms:
                return self.rooms[norm]
            room = Room(code=norm)
            self.rooms[norm] = room
            return room

        # Quick-match: join the first open 1-player room
        for room in self.rooms.values():
            if len(room.sockets) == 1 and room.next_free_slot() is not None:
                return room

        new_code = _generate_room_code(set(self.rooms.keys()))
        room = Room(code=new_code)
        self.rooms[new_code] = room
        return room

    def cleanup_if_empty(self, code: str) -> None:
        room = self.rooms.get(code)
        if room is not None and not room.sockets:
            room.stop_loop()
            self.rooms.pop(code, None)


manager = RoomManager()

app = FastAPI(title="Degen Park Kombat PvP Server", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")


@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({
        "status": "ok",
        "rooms": len(manager.rooms),
        "auth_required": _auth_required(),
        "tick_rate_hz": TICK_RATE_HZ,
    })


@app.get("/")
async def serve_index():
    for candidate in ("index.html", "index_14fighters_hitbox.html", "index_14fighters_autoload.html"):
        p = BASE_DIR / candidate
        if p.is_file():
            return FileResponse(str(p), media_type="text/html")
    return JSONResponse({"error": "index.html not found"}, status_code=404)


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()

    qp = websocket.query_params
    room_code_param = qp.get("room")
    init_data_param = qp.get("initData", "")
    verified = False

    if init_data_param and BOT_TOKEN:
        verified = verify_telegram_init_data(init_data_param, BOT_TOKEN) is not None

    room: Optional[Room] = None
    slot: Optional[str] = None

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                await websocket.send_text(json.dumps({"type": "error", "message": "Invalid JSON payload"}))
                continue

            msg_type = msg.get("type")

            if msg_type == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
                continue

            if msg_type == "join":
                if room is not None and slot is not None:
                    await websocket.send_text(json.dumps({"type": "error", "message": "Already joined a room"}))
                    continue

                init_data = str(msg.get("initData") or init_data_param or "")
                if BOT_TOKEN and init_data:
                    verified = verify_telegram_init_data(init_data, BOT_TOKEN) is not None

                if _auth_required() and not verified:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "message": "Invalid or missing Telegram initData",
                    }))
                    await websocket.close(code=4401)
                    return

                requested_room = msg.get("room") or room_code_param or None
                candidate = manager.get_or_create_room(requested_room)
                assigned_slot = candidate.next_free_slot()
                if assigned_slot is None:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "message": f"Room {candidate.code} is full",
                    }))
                    continue

                room = candidate
                slot = assigned_slot
                fighter_idx = int(msg.get("fighter", 0))
                display_name = str(msg.get("name", slot.upper()))[:24]

                room.sockets[slot] = websocket
                room.players[slot] = _make_fighter(slot, fighter_idx=fighter_idx, name=display_name)
                room.latest_inputs[slot] = 0

                status = "ready" if len(room.sockets) == 2 else "waiting"
                await room.send(slot, {
                    "type": "joined",
                    "room": room.code,
                    "slot": slot,
                    "player_count": len(room.sockets),
                    "status": status,
                    "verified": verified,
                    "players": room.serialize_players(),
                })

                if len(room.sockets) == 2:
                    room.phase = "active"
                    room.tick = 0
                    await room.broadcast({
                        "type": "match_start",
                        "room": room.code,
                        "round": room.round,
                        "players": room.serialize_players(),
                    })
                    room.start_loop_if_needed()
                continue

            # Guard: remaining messages require joining a room first
            if room is None or slot is None:
                await websocket.send_text(json.dumps({"type": "error", "message": "Send 'join' first"}))
                continue

            if msg_type == "input":
                try:
                    room.latest_inputs[slot] = int(msg.get("mask", 0)) & 0x3FF  # 10-bit mask (0..1023)
                except (TypeError, ValueError):
                    await room.send(slot, {"type": "error", "message": "Invalid input mask"})

            elif msg_type == "select_fighter":
                if slot in room.players and room.phase != "active":
                    room.players[slot]["fighterIndex"] = int(msg.get("fighter", 0))
                    await room.broadcast({
                        "type": "players_updated",
                        "players": room.serialize_players(),
                    })

            elif msg_type == "debug_toggle":
                room.debug_hitboxes = bool(msg.get("enabled", not room.debug_hitboxes))
                await room.broadcast({
                    "type": "debug_status",
                    "enabled": room.debug_hitboxes,
                })

            elif msg_type == "rematch":
                room.rematch_ready.add(slot)
                await room.broadcast({
                    "type": "rematch_status",
                    "ready": sorted(room.rematch_ready),
                })
                if len(room.sockets) == 2 and room.rematch_ready == {"p1", "p2"}:
                    room.round += 1
                    room.reset_for_rematch()
                    await room.broadcast({
                        "type": "match_start",
                        "room": room.code,
                        "round": room.round,
                        "players": room.serialize_players(),
                    })
                    room.start_loop_if_needed()

            else:
                await room.send(slot, {"type": "error", "message": f"Unknown message type: {msg_type}"})

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        log.warning("WebSocket error in room=%s slot=%s: %s", room.code if room else None, slot, exc)
    finally:
        if room is not None and slot is not None:
            room.sockets.pop(slot, None)
            room.latest_inputs.pop(slot, None)
            room.rematch_ready.discard(slot)
            if room.sockets:
                room.phase = "waiting"
                await room.broadcast({
                    "type": "opponent_left",
                    "slot": slot,
                    "player_count": len(room.sockets),
                })
            manager.cleanup_if_empty(room.code)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)
