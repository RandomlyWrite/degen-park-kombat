"""Server-authoritative hitbox detection and frame-data engine for Degen Park Kombat.

Tuned to match the frontend `index.html` schema (21-fighter SNES SF2 game-feel pass):
- Canvas: 960x540, FLOOR_Y = 468
- Fighter origin: feet center (x, y)
- Fighter hurtbox: width = 66, standing height = 122, crouching height = 84
- 11-bit `DpkInputCodec` bitmask (bits 0..8 dirs/actions + bit 9 DASH + bit 10 SUPER).
- Hitstop freeze frames, 2-in-1 light->special/super cancels, and 7-frame InputBuffer.
"""

from __future__ import annotations

from enum import IntFlag
from typing import Any, Dict, List, Optional, Tuple

# Stage & fighter dimensions matching index.html
STAGE_WIDTH = 960
STAGE_HEIGHT = 540
FLOOR_Y = 468

# Default fighter hurtbox (matches Fighter.width=66, Fighter.height=122)
HURTBOX: Dict[str, int] = {"w": 66, "h": 122}
CROUCH_HURTBOX: Dict[str, int] = {"w": 66, "h": 84}

# SF2 game-feel constants
HITSTOP_BLOCK = 2
HITSTOP_KO = 12
INPUT_BUFFER_FRAMES = 7

# Frame-data definitions covering both Degen Park Kombat's actual actions
# (`light`, `heavy`, `special`, `super`) and the generic `punch` / `kick` aliases.
ATTACK_DATA: Dict[str, Dict[str, Any]] = {
    "light": {
        "startup": 3,
        "active": 6,
        "recovery": 5,
        "hitbox": {"dx": 12, "dy": -96, "w": 68, "h": 64},
        "damage": 7,
        "chip_damage": 2,
        "knockback": 5.5,
        "hitstun": 14,
        "hitstop": 3,
        "cancels": ("special", "super"),
    },
    "heavy": {
        "startup": 7,
        "active": 10,
        "recovery": 13,
        "hitbox": {"dx": 12, "dy": -96, "w": 84, "h": 64},
        "damage": 15,
        "chip_damage": 4,
        "knockback": 11.0,
        "hitstun": 26,
        "hitstop": 8,
        "cancels": (),
    },
    "special": {
        "startup": 5,
        "active": 21,
        "recovery": 8,
        "hitbox": {"dx": 12, "dy": -96, "w": 92, "h": 64},
        "damage": 15,
        "chip_damage": 4,
        "knockback": 12.0,
        "hitstun": 26,
        "hitstop": 5,
        "cancels": (),
    },
    "super": {
        "startup": 7,
        "active": 25,
        "recovery": 10,
        "hitbox": {"dx": 12, "dy": -96, "w": 92, "h": 64},
        "damage": 24,
        "chip_damage": 6,
        "knockback": 15.0,
        "hitstun": 32,
        "hitstop": 10,
        "cancels": (),
    },
}

# Aliases matching starter spec naming (`punch` -> `light`, `kick` -> `heavy`)
ATTACK_DATA["punch"] = dict(
    ATTACK_DATA["light"],
    hitbox=dict(ATTACK_DATA["light"]["hitbox"]),
    cancels=tuple(ATTACK_DATA["light"]["cancels"]),
)
ATTACK_DATA["kick"] = dict(
    ATTACK_DATA["heavy"],
    hitbox=dict(ATTACK_DATA["heavy"]["hitbox"]),
    cancels=tuple(ATTACK_DATA["heavy"]["cancels"]),
)


class DpkInputBit(IntFlag):
    """11-bit input mask matching `window.DpkInputCodec.DPK_BITS` on the frontend."""

    LEFT = 1 << 0     # 1
    RIGHT = 1 << 1    # 2
    UP = 1 << 2       # 4
    DOWN = 1 << 3     # 8
    LIGHT = 1 << 4    # 16
    HEAVY = 1 << 5    # 32
    BLOCK = 1 << 6    # 64
    SPECIAL = 1 << 7  # 128
    TAUNT = 1 << 8    # 256
    DASH = 1 << 9     # 512 (bit 9)
    SUPER = 1 << 10   # 1024 (bit 10)


class InputBuffer:
    """Self-contained 7-frame fighting-game input buffer.

    Stores the most recent buffered attack action for `window` frames so presses
    during hitstun, hitstop, or late recovery execute on the first actionable frame.
    """

    def __init__(self, window: int = INPUT_BUFFER_FRAMES) -> None:
        self.window = max(1, int(window))
        self.action: Optional[str] = None
        self.frames_left: int = 0

    def push(self, action: Optional[str], frames: Optional[int] = None) -> None:
        if not action:
            return
        self.action = action
        self.frames_left = self.window if frames is None else max(1, int(frames))

    def tick(self) -> None:
        if self.frames_left > 0:
            self.frames_left -= 1
            if self.frames_left == 0:
                self.action = None

    def peek(self) -> Optional[str]:
        return self.action if self.frames_left > 0 else None

    def consume(self) -> Optional[str]:
        action = self.peek()
        if action is not None:
            self.action = None
            self.frames_left = 0
        return action

    def clear(self) -> None:
        self.action = None
        self.frames_left = 0


def decode_bitmask(mask: int) -> Dict[str, bool]:
    """Decode an 11-bit DpkInputCodec bitmask with neutral SOCD cleaning."""
    left = bool(mask & DpkInputBit.LEFT)
    right = bool(mask & DpkInputBit.RIGHT)
    up = bool(mask & DpkInputBit.UP)
    down = bool(mask & DpkInputBit.DOWN)

    # Neutral SOCD cleaning (matching frontend cleanSOCD)
    if left and right:
        left = False
        right = False
    if up and down:
        up = False
        down = False

    return {
        "left": left,
        "right": right,
        "up": up,
        "down": down,
        "light": bool(mask & DpkInputBit.LIGHT),
        "heavy": bool(mask & DpkInputBit.HEAVY),
        "block": bool(mask & DpkInputBit.BLOCK),
        "special": bool(mask & DpkInputBit.SPECIAL),
        "taunt": bool(mask & DpkInputBit.TAUNT),
        "dash": bool(mask & DpkInputBit.DASH),
        "super": bool(mask & DpkInputBit.SUPER),
    }


def _get_attack_data(attack_name: Optional[str]) -> Optional[Dict[str, Any]]:
    if not attack_name:
        return None
    return ATTACK_DATA.get(attack_name)


def can_cancel(
    current_attack: Optional[str],
    next_attack: Optional[str],
    has_connected: bool = True,
) -> bool:
    """Return True if `current_attack` can 2-in-1 cancel into `next_attack`."""
    if not has_connected or not current_attack or not next_attack:
        return False
    cur = _get_attack_data(current_attack)
    if cur is None or next_attack not in ATTACK_DATA:
        return False
    cancels: Tuple[str, ...] = tuple(cur.get("cancels", ()))
    return next_attack in cancels


def get_hitstop_frames(attack_name: Optional[str], blocked: bool = False, ko: bool = False) -> int:
    """Return SF2 hitstop freeze frames for a hit contact."""
    if ko:
        return HITSTOP_KO
    if blocked:
        return HITSTOP_BLOCK
    data = _get_attack_data(attack_name)
    if data is None:
        return 0
    return int(data.get("hitstop", 3))


def step_hitstop(players: Dict[str, Dict[str, Any]]) -> bool:
    """Decrement any active hitstop counters on fighters.

    Returns True if any fighter was frozen on this tick (caller may skip physics).
    """
    any_frozen = False
    for fighter in players.values():
        hs = int(fighter.get("hitstop", 0))
        if hs > 0:
            any_frozen = True
            fighter["hitstop"] = hs - 1
    return any_frozen


def get_hurtbox(fighter: Dict[str, Any]) -> Dict[str, float]:
    """Return the world-space AABB hurtbox for a fighter with feet-center (x, y) origin."""
    box = CROUCH_HURTBOX if fighter.get("crouching") else HURTBOX
    w = float(fighter.get("w", box["w"]))
    h = float(box["h"] if fighter.get("crouching") else fighter.get("h", box["h"]))
    return {
        "x": float(fighter["x"]) - w / 2.0,
        "y": float(fighter["y"]) - h,
        "w": w,
        "h": h,
    }


def get_active_hitbox(fighter: Dict[str, Any]) -> Optional[Dict[str, float]]:
    """Return the active world-space hitbox AABB for a fighter, mirrored by facing.

    Returns None when the fighter is not attacking, is in hitstun, or is outside
    the move's [startup, startup + active) active frame window.
    """
    if fighter.get("hitstun", 0) > 0:
        return None

    data = _get_attack_data(fighter.get("attack"))
    if data is None:
        return None

    tick = int(fighter.get("attack_tick", 0))
    startup = data["startup"]
    active = data["active"]
    if not (startup <= tick < startup + active):
        return None

    hb = data["hitbox"]
    facing = int(fighter.get("facing", 1))
    dx, dy, w, h = float(hb["dx"]), float(hb["dy"]), float(hb["w"]), float(hb["h"])
    fx, fy = float(fighter["x"]), float(fighter["y"])

    x = fx + dx if facing == 1 else fx - dx - w
    return {
        "x": x,
        "y": fy + dy,
        "w": w,
        "h": h,
    }


def boxes_overlap(a: Optional[Dict[str, float]], b: Optional[Dict[str, float]]) -> bool:
    """Axis-aligned bounding box (AABB) overlap test."""
    if not a or not b:
        return False
    return (
        a["x"] < b["x"] + b["w"]
        and a["x"] + a["w"] > b["x"]
        and a["y"] < b["y"] + b["h"]
        and a["y"] + a["h"] > b["y"]
    )


def _is_blocking_against(defender: Dict[str, Any], attacker: Dict[str, Any]) -> bool:
    """Facing-aware block check."""
    if defender.get("attack") is not None or defender.get("hitstun", 0) > 0:
        return False

    attacker_x = float(attacker["x"])
    defender_x = float(defender["x"])
    defender_facing = int(defender.get("facing", 1))

    facing_attacker = (
        (defender_facing == 1 and attacker_x >= defender_x)
        or (defender_facing == -1 and attacker_x <= defender_x)
    )
    if not facing_attacker:
        return False

    if defender.get("blocking"):
        return True

    inputs = defender.get("inputs") or {}
    if inputs.get("block"):
        return True
    if defender_facing == 1 and inputs.get("left"):
        return True
    if defender_facing == -1 and inputs.get("right"):
        return True
    return False


def resolve_combat_tick(players: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Evaluate hits for all players first, then apply damage/hitstun/hitstop fairly.

    Simultaneous hits on the same tick trade cleanly without first-mover bias.
    Sets `hit_registered = True` on the attacker so each swing only connects once.
    """
    events: List[Dict[str, Any]] = []
    player_ids = list(players.keys())
    if len(player_ids) < 2:
        return events

    # Phase 1: Snapshot pending hits before mutating either fighter
    pending_hits: List[Dict[str, Any]] = []
    for attacker_id in player_ids:
        attacker = players[attacker_id]
        if attacker.get("hp", 0) <= 0:
            continue
        if attacker.get("hit_registered"):
            continue
        attack_name = attacker.get("attack")
        data = _get_attack_data(attack_name)
        if data is None:
            continue

        hitbox = get_active_hitbox(attacker)
        if hitbox is None:
            continue

        for defender_id in player_ids:
            if defender_id == attacker_id:
                continue
            defender = players[defender_id]
            if defender.get("hp", 0) <= 0:
                continue
            if defender.get("invuln", 0) > 0:
                continue

            hurtbox = get_hurtbox(defender)
            if not boxes_overlap(hitbox, hurtbox):
                continue

            blocked = _is_blocking_against(defender, attacker)
            damage = int(data["chip_damage"] if blocked else data["damage"])
            knockback = float(data["knockback"]) * (0.4 if blocked else 1.0)
            direction = 1 if int(attacker.get("facing", 1)) == 1 else -1

            impact_x = (
                max(hitbox["x"], hurtbox["x"]) + min(hitbox["x"] + hitbox["w"], hurtbox["x"] + hurtbox["w"])
            ) / 2.0
            impact_y = (
                max(hitbox["y"], hurtbox["y"]) + min(hitbox["y"] + hitbox["h"], hurtbox["y"] + hurtbox["h"])
            ) / 2.0

            pending_hits.append({
                "attacker_id": attacker_id,
                "defender_id": defender_id,
                "attack": attack_name,
                "damage": damage,
                "blocked": blocked,
                "knockback_vx": direction * knockback,
                "hitstun": 0 if blocked else int(data["hitstun"]),
                "x": round(impact_x, 1),
                "y": round(impact_y, 1),
            })

    # Phase 2: Apply all snapshotted hits so simultaneous hits trade fairly
    for hit in pending_hits:
        attacker = players[hit["attacker_id"]]
        defender = players[hit["defender_id"]]

        attacker["hit_registered"] = True

        new_hp = max(0, int(defender.get("hp", 100)) - hit["damage"])
        defender["hp"] = new_hp
        defender["vx"] = hit["knockback_vx"]
        defender["x"] = max(40.0, min(float(STAGE_WIDTH - 40), float(defender["x"]) + hit["knockback_vx"]))

        ko = new_hp <= 0
        hitstop = get_hitstop_frames(hit["attack"], blocked=hit["blocked"], ko=ko)
        attacker["hitstop"] = max(int(attacker.get("hitstop", 0)), hitstop)
        defender["hitstop"] = max(int(defender.get("hitstop", 0)), hitstop)

        if not hit["blocked"]:
            defender["hitstun"] = max(int(defender.get("hitstun", 0)), hit["hitstun"])
            defender["attack"] = None
            defender["attack_tick"] = 0
            defender["hit_registered"] = False
            defender["state"] = "knockdown" if ko else "hitstun"

        events.append({
            "type": "hit_confirmed",
            "attacker": hit["attacker_id"],
            "defender": hit["defender_id"],
            "attack": hit["attack"],
            "damage": hit["damage"],
            "blocked": hit["blocked"],
            "ko": ko,
            "hitstop": hitstop,
            "x": hit["x"],
            "y": hit["y"],
        })

    return events


def advance_attack_ticks(players: Dict[str, Dict[str, Any]]) -> None:
    """Advance per-tick attack frame counters, honoring hitstop freeze frames."""
    for fighter in players.values():
        hs = int(fighter.get("hitstop", 0))
        if hs > 0:
            fighter["hitstop"] = hs - 1
            continue

        hitstun = int(fighter.get("hitstun", 0))
        if hitstun > 0:
            fighter["hitstun"] = hitstun - 1
            if fighter["hitstun"] == 0 and fighter.get("hp", 0) > 0:
                fighter["state"] = "idle"

        attack_name = fighter.get("attack")
        data = _get_attack_data(attack_name)
        if data is None:
            continue

        tick = int(fighter.get("attack_tick", 0)) + 1
        total_frames = int(data["startup"]) + int(data["active"]) + int(data["recovery"])
        if tick >= total_frames:
            fighter["attack"] = None
            fighter["attack_tick"] = 0
            fighter["hit_registered"] = False
            if fighter.get("hp", 0) > 0 and fighter.get("hitstun", 0) == 0:
                fighter["state"] = "idle"
        else:
            fighter["attack_tick"] = tick


def build_debug_boxes(players: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Optional[Dict[str, float]]]]:
    """Build per-player hurtbox and active hitbox snapshot for debug overlay rendering."""
    return {
        pid: {
            "hurtbox": get_hurtbox(fighter),
            "hitbox": get_active_hitbox(fighter),
        }
        for pid, fighter in players.items()
    }


def start_attack(fighter: Dict[str, Any], attack_name: str) -> bool:
    """Begin an attack move if able to act, supporting 2-in-1 light->special/super cancels."""
    if attack_name not in ATTACK_DATA:
        return False
    if fighter.get("hp", 0) <= 0 or fighter.get("hitstun", 0) > 0:
        return False
    cur_attack = fighter.get("attack")
    if cur_attack is not None:
        if not can_cancel(cur_attack, attack_name, bool(fighter.get("hit_registered"))):
            return False
    fighter["attack"] = attack_name
    fighter["attack_tick"] = 0
    fighter["hit_registered"] = False
    fighter["crouching"] = False
    fighter["state"] = "attack"
    return True


def _run_unit_tests() -> None:
    def make_fighter(x: float, facing: int, hp: int = 100, **kw: Any) -> Dict[str, Any]:
        f: Dict[str, Any] = {
            "x": x,
            "y": FLOOR_Y,
            "vx": 0.0,
            "facing": facing,
            "hp": hp,
            "state": "idle",
            "attack": None,
            "attack_tick": 0,
            "hit_registered": False,
            "hitstun": 0,
            "hitstop": 0,
            "crouching": False,
            "blocking": False,
            "invuln": 0,
            "inputs": {},
        }
        f.update(kw)
        return f

    # 1. Single-hit registration across multiple active ticks (with hitstop)
    players = {
        "p1": make_fighter(400, 1),
        "p2": make_fighter(470, -1),
    }
    assert start_attack(players["p1"], "light")
    all_events: List[Dict[str, Any]] = []
    for _ in range(25):
        all_events.extend(resolve_combat_tick(players))
        advance_attack_ticks(players)
    assert len(all_events) == 1, f"Expected 1 hit event, got {len(all_events)}"
    assert all_events[0]["damage"] == ATTACK_DATA["light"]["damage"]
    assert all_events[0]["hitstop"] == ATTACK_DATA["light"]["hitstop"] == 3
    assert players["p2"]["hp"] == 100 - ATTACK_DATA["light"]["damage"]
    assert players["p1"]["attack"] is None
    assert players["p1"]["attack_tick"] == 0
    assert players["p1"]["hit_registered"] is False

    # 2. Left/right facing mirroring
    p_right = make_fighter(400, 1, attack="punch", attack_tick=ATTACK_DATA["punch"]["startup"])
    p_left = make_fighter(400, -1, attack="punch", attack_tick=ATTACK_DATA["punch"]["startup"])
    hb_r = get_active_hitbox(p_right)
    hb_l = get_active_hitbox(p_left)
    assert hb_r is not None and hb_l is not None
    assert hb_r["x"] == 412.0 and hb_r["w"] == 68.0
    assert hb_l["x"] == 400.0 - 12.0 - 68.0 and hb_l["w"] == 68.0

    # 3. Facing-aware block check & chip damage + 0.4x knockback + 2-frame block hitstop
    players_block = {
        "p1": make_fighter(400, 1, attack="heavy", attack_tick=ATTACK_DATA["heavy"]["startup"]),
        "p2": make_fighter(475, -1, blocking=True),
    }
    ev_block = resolve_combat_tick(players_block)
    assert len(ev_block) == 1 and ev_block[0]["blocked"] is True
    assert ev_block[0]["hitstop"] == HITSTOP_BLOCK == 2
    assert ev_block[0]["damage"] == ATTACK_DATA["heavy"]["chip_damage"]
    assert abs(players_block["p2"]["vx"] - ATTACK_DATA["heavy"]["knockback"] * 0.4) < 1e-6
    assert players_block["p2"]["hitstun"] == 0

    # Facing away should NOT block
    players_back = {
        "p1": make_fighter(400, 1, attack="heavy", attack_tick=ATTACK_DATA["heavy"]["startup"]),
        "p2": make_fighter(475, 1, blocking=True),
    }
    ev_back = resolve_combat_tick(players_back)
    assert len(ev_back) == 1 and ev_back[0]["blocked"] is False
    assert ev_back[0]["hitstop"] == ATTACK_DATA["heavy"]["hitstop"] == 8
    assert ev_back[0]["damage"] == ATTACK_DATA["heavy"]["damage"]

    # 4. Simultaneous trades
    players_trade = {
        "p1": make_fighter(400, 1, attack="light", attack_tick=ATTACK_DATA["light"]["startup"]),
        "p2": make_fighter(470, -1, attack="light", attack_tick=ATTACK_DATA["light"]["startup"]),
    }
    ev_trade = resolve_combat_tick(players_trade)
    assert len(ev_trade) == 2
    assert {e["attacker"] for e in ev_trade} == {"p1", "p2"}
    assert players_trade["p1"]["attack"] is None
    assert players_trade["p2"]["attack"] is None

    # 5. Hitstun interrupts defender's startup attack
    players_int = {
        "p1": make_fighter(400, 1, attack="light", attack_tick=ATTACK_DATA["light"]["startup"]),
        "p2": make_fighter(470, -1, attack="heavy", attack_tick=1),
    }
    ev_int = resolve_combat_tick(players_int)
    assert len(ev_int) == 1 and ev_int[0]["attacker"] == "p1"
    assert players_int["p2"]["attack"] is None
    assert players_int["p2"]["hitstun"] == ATTACK_DATA["light"]["hitstun"]

    # 6. 11-bit DpkInputCodec decode_bitmask with DASH (512), SUPER (1024) & SOCD cleaning
    decoded = decode_bitmask(
        DpkInputBit.LEFT | DpkInputBit.RIGHT | DpkInputBit.DASH | DpkInputBit.SPECIAL | DpkInputBit.SUPER
    )
    assert DpkInputBit.SUPER == 1024
    assert decoded["left"] is False and decoded["right"] is False
    assert decoded["dash"] is True and decoded["special"] is True and decoded["super"] is True

    # 7. KO event flag & KO hitstop
    players_ko = {
        "p1": make_fighter(400, 1, attack="special", attack_tick=ATTACK_DATA["special"]["startup"]),
        "p2": make_fighter(475, -1, hp=10),
    }
    ev_ko = resolve_combat_tick(players_ko)
    assert len(ev_ko) == 1 and ev_ko[0]["ko"] is True and ev_ko[0]["hitstop"] == HITSTOP_KO

    # 8. 2-in-1 light -> special/super cancel window
    p_cancel = make_fighter(400, 1, attack="light", attack_tick=4, hit_registered=False)
    assert not start_attack(p_cancel, "special"), "Should not cancel light before connecting"
    p_cancel["hit_registered"] = True
    assert start_attack(p_cancel, "special"), "Connected light should cancel into special"
    assert p_cancel["attack"] == "special" and p_cancel["attack_tick"] == 0
    assert can_cancel("light", "super", has_connected=True)
    assert not can_cancel("heavy", "special", has_connected=True)

    # 9. 7-frame InputBuffer
    buf = InputBuffer()
    buf.push("special")
    for _ in range(6):
        buf.tick()
    assert buf.peek() == "special"
    assert buf.consume() == "special"
    assert buf.peek() is None
    buf.push("super")
    for _ in range(7):
        buf.tick()
    assert buf.peek() is None

    print("All Degen Park Kombat combat.py unit tests PASSED!")


if __name__ == "__main__":
    _run_unit_tests()
