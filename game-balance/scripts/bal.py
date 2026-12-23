#!/usr/bin/env python3
"""game-balance: one balance file per game, measured by a seeded simulator and checked against targets.

  bal.py init      write balance/balance.json (player, weapons, enemies, stages, economy, profiles, targets)
  bal.py check     measure every target metric (exact maths where possible, seeded Monte Carlo for the
                   rest), run the always-on checks, write balance/report/, exit 1 on a failed target
  bal.py table     the exact tables only: DPS, time to kill, time to die, upgrade prices
  bal.py whatif    the same seeds with some numbers changed: before -> after for every target
  bal.py solve     the value of one number that puts one metric on a target (bisection)
  bal.py guard     look in the game's source for balance numbers written outside the file
  bal.py selftest  the simulator against exact answers, and planted mistakes against the checks

Python 3.9+, standard library only. Techniques borrowed from MIT projects (see references/research.md):
a random stream per segment and common random numbers (chugligames/game-balance-audit), exact answers
next to simulated ones with a 95% interval, a "borderline" verdict inside sampling noise, goal seeking
(Kalivra, game-architect ttk.py), economy checks for money with nowhere to go (mechflow).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import random
import re
import sys
from functools import lru_cache
from pathlib import Path

SCHEMA = "game-balance.v1"
DEFAULT_FILE = "balance/balance.json"
TIME_CAP = 600.0  # seconds: an attempt that lasts longer is counted as lost and flagged

KNOWN = {
    "top": {"schema", "game", "player", "weapons", "enemies", "stages", "economy", "profiles", "sim", "targets", "allow", "notes"},
    "player": {"hp", "defense", "heal_between_stages", "level"},
    "level": {"base_xp", "growth", "max", "per_level"},
    "weapon": {"damage", "cooldown", "crit_chance", "crit_mult", "targets", "reach", "cost", "unlock_stage"},
    "enemy": {"hp", "armor", "damage", "attack_interval", "approach", "gold", "xp"},
    "stage": {"id", "waves", "clear_gold", "wave_gap"},
    "economy": {"currency", "start", "keep_on_death", "upgrades", "buy_order"},
    "upgrade": {"stat", "op", "value", "base_cost", "cost_growth", "max_level"},
    "profile": {"accuracy", "dodge", "uptime", "swing", "weapon", "buy_order"},
    "sim": {"seed", "runs", "on_death", "max_attempts", "focus", "builtin"},
}
UPGRADE_STATS = {"player.hp", "player.defense", "weapon.damage", "weapon.cooldown", "weapon.crit_chance", "economy.gold_gain"}

TEMPLATE = {
    "schema": SCHEMA,
    "game": "demo",
    "notes": "모든 수치는 여기에만 둔다. 게임 코드는 이 파일을 읽어 쓴다. 고친 뒤에는 bal.py check.",
    "player": {
        "hp": 100, "defense": 0, "heal_between_stages": 1.0,
        "level": {"base_xp": 40, "growth": 1.5, "max": 8, "per_level": {"hp": 6, "damage_mult": 0.04}},
    },
    "weapons": {
        "sword": {"damage": 10, "cooldown": 0.50, "crit_chance": 0.10, "crit_mult": 2.0, "targets": 2, "reach": "melee", "cost": 0},
        "bow": {"damage": 20, "cooldown": 0.65, "crit_chance": 0.20, "crit_mult": 2.0, "targets": 1, "reach": "ranged", "cost": 70},
        "staff": {"damage": 11, "cooldown": 0.90, "crit_chance": 0.05, "crit_mult": 2.0, "targets": 4, "reach": "ranged", "cost": 130},
    },
    "enemies": {
        "slime": {"hp": 18, "armor": 0, "damage": 5, "attack_interval": 1.4, "approach": 2.0, "gold": [2, 4], "xp": 4},
        "bat": {"hp": 12, "armor": 0, "damage": 4, "attack_interval": 0.9, "approach": 1.0, "gold": [3, 5], "xp": 5},
        "skeleton": {"hp": 40, "armor": 2, "damage": 10, "attack_interval": 1.5, "approach": 2.5, "gold": [6, 9], "xp": 10},
        "golem": {"hp": 420, "armor": 4, "damage": 20, "attack_interval": 2.0, "approach": 3.0, "gold": [40, 60], "xp": 60},
    },
    "stages": [
        {"id": "1", "clear_gold": 25, "waves": [
            [{"enemy": "slime", "count": 5, "every": 1.8}],
            [{"enemy": "slime", "count": 6, "every": 1.4}],
            [{"enemy": "slime", "count": 4, "every": 1.0}, {"enemy": "bat", "count": 2, "every": 2.0}]]},
        {"id": "2", "clear_gold": 30, "waves": [
            [{"enemy": "slime", "count": 6, "every": 1.4}, {"enemy": "bat", "count": 4, "every": 1.8}],
            [{"enemy": "bat", "count": 8, "every": 1.1}],
            [{"enemy": "slime", "count": 8, "every": 1.0}]]},
        {"id": "3", "clear_gold": 40, "waves": [
            [{"enemy": "skeleton", "count": 2, "every": 3.0}, {"enemy": "slime", "count": 6, "every": 1.2}],
            [{"enemy": "skeleton", "count": 3, "every": 2.5}, {"enemy": "bat", "count": 6, "every": 1.2}],
            [{"enemy": "skeleton", "count": 4, "every": 2.0}]]},
        {"id": "4", "clear_gold": 50, "waves": [
            [{"enemy": "slime", "count": 10, "every": 0.7}, {"enemy": "bat", "count": 6, "every": 1.0}],
            [{"enemy": "skeleton", "count": 3, "every": 2.0}, {"enemy": "slime", "count": 10, "every": 0.7}],
            [{"enemy": "bat", "count": 12, "every": 0.6}, {"enemy": "skeleton", "count": 2, "every": 3.0}]]},
        {"id": "5", "clear_gold": 120, "waves": [
            [{"enemy": "skeleton", "count": 3, "every": 2.0}, {"enemy": "bat", "count": 4, "every": 1.0}],
            [{"enemy": "skeleton", "count": 4, "every": 1.8}],
            [{"enemy": "golem", "count": 1, "every": 1.0}, {"enemy": "bat", "count": 4, "every": 3.0}]]},
    ],
    "economy": {
        "currency": "gold", "start": 0, "keep_on_death": 1.0,
        "buy_order": ["hp_up", "bow", "sharpen", "staff", "hp_up"],
        "upgrades": {
            "hp_up": {"stat": "player.hp", "op": "add", "value": 15, "base_cost": 30, "cost_growth": 1.5, "max_level": 4},
            "sharpen": {"stat": "weapon.damage", "op": "mul", "value": 1.12, "base_cost": 40, "cost_growth": 1.6, "max_level": 3},
        },
    },
    "profiles": {
        "careless": {"accuracy": 0.70, "dodge": 0.25, "uptime": 0.75, "swing": 0.25},
        "typical": {"accuracy": 0.80, "dodge": 0.40, "uptime": 0.85, "swing": 0.25},
        "expert": {"accuracy": 0.92, "dodge": 0.60, "uptime": 0.95, "swing": 0.15},
    },
    "sim": {"seed": 1, "runs": 300, "on_death": "retry", "max_attempts": 6, "focus": "typical"},
    "targets": [],
    "allow": [],
}


def die(msg: str, code: int = 2):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


# ----------------------------------------------------------------------------- file

def load(path: str) -> tuple[dict, str]:
    p = Path(path)
    if not p.exists():
        die(f"{path} 가 없다. 먼저 `bal.py init`으로 만든다.")
    raw = p.read_bytes()
    try:
        b = json.loads(raw)
    except ValueError as e:
        die(f"{path} 는 JSON이 아니다: {e}")
    return b, hashlib.sha256(raw).hexdigest()[:12]


def num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate(b: dict) -> list[str]:
    """Errors that make the file unusable. Returned, not raised, so all are shown at once."""
    e: list[str] = []
    if b.get("schema") != SCHEMA:
        e.append(f"schema 는 {SCHEMA!r} 여야 한다")
    for sec in ("player", "weapons", "enemies", "stages", "profiles"):
        if not b.get(sec):
            e.append(f"{sec} 가 비어 있다")
    if e:
        return e

    def need(obj, where, key, lo=None, hi=None, strict=False):
        v = obj.get(key)
        if not num(v):
            e.append(f"{where}.{key} 는 숫자여야 한다")
            return
        if lo is not None and (v <= lo if strict else v < lo):
            e.append(f"{where}.{key} = {v}: {lo}{'보다 커야' if strict else ' 이상이어야'} 한다")
        if hi is not None and v > hi:
            e.append(f"{where}.{key} = {v}: {hi} 이하여야 한다")

    need(b["player"], "player", "hp", 0, strict=True)
    for wid, w in b["weapons"].items():
        need(w, f"weapons.{wid}", "damage", 0, strict=True)
        need(w, f"weapons.{wid}", "cooldown", 0, strict=True)
        if w.get("reach", "melee") not in ("melee", "ranged"):
            e.append(f"weapons.{wid}.reach 는 melee 또는 ranged")
        if not 0 <= w.get("crit_chance", 0) <= 1:
            e.append(f"weapons.{wid}.crit_chance 는 0~1")
        if w.get("unlock_stage") is not None and str(w["unlock_stage"]) not in [str(s.get("id")) for s in b["stages"]]:
            e.append(f"weapons.{wid}.unlock_stage: 없는 스테이지 {w['unlock_stage']!r}")
    if not any(w.get("cost", 0) == 0 and w.get("unlock_stage") is None for w in b["weapons"].values()):
        e.append("시작 무기가 없다: cost 0 이고 unlock_stage 가 없는 무기가 하나는 있어야 한다")
    for eid, en in b["enemies"].items():
        need(en, f"enemies.{eid}", "hp", 0, strict=True)
        need(en, f"enemies.{eid}", "damage", 0)
        need(en, f"enemies.{eid}", "attack_interval", 0, strict=True)
        g = en.get("gold", [0, 0])
        if not (isinstance(g, list) and len(g) == 2 and num(g[0]) and num(g[1]) and 0 <= g[0] <= g[1]):
            e.append(f"enemies.{eid}.gold 는 [최소, 최대]")
    ids = [str(s.get("id")) for s in b["stages"]]
    if len(set(ids)) != len(ids) or "None" in ids:
        e.append("stages 의 id 는 모두 있어야 하고 서로 달라야 한다")
    if any("." in i or "*" in i for i in ids + list(b["weapons"]) + list(b["enemies"])):
        e.append("id 에는 점(.)과 별표(*)를 쓰지 않는다")
    for s in b["stages"]:
        if not s.get("waves"):
            e.append(f"stages.{s.get('id')}.waves 가 비어 있다")
        for wave in s.get("waves", []):
            for g in wave if isinstance(wave, list) else [wave]:
                if g.get("enemy") not in b["enemies"]:
                    e.append(f"stages.{s.get('id')}: 없는 적 {g.get('enemy')!r}")
                if not (isinstance(g.get("count"), int) and g["count"] >= 1):
                    e.append(f"stages.{s.get('id')}: count 는 1 이상의 정수")
    for pid, p in b["profiles"].items():
        for k in ("accuracy", "uptime"):
            if not (num(p.get(k)) and 0 < p[k] <= 1):
                e.append(f"profiles.{pid}.{k} 는 0 초과 1 이하")
        if not (num(p.get("dodge")) and 0 <= p["dodge"] < 1):
            e.append(f"profiles.{pid}.dodge 는 0 이상 1 미만")
        if not (num(p.get("swing", 0)) and 0 <= p.get("swing", 0) < 1):
            e.append(f"profiles.{pid}.swing 은 0 이상 1 미만")
        if p.get("weapon") is not None and p["weapon"] not in b["weapons"]:
            e.append(f"profiles.{pid}.weapon: 없는 무기 {p['weapon']!r}")
    eco = b.get("economy", {})
    for uid, u in eco.get("upgrades", {}).items():
        if uid in b["weapons"]:
            e.append(f"업그레이드와 무기의 id 가 겹친다: {uid}")
        if u.get("stat") not in UPGRADE_STATS:
            e.append(f"economy.upgrades.{uid}.stat 는 {sorted(UPGRADE_STATS)} 중 하나")
        if u.get("op") not in ("add", "mul"):
            e.append(f"economy.upgrades.{uid}.op 는 add 또는 mul")
        need(u, f"economy.upgrades.{uid}", "base_cost", 0)
        need(u, f"economy.upgrades.{uid}", "value")
        if not (isinstance(u.get("max_level"), int) and u["max_level"] >= 1):
            e.append(f"economy.upgrades.{uid}.max_level 은 1 이상의 정수")
    shop = set(b["weapons"]) | set(eco.get("upgrades", {}))
    for where, order in [("economy", eco.get("buy_order"))] + [(f"profiles.{k}", p.get("buy_order")) for k, p in b["profiles"].items()]:
        for i in order or []:
            if i not in shop:
                e.append(f"{where}.buy_order: 없는 항목 {i!r}")
    sim = b.get("sim", {})
    if sim.get("on_death", "retry") not in ("retry", "end"):
        e.append("sim.on_death 는 retry 또는 end")
    if sim.get("focus") is not None and sim["focus"] not in b["profiles"]:
        e.append(f"sim.focus: 없는 프로필 {sim['focus']!r}")
    for i, t in enumerate(b.get("targets", [])):
        if not isinstance(t.get("metric"), str):
            e.append(f"targets[{i}].metric 이 없다")
        p = t.get("profile")
        if p not in (None, "-", "*") and p not in b["profiles"]:
            e.append(f"targets[{i}].profile: 없는 프로필 {p!r}")
        for k in ("strong", "weak"):
            if t.get(k) is not None and t[k] not in b["profiles"]:
                e.append(f"targets[{i}].{k}: 없는 프로필 {t[k]!r}")
        if not any(k in t for k in ("min", "max", "shape", "max_step", "max_ratio", "min_gap", "max_gap")):
            e.append(f"targets[{i}] ({t.get('metric')}): min, max, shape, max_step, max_ratio, min_gap, max_gap 중 하나는 있어야 한다")
    return e


def unread_keys(b: dict) -> list[str]:
    """Keys the simulator does not read. They are the game's own; no check covers them."""
    out = []

    def scan(obj, known, where):
        for k in obj:
            if k not in KNOWN[known]:
                out.append(f"{where}.{k}" if where else k)

    scan(b, "top", "")
    scan(b["player"], "player", "player")
    scan(b["player"].get("level", {}), "level", "player.level")
    for i, w in b["weapons"].items():
        scan(w, "weapon", f"weapons.{i}")
    for i, en in b["enemies"].items():
        scan(en, "enemy", f"enemies.{i}")
    for s in b["stages"]:
        scan(s, "stage", f"stages.{s['id']}")
    scan(b.get("economy", {}), "economy", "economy")
    for i, u in b.get("economy", {}).get("upgrades", {}).items():
        scan(u, "upgrade", f"economy.upgrades.{i}")
    for i, p in b["profiles"].items():
        scan(p, "profile", f"profiles.{i}")
    scan(b.get("sim", {}), "sim", "sim")
    return out


def set_path(b: dict, path: str, expr: str):
    """weapons.sword.damage=14, stages.3.clear_gold=*1.5 (a list element is found by its id, then by index)."""
    toks = path.split(".")
    cur = b
    for i, t in enumerate(toks):
        last = i == len(toks) - 1
        if isinstance(cur, list):
            hit = [k for k, x in enumerate(cur) if isinstance(x, dict) and str(x.get("id")) == t]
            if hit:
                key = hit[0]
            elif t.isdigit() and int(t) < len(cur):
                key = int(t)
            else:
                die(f"--set {path}: {t!r} 를 찾을 수 없다")
        elif isinstance(cur, dict):
            if t not in cur and not last:
                die(f"--set {path}: {t!r} 를 찾을 수 없다")
            key = t
        else:
            die(f"--set {path}: {t!r} 앞이 값이다")
        if last:
            if expr[:1] in "*+" and expr[1:]:
                old = cur[key] if not isinstance(cur, dict) else cur.get(key)
                if not num(old):
                    die(f"--set {path}: 원래 값이 숫자가 아니라 {expr[0]} 를 쓸 수 없다")
                v = old * float(expr[1:]) if expr[0] == "*" else old + float(expr[1:])
            else:
                try:
                    v = json.loads(expr)
                except ValueError:
                    v = expr
            cur[key] = v
            return
        cur = cur[key]


def get_path(b: dict, path: str):
    cur = b
    for t in path.split("."):
        if isinstance(cur, list):
            hit = [x for x in cur if isinstance(x, dict) and str(x.get("id")) == t]
            cur = hit[0] if hit else cur[int(t)]
        else:
            cur = cur[t]
    return cur


# ----------------------------------------------------------------------------- randomness and statistics

def stream(*key) -> random.Random:
    """A random stream fixed by its key alone. One per run x stage x attempt, so changing stage 3
    leaves the luck of stage 4 as it was, and a what-if is compared on the same luck."""
    h = hashlib.sha256("|".join(str(k) for k in key).encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))


class Stat:
    __slots__ = ("value", "lo", "hi", "n", "kind", "src")

    def __init__(self, value, lo=None, hi=None, n=0, kind="exact", src="exact"):
        self.value, self.n, self.kind, self.src = value, n, kind, src
        self.lo = value if lo is None else lo
        self.hi = value if hi is None else hi

    def as_dict(self):
        r = lambda x: None if x is None else (round(x, 4) if math.isfinite(x) else str(x))
        return {"value": r(self.value), "lo": r(self.lo), "hi": r(self.hi), "n": self.n, "kind": self.kind, "src": self.src}


def rate(k: int, n: int, src="sim") -> Stat:
    if n == 0:
        return Stat(None, None, None, 0, "rate", src)
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return Stat(p, max(0.0, c - h), min(1.0, c + h), n, "rate", src)  # Wilson interval


def mean(xs: list, src="sim") -> Stat:
    n = len(xs)
    if n == 0:
        return Stat(None, None, None, 0, "mean", src)
    m = sum(xs) / n
    if n == 1:
        return Stat(m, m, m, 1, "mean", src)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    h = 1.96 * sd / math.sqrt(n)
    return Stat(m, m - h, m + h, n, "mean", src)


# ----------------------------------------------------------------------------- the model

def waves_of(stage: dict) -> list[list[dict]]:
    return [w if isinstance(w, list) else [w] for w in stage["waves"]]


def upgrade_cost(u: dict, level: int) -> int:
    """Price of going from `level` to `level + 1`."""
    return int(math.floor(u["base_cost"] * u.get("cost_growth", 1.0) ** level))


def xp_need(lv: dict, level: int) -> int:
    """XP to go from `level` to `level + 1`."""
    return int(math.floor(lv["base_xp"] * lv.get("growth", 1.0) ** (level - 1)))


class Build:
    """What the player has: money, XP, level, weapons, upgrade levels."""

    def __init__(self, b: dict):
        self.b = b
        eco = b.get("economy", {})
        self.gold = float(eco.get("start", 0))
        self.xp = 0.0
        self.level = 1
        self.weapons = [w for w, d in b["weapons"].items() if d.get("cost", 0) == 0 and d.get("unlock_stage") is None]
        self.up = {u: 0 for u in eco.get("upgrades", {})}
        self.earned = self.gold
        self.spent = 0.0
        self.order_at = 0

    def _mods(self, stat: str) -> tuple[float, float]:
        add, mul = 0.0, 1.0
        for uid, lvl in self.up.items():
            u = self.b["economy"]["upgrades"][uid]
            if lvl and u["stat"] == stat:
                if u["op"] == "add":
                    add += u["value"] * lvl
                else:
                    mul *= u["value"] ** lvl
        return add, mul

    def player(self) -> dict:
        p = self.b["player"]
        per = p.get("level", {}).get("per_level", {})
        a, m = self._mods("player.hp")
        da, dm = self._mods("player.defense")
        ga, gm = self._mods("economy.gold_gain")
        return {
            "hp": (p["hp"] + per.get("hp", 0) * (self.level - 1) + a) * m,
            "defense": (p.get("defense", 0) + per.get("defense", 0) * (self.level - 1) + da) * dm,
            "gold_gain": (1.0 + ga) * gm,
        }

    def weapon(self, wid: str) -> dict:
        w = self.b["weapons"][wid]
        per = self.b["player"].get("level", {}).get("per_level", {})
        a, m = self._mods("weapon.damage")
        ca, cm = self._mods("weapon.cooldown")
        ka, km = self._mods("weapon.crit_chance")
        return {
            "id": wid,
            "damage": (w["damage"] + a) * m * (1 + per.get("damage_mult", 0) * (self.level - 1)),
            "cooldown": max(0.02, (w["cooldown"] + ca) * cm),
            "crit_chance": min(1.0, max(0.0, (w.get("crit_chance", 0) + ka) * km)),
            "crit_mult": w.get("crit_mult", 2.0),
            "targets": int(w.get("targets", 1)),
            "ranged": w.get("reach", "melee") == "ranged",
        }

    def gain_xp(self, xp: float):
        lv = self.b["player"].get("level")
        if not lv:
            return
        self.xp += xp
        while self.level < lv.get("max", 1) and self.xp >= xp_need(lv, self.level):
            self.xp -= xp_need(lv, self.level)
            self.level += 1

    def offers(self, stage_pos: int) -> list[tuple[str, int]]:
        """What the shop sells now, with prices, in file order."""
        b = self.b
        ids = [str(s["id"]) for s in b["stages"]]
        out = []
        for wid, w in b["weapons"].items():
            if wid in self.weapons:
                continue
            if w.get("unlock_stage") is not None and ids.index(str(w["unlock_stage"])) > stage_pos:
                continue
            out.append((wid, int(w.get("cost", 0))))
        for uid, u in b.get("economy", {}).get("upgrades", {}).items():
            if self.up[uid] < u["max_level"]:
                out.append((uid, upgrade_cost(u, self.up[uid])))
        return out

    def buy(self, item: str, price: int):
        self.gold -= price
        self.spent += price
        if item in self.b["weapons"]:
            self.weapons.append(item)
        else:
            self.up[item] += 1

    def shop(self, stage_pos: int, order: list | None) -> list[str]:
        """With a buy order the bot saves for the next item on the list, then buys the cheapest thing
        it can afford. Without one it always buys the cheapest."""
        bought = []
        while True:
            offers = self.offers(stage_pos)
            if not offers:
                return bought
            pick = None
            if order and self.order_at < len(order):
                want = order[self.order_at]
                hit = [o for o in offers if o[0] == want]
                if not hit:  # already owned or maxed, or not sold yet
                    if want in self.weapons or (want in self.up and self.up[want] >= self.b["economy"]["upgrades"][want]["max_level"]):
                        self.order_at += 1
                        continue
                    return bought  # not unlocked yet: keep saving
                if hit[0][1] > self.gold:
                    return bought
                pick = hit[0]
                self.order_at += 1
            else:
                afford = [o for o in offers if o[1] <= self.gold]
                if not afford:
                    return bought
                pick = min(afford, key=lambda o: o[1])
            self.buy(*pick)
            bought.append(pick[0])


@lru_cache(maxsize=None)
def expected_attacks(hp: float, dmg: float, crit_c: float, crit_m: float, armor: float, acc: float) -> float:
    """Exact expected number of attacks to kill: a miss with 1 - acc, else a crit with crit_c.
    E(h) = (1 + acc(1-c) E(h-d) + acc c E(h-dc)) / acc."""
    d1 = max(1.0, dmg - armor)
    d2 = max(1.0, dmg * crit_m - armor)
    if hp / d1 > 400:  # renewal approximation for something that takes hundreds of hits
        return hp / (acc * ((1 - crit_c) * d1 + crit_c * d2))
    memo: dict[float, float] = {}

    def E(h: float) -> float:
        h = round(h, 6)
        if h <= 0:
            return 0.0
        if h in memo:
            return memo[h]
        v = 1.0 + acc * (1 - crit_c) * E(h - d1)
        if crit_c > 0:
            v += acc * crit_c * E(h - d2)
        memo[h] = v / acc
        return memo[h]

    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 5000))
    try:
        return E(hp)
    finally:
        sys.setrecursionlimit(old)


def ttk(w: dict, en: dict, acc: float = 1.0, uptime: float = 1.0) -> float:
    """Seconds one enemy takes: expected attacks x the time between attacks."""
    return expected_attacks(float(en["hp"]), float(w["damage"]), float(w["crit_chance"]), float(w["crit_mult"]),
                            float(en.get("armor", 0)), float(acc)) * w["cooldown"] / uptime


REHEARSALS = 12


def pick_weapon(build: Build, stage: dict, pname: str, prof: dict, seed, cache: dict) -> str:
    """The bot's choice. It rehearses the stage a few times with each weapon it owns (fixed streams,
    the same for every weapon) and takes the one that survives most, then keeps most health (to a
    tenth), then is fastest. A player who has learned what works, not one who reads the DPS."""
    if prof.get("weapon") in build.weapons:
        return prof["weapon"]
    if len(build.weapons) == 1:
        return build.weapons[0]
    key = (pname, str(stage["id"]), build.level, tuple(sorted(build.weapons)), tuple(sorted(build.up.items())))
    if key not in cache:
        player = build.player()
        best, best_score = build.weapons[0], None
        for wid in build.weapons:
            w = build.weapon(wid)
            rs = [fight(build.b, stage, player, w, prof, stream("rehearse", seed, stage["id"], k)) for k in range(REHEARSALS)]
            wins = [r for r in rs if r["win"]]
            score = (-len(wins),
                     -round(sum(r["hp"] for r in wins) / (len(wins) * player["hp"]), 1) if wins else 0.0,
                     sum(r["time"] for r in wins) / len(wins) if wins else -sum(r["kills"] for r in rs))
            if best_score is None or score < best_score:
                best, best_score = wid, score
        cache[key] = best
    return cache[key]


def fight(b: dict, stage: dict, player: dict, w: dict, prof: dict, rnd: random.Random, hp0: float | None = None) -> dict:
    """One attempt at a stage, event by event. Ties are resolved in a fixed order: spawn, the player's
    attack, then enemy attacks in spawn order."""
    form = 1.0 + prof.get("swing", 0.0) * (2.0 * rnd.random() - 1.0)  # a good or a bad attempt
    acc, dodge = min(1.0, prof["accuracy"] * form), min(0.95, prof["dodge"] * form)
    cd = w["cooldown"] / prof["uptime"]
    hp = player["hp"] if hp0 is None else hp0
    t, ready = 0.0, 0.0
    gold, xp, kills = 0.0, 0.0, 0
    for wave in waves_of(stage):
        spawns = []
        for gi, g in enumerate(wave):
            en = b["enemies"][g["enemy"]]
            for k in range(g["count"]):
                spawns.append((t + k * g.get("every", 1.0), gi, k, en))
        spawns.sort(key=lambda s: (s[0], s[1], s[2]))
        si, alive = 0, []
        while si < len(spawns) or alive:
            t_spawn = spawns[si][0] if si < len(spawns) else math.inf
            t_player = math.inf
            if alive:
                first = min(e["spawn"] if w["ranged"] else e["arrive"] for e in alive)
                t_player = max(ready, first)
            t_enemy, who = math.inf, None
            for e in alive:
                if e["next"] < t_enemy:
                    t_enemy, who = e["next"], e
            now = min(t_spawn, t_player, t_enemy)
            if now > TIME_CAP:
                return {"win": False, "time": TIME_CAP, "hp": hp, "gold": gold, "xp": xp, "capped": True, "kills": kills}
            t = now
            if t_spawn <= now:
                _, _, _, en = spawns[si]
                si += 1
                arrive = t + en.get("approach", 0.0)
                alive.append({"hp": float(en["hp"]), "spawn": t, "arrive": arrive, "next": arrive + en["attack_interval"], "en": en})
            elif t_player <= now:
                hit = [e for e in alive if (e["spawn"] if w["ranged"] else e["arrive"]) <= t][: w["targets"]]
                for e in hit:
                    r1, r2 = rnd.random(), rnd.random()
                    if r1 < acc:
                        dmg = w["damage"] * (w["crit_mult"] if r2 < w["crit_chance"] else 1.0)
                        e["hp"] -= max(1.0, dmg - e["en"].get("armor", 0))
                        if e["hp"] <= 0:
                            lo, hi = e["en"].get("gold", [0, 0])
                            gold += lo + int(rnd.random() * (hi - lo + 1))
                            xp += e["en"].get("xp", 0)
                            kills += 1
                alive = [e for e in alive if e["hp"] > 0]
                ready = t + cd
            else:
                if rnd.random() >= dodge:
                    hp -= max(1.0, who["en"]["damage"] - player["defense"]) if who["en"]["damage"] > 0 else 0.0
                    if hp <= 0:
                        return {"win": False, "time": t, "hp": 0.0, "gold": gold, "xp": xp, "capped": False, "kills": kills}
                who["next"] += who["en"]["attack_interval"]
        t += stage.get("wave_gap", 1.0)
    return {"win": True, "time": t - stage.get("wave_gap", 1.0), "hp": hp, "gold": gold, "xp": xp, "capped": False, "kills": kills}


def play_run(b: dict, pname: str, prof: dict, run: int, seed, acc: dict, shadow: bool, cache: dict):
    """One player from stage 1 to the end. Results go into `acc` (lists keyed by metric name)."""
    sim = b.get("sim", {})
    end_on_death = sim.get("on_death", "retry") == "end"
    max_attempts = 1 if end_on_death else int(sim.get("max_attempts", 6))
    keep = b.get("economy", {}).get("keep_on_death", 1.0)
    heal = b["player"].get("heal_between_stages", 1.0)
    order = prof.get("buy_order") or b.get("economy", {}).get("buy_order")
    build = Build(b)
    first_owned: dict[str, int] = {w: 1 for w in build.weapons}
    hp_carry = None
    deaths = 0
    left = earned_then = 0.0
    total_time = 0.0
    cleared_all = True
    for pos, st in enumerate(b["stages"]):
        sid = str(st["id"])
        acc[f"stage.{sid}.reach"].append(1)
        acc[f"level.{sid}"].append(build.level)
        income0 = build.earned
        attempts, cleared = 0, False
        while attempts < max_attempts:
            for item in build.shop(pos, order):
                first_owned.setdefault(item, pos + 1)
            left, earned_then = build.gold, build.earned
            if attempts == 0:
                acc[f"economy.wallet.{sid}"].append(build.gold)
            player = build.player()
            hp0 = None if hp_carry is None else min(player["hp"], hp_carry + heal * player["hp"])
            wid = pick_weapon(build, st, pname, prof, seed, cache)
            if shadow and attempts == 0:
                for other in b["weapons"]:
                    r = fight(b, st, player, build.weapon(other), prof, stream(seed, run, sid, 0), hp0)
                    acc[f"matchup.{sid}.{other}.death"].append(0 if r["win"] else 1)
                    if r["win"]:
                        acc[f"matchup.{sid}.{other}.time"].append(r["time"])
            r = fight(b, st, player, build.weapon(wid), prof, stream(seed, run, sid, attempts), hp0)
            acc[f"usage.{wid}"].append(1)
            acc["attempts.total"].append(1)
            acc["capped"].append(1 if r["capped"] else 0)
            total_time += r["time"]
            attempts += 1
            build.gain_xp(r["xp"])
            if attempts == 1:
                acc[f"stage.{sid}.death"].append(0 if r["win"] else 1)
            if r["win"]:
                got = (r["gold"] + st.get("clear_gold", 0)) * player["gold_gain"]
                build.gold += got
                build.earned += got
                acc[f"stage.{sid}.clear_time"].append(r["time"])
                acc[f"stage.{sid}.hp_left"].append(r["hp"] / player["hp"])
                hp_carry = r["hp"] if heal < 1.0 else None
                cleared = True
                break
            got = r["gold"] * player["gold_gain"] * keep
            build.gold += got
            build.earned += got
            deaths += 1
            hp_carry = None
        acc[f"stage.{sid}.stuck"].append(0 if cleared else 1)
        if cleared:
            acc[f"stage.{sid}.attempts"].append(attempts)
        acc[f"economy.income.{sid}"].append(build.earned - income0)
        acc[f"economy.earned.{sid}"].append(build.earned)
        if not cleared:
            cleared_all = False
            break
    acc["run.clear"].append(1 if cleared_all else 0)
    acc["run.deaths"].append(deaths)
    acc["run.time"].append(total_time)
    acc["economy.earned_total"].append(build.earned)
    acc["economy.spent_total"].append(build.spent)
    if earned_then > 0:  # at the last shop visit: the last stage's reward can never be spent
        acc["economy.unspent_share"].append(left / earned_then)
    for item in list(b["weapons"]) + list(b.get("economy", {}).get("upgrades", {})):
        acc[f"economy.owned.{item}.rate"].append(1 if item in first_owned else 0)
        if item in first_owned:
            acc[f"economy.owned.{item}.stage"].append(first_owned[item])
    for uid, u in b.get("economy", {}).get("upgrades", {}).items():
        acc[f"economy.maxed.{uid}.rate"].append(1 if build.up[uid] >= u["max_level"] else 0)


class Lists(dict):
    def __missing__(self, k):
        self[k] = []
        return self[k]


def focus_of(b: dict) -> str:
    f = b.get("sim", {}).get("focus")
    return f or ("typical" if "typical" in b["profiles"] else next(iter(b["profiles"])))


def measure(b: dict, runs: int | None = None, seed=None, stages: bool = True) -> dict:
    """Every metric: M[profile][name] = Stat. Profile "-" holds what does not depend on the player."""
    sim = b.get("sim", {})
    runs = int(runs or sim.get("runs", 300))
    seed = sim.get("seed", 1) if seed is None else seed
    M: dict[str, dict[str, Stat]] = {"-": {}}
    base = Build(b)
    player0 = base.player()
    for wid in b["weapons"]:
        w = base.weapon(wid)
        M["-"][f"dps.{wid}"] = Stat(w["damage"] * (1 + w["crit_chance"] * (w["crit_mult"] - 1)) / w["cooldown"])
        M["-"][f"cost.{wid}"] = Stat(float(b["weapons"][wid].get("cost", 0)))
        for eid, en in b["enemies"].items():
            M["-"][f"hits.{wid}.{eid}"] = Stat(float(math.ceil(en["hp"] / max(1.0, w["damage"] - en.get("armor", 0)))))
    total_cost = sum(w.get("cost", 0) for w in b["weapons"].values())
    for uid, u in b.get("economy", {}).get("upgrades", {}).items():
        c = sum(upgrade_cost(u, k) for k in range(u["max_level"]))
        M["-"][f"cost.{uid}"] = Stat(float(c))
        total_cost += c
    M["-"]["economy.cost_total"] = Stat(float(total_cost))
    for st in b["stages"]:
        sid = str(st["id"])
        gs = [g for wave in waves_of(st) for g in wave]
        M["-"][f"stage.{sid}.enemy_hp"] = Stat(float(sum(g["count"] * b["enemies"][g["enemy"]]["hp"] for g in gs)))
        M["-"][f"stage.{sid}.enemy_count"] = Stat(float(sum(g["count"] for g in gs)))
    for pname, prof in b["profiles"].items():
        m = M[pname] = {}
        for wid in b["weapons"]:
            w = base.weapon(wid)
            for eid, en in b["enemies"].items():
                m[f"ttk.{wid}.{eid}"] = Stat(ttk(w, en, prof["accuracy"], prof["uptime"]))
        for eid, en in b["enemies"].items():
            d = max(1.0, en["damage"] - player0["defense"]) if en["damage"] > 0 else 0.0
            m[f"ttd.{eid}"] = Stat(math.inf if d == 0 else math.ceil(player0["hp"] / d) / (1 - prof["dodge"]) * en["attack_interval"])
    if not stages or sim.get("builtin", True) is False:
        return M
    foc = focus_of(b)
    for pname, prof in b["profiles"].items():
        acc, cache = Lists(), {}
        for run in range(runs):
            play_run(b, pname, prof, run, seed, acc, pname == foc, cache)
        m = M[pname]
        for st in b["stages"]:
            sid = str(st["id"])
            reach = len(acc[f"stage.{sid}.reach"])
            m[f"stage.{sid}.death_rate"] = rate(sum(acc[f"stage.{sid}.death"]), len(acc[f"stage.{sid}.death"]))
            m[f"stage.{sid}.reach_rate"] = rate(reach, runs)
            m[f"stage.{sid}.stuck_rate"] = rate(sum(acc[f"stage.{sid}.stuck"]), len(acc[f"stage.{sid}.stuck"]))
            for k in ("attempts", "clear_time", "hp_left"):
                m[f"stage.{sid}.{k}"] = mean(acc[f"stage.{sid}.{k}"])
            m[f"level.{sid}"] = mean(acc[f"level.{sid}"])
            for k in ("wallet", "income", "earned"):
                m[f"economy.{k}.{sid}"] = mean(acc[f"economy.{k}.{sid}"])
            if pname == foc:
                for wid in b["weapons"]:
                    d = acc[f"matchup.{sid}.{wid}.death"]
                    m[f"matchup.{sid}.{wid}.death_rate"] = rate(sum(d), len(d))
                    m[f"matchup.{sid}.{wid}.clear_time"] = mean(acc[f"matchup.{sid}.{wid}.time"])
        m["run.clear_rate"] = rate(sum(acc["run.clear"]), runs)
        m["run.deaths"] = mean(acc["run.deaths"])
        m["run.time"] = mean(acc["run.time"])
        m["run.capped_rate"] = rate(sum(acc["capped"]), len(acc["capped"]))
        m["economy.earned_total"] = mean(acc["economy.earned_total"])
        m["economy.spent_total"] = mean(acc["economy.spent_total"])
        m["economy.unspent_share"] = mean(acc["economy.unspent_share"])
        tot = len(acc["attempts.total"])
        for wid in b["weapons"]:
            m[f"usage.{wid}"] = rate(len(acc[f"usage.{wid}"]), tot)
        for item in list(b["weapons"]) + list(b.get("economy", {}).get("upgrades", {})):
            m[f"economy.owned.{item}.rate"] = rate(sum(acc[f"economy.owned.{item}.rate"]), runs)
            m[f"economy.owned.{item}.stage"] = mean(acc[f"economy.owned.{item}.stage"])
        for uid in b.get("economy", {}).get("upgrades", {}):
            m[f"economy.maxed.{uid}.rate"] = rate(sum(acc[f"economy.maxed.{uid}.rate"]), runs)
    return M


def merge_measured(M: dict, path: str):
    """Numbers measured by the game's own code replace the built-in model's.
    {"source": "...", "metrics": {"typical": {"stage.1.death_rate": {"value": 0.1, "n": 200}, "run.time": 312}}}"""
    data = json.loads(Path(path).read_text())
    src = "game:" + str(data.get("source", Path(path).name))
    for pname, ms in data.get("metrics", {}).items():
        m = M.setdefault(pname, {})
        for name, v in ms.items():
            if not isinstance(v, dict):
                m[name] = Stat(float(v), src=src, kind="measured")
            elif v.get("lo") is not None and v.get("hi") is not None:
                # an interval the measurer already computed (balance-qa's is cluster-aware): keep it
                m[name] = Stat(v["value"], v["lo"], v["hi"], int(v.get("n", 0)), "measured", src)
            elif name.endswith("_rate") and v.get("n"):
                m[name] = rate(round(v["value"] * v["n"]), int(v["n"]), src)
            elif v.get("sd") is not None and v.get("n"):
                h = 1.96 * v["sd"] / math.sqrt(v["n"])
                m[name] = Stat(v["value"], v["value"] - h, v["value"] + h, int(v["n"]), "mean", src)
            else:
                m[name] = Stat(v["value"], v.get("lo"), v.get("hi"), int(v.get("n", 0)), "measured", src)


# ----------------------------------------------------------------------------- targets

def match(pattern: str, names) -> list[str]:
    pt = pattern.split(".")
    out = []
    for n in names:
        nt = n.split(".")
        if len(nt) == len(pt) and all(p == "*" or p == x for p, x in zip(pt, nt)):
            out.append(n)
    return out


def fmt(v) -> str:
    if v is None:
        return "없음"
    if not math.isfinite(v):
        return "∞"
    a = abs(v)
    if a < 0.005:
        return "0.00"
    return f"{v:.0f}" if a >= 100 else (f"{v:.1f}" if a >= 10 else f"{v:.2f}")


def show(s: Stat) -> str:
    if s.value is None:
        return "없음"
    if s.kind == "exact" or s.lo == s.hi:
        return fmt(s.value)
    return f"{fmt(s.value)} ({fmt(s.lo)}~{fmt(s.hi)})"


def want(t: dict) -> str:
    parts = []
    if "min" in t or "max" in t:
        parts.append(f"{t['min'] if 'min' in t else ''}~{t['max'] if 'max' in t else ''}")
    if "shape" in t:
        parts.append({"rise": "뒤로 갈수록 커짐", "fall": "뒤로 갈수록 작아짐", "flat": "고름"}.get(t["shape"], t["shape"]))
    if "max_step" in t:
        parts.append(f"한 단계에 +{t['max_step']} 이하")
    if "max_ratio" in t:
        parts.append(f"최대/최소 {t['max_ratio']}배 이하")
    if "min_gap" in t or "max_gap" in t:
        parts.append(f"{t.get('weak')}와 {t.get('strong')}의 차 {t.get('min_gap', '')}~{t.get('max_gap', '')}")
    return ", ".join(parts)


def judge(b: dict, M: dict) -> list[dict]:
    """One row per target. FAIL: outside the target. WARN: outside, but inside sampling noise."""
    foc = focus_of(b)
    rows = []

    def row(t, prof, status, got, note=""):
        rows.append({"metric": t["metric"], "target": t.get("target", t["metric"]), "profile": prof, "status": status, "got": got, "want": want(t),
                     "why": t.get("why", ""), "note": note})

    for t in b.get("targets", []):
        t = {**t, "target": t["metric"]}
        if "min_gap" in t or "max_gap" in t:
            strong, weak = t.get("strong"), t.get("weak")
            if not strong or not weak:
                row(t, "-", "FAIL", "", "min_gap, max_gap 에는 strong 과 weak 프로필이 필요하다")
                continue
            names = match(t["metric"], M.get(strong, {}))
            if not names:
                row(t, f"{weak}/{strong}", "FAIL", "측정값 없음", "이 이름의 지표가 없다")
            for n in names:
                s, w = M[strong][n], M.get(weak, {}).get(n)
                if w is None or s.value is None or w.value is None:
                    row({**t, "metric": n}, f"{weak}/{strong}", "FAIL", "측정값 없음")
                    continue
                gap = abs(w.value - s.value)
                noise = (w.hi - w.lo) / 2 + (s.hi - s.lo) / 2
                bad = (("min_gap" in t and gap < t["min_gap"]) or ("max_gap" in t and gap > t["max_gap"]))
                near = (("min_gap" in t and gap + noise >= t["min_gap"]) and ("max_gap" not in t or gap - noise <= t["max_gap"]))
                row({**t, "metric": n}, f"{weak}/{strong}", "PASS" if not bad else ("WARN" if near else "FAIL"),
                    f"{show(w)} / {show(s)}, 차 {fmt(gap)}", "표본 오차 안: runs 를 늘려 다시 잰다" if bad and near else "")
            continue
        profs = [p for p in M if p != "-"] if t.get("profile") == "*" else [t.get("profile")]
        for prof in profs:
            names = []
            if prof is None:  # the focus profile, else the profile-free metrics
                prof = foc if match(t["metric"], M.get(foc, {})) else "-"
            names = match(t["metric"], M.get(prof, {}))
            if not names:
                row(t, prof, "FAIL", "측정값 없음", "이 이름의 지표가 없다: 목표를 고치거나 게임의 측정값을 --measured 로 넣는다")
                continue
            stats = [(n, M[prof][n]) for n in names]
            if "min" in t or "max" in t:
                for n, s in stats:
                    if s.value is None:
                        row({**t, "metric": n}, prof, "FAIL", "없음", "한 번도 일어나지 않아 잴 수 없다")
                        continue
                    lo, hi = t.get("min", -math.inf), t.get("max", math.inf)
                    if lo <= s.value <= hi:
                        edge = s.lo < lo or s.hi > hi
                        row({**t, "metric": n}, prof, "PASS", show(s), "오차 범위가 경계에 걸친다" if edge else "")
                    else:
                        near = s.hi >= lo and s.lo <= hi
                        row({**t, "metric": n}, prof, "WARN" if near else "FAIL", show(s),
                            "표본 오차 안: runs 를 늘려 다시 잰다" if near else "")
            if "max_ratio" in t:
                vals = [(n, s.value) for n, s in stats if s.value is not None and s.value > 0]
                if len(vals) < 2:
                    row(t, prof, "FAIL", "측정값 없음", "비교할 값이 둘 이상 필요하다")
                else:
                    hi_n, hi_v = max(vals, key=lambda x: x[1])
                    lo_n, lo_v = min(vals, key=lambda x: x[1])
                    ratio = hi_v / lo_v
                    row(t, prof, "PASS" if ratio <= t["max_ratio"] else "FAIL",
                        f"{fmt(ratio)}배 ({hi_n} {fmt(hi_v)} / {lo_n} {fmt(lo_v)})")
            if "shape" in t or "max_step" in t:
                seq = [(n, s) for n, s in stats if s.value is not None]
                if len(seq) < 2:
                    row(t, prof, "FAIL", "측정값 없음", "곡선을 보려면 값이 둘 이상 필요하다")
                    continue
                sign = -1.0 if t.get("shape") == "fall" else 1.0
                dip = t.get("dip", 0.0)
                breath = {str(x) for x in t.get("breathers", [])}
                worst, notes = "PASS", []
                for (n0, a), (n1, c) in zip(seq, seq[1:]):
                    step = sign * (c.value - a.value)
                    noise_free = sign * (c.lo - a.hi) if sign > 0 else sign * (c.hi - a.lo)
                    is_breather = any(tok in breath for tok in n1.split("."))
                    if t.get("shape") in ("rise", "fall") and step < -dip and not is_breather:
                        sure = (c.hi < a.lo - dip) if sign > 0 else (c.lo > a.hi + dip)
                        worst = "FAIL" if sure else max(worst, "WARN", key=["PASS", "WARN", "FAIL"].index)
                        notes.append(f"{n0} {fmt(a.value)} → {n1} {fmt(c.value)}: 방향이 거꾸로")
                    if t.get("shape") == "flat" and abs(c.value - a.value) > t.get("max_step", dip):
                        worst = "FAIL"
                        notes.append(f"{n0} {fmt(a.value)} → {n1} {fmt(c.value)}: 고르지 않다")
                    if "max_step" in t and t.get("shape") != "flat" and step > t["max_step"]:
                        sure = noise_free > t["max_step"]
                        worst = "FAIL" if sure else max(worst, "WARN", key=["PASS", "WARN", "FAIL"].index)
                        notes.append(f"{n0} {fmt(a.value)} → {n1} {fmt(c.value)}: 한 단계에 +{fmt(step)} (벽)")
                row(t, prof, worst, " → ".join(fmt(s.value) for _, s in seq), "; ".join(notes))
    return rows


# ----------------------------------------------------------------------------- always-on checks

def lint(b: dict, M: dict, bible: str | None = None) -> list[dict]:
    """Checks that need no target. Each finding has a level, a check name, an id and a message."""
    out = []
    foc = focus_of(b)
    allow = {(a.get("check"), str(a.get("id"))) for a in b.get("allow", []) if isinstance(a, dict)}

    def add(level, check, ident, msg):
        if (check, str(ident)) in allow:
            level = "ALLOWED"
        out.append({"level": level, "check": check, "id": str(ident), "msg": msg})

    base = Build(b)
    p0 = base.player()
    used = {g["enemy"] for st in b["stages"] for wave in waves_of(st) for g in wave}
    for eid, en in b["enemies"].items():
        if eid not in used:
            add("WARN", "unused_enemy", eid, f"적 {eid}: 어느 스테이지에도 나오지 않는다")
            continue
        blocked = [wid for wid in b["weapons"] if base.weapon(wid)["damage"] - en.get("armor", 0) < 1.0]
        if len(blocked) == len(b["weapons"]):
            add("FAIL", "unkillable", eid, f"적 {eid}: 방어({en.get('armor', 0)})가 모든 무기의 피해 이상이라 한 대에 1씩만 들어간다")
        elif blocked:
            add("WARN", "unkillable", eid, f"적 {eid}: {', '.join(blocked)} 의 피해가 방어({en.get('armor', 0)})에 막힌다")
        if en["damage"] - p0["defense"] >= p0["hp"]:
            add("FAIL", "one_shot", eid, f"적 {eid}: 한 대({en['damage']})에 기본 체력({fmt(p0['hp'])})이 다 나간다")
    if not b.get("targets"):
        add("FAIL", "no_targets", "targets", "목표 지표가 없다. 검사한 것이 없으니 통과가 아니다")
    if "run.capped_rate" in M.get(foc, {}):  # the built-in stage simulation ran
        m = M[foc]
        sids = [str(s["id"]) for s in b["stages"]]
        if m["run.capped_rate"].value:
            add("WARN", "capped", "time", f"시도의 {m['run.capped_rate'].value:.1%}가 {TIME_CAP:.0f}초 제한에 걸렸다: 적을 못 잡고 버티기만 하는 구간이 있다")
        ps = list(b["profiles"].items())
        for (na, a), (nb, c) in ((x, y) for x in ps for y in ps):
            if na != nb and a["accuracy"] >= c["accuracy"] and a["dodge"] >= c["dodge"] and a["uptime"] >= c["uptime"]:
                da, dc = M[na]["run.deaths"], M[nb]["run.deaths"]
                if da.value is not None and dc.value is not None and da.lo > dc.hi:
                    add("FAIL", "skill_sanity", f"{na}>{nb}", f"더 잘하는 {na}가 {nb}보다 더 많이 죽는다({fmt(da.value)} / {fmt(dc.value)}): 수치나 모델이 이상하다")
        if all((m[f"stage.{s}.death_rate"].value or 0) == 0 for s in sids):
            add("WARN", "no_tension", foc, f"{foc} 플레이어가 어느 스테이지에서도 죽지 않는다: 긴장이 없다")
        last_reach = m[f"stage.{sids[-1]}.reach_rate"].value or 0
        if last_reach < 0.5:
            add("WARN", "wall", sids[-1], f"{foc} 플레이어의 {last_reach:.0%}만 마지막 스테이지에 닿는다: 앞에 벽이 있다")
        items = list(b["weapons"]) + list(b.get("economy", {}).get("upgrades", {}))
        if all((m[f"economy.owned.{i}.rate"].value or 0) >= 0.9 for i in items) and (m["economy.unspent_share"].value or 0) > 0.4 \
                and all((m[f"economy.maxed.{u}.rate"].value or 0) >= 0.9 for u in b.get("economy", {}).get("upgrades", {})):
            add("WARN", "no_sink", "economy", f"다 사고도 번 돈의 {m['economy.unspent_share'].value:.0%}가 남는다: 돈 쓸 곳이 없다")
        earned = m["economy.earned_total"].value or 0
        for i in items:
            if (m[f"economy.owned.{i}.rate"].value or 0) < 0.05 and M["-"][f"cost.{i}"].value > 0:
                first = b["weapons"][i].get("cost", 0) if i in b["weapons"] else upgrade_cost(b["economy"]["upgrades"][i], 0)
                add("WARN", "never_bought", i, f"{i}: {foc} 플레이어의 {m[f'economy.owned.{i}.rate'].value:.0%}만 산다(가격 {first}, 끝까지 번 돈 평균 {fmt(earned)})")
        if len(b["weapons"]) >= 2 and len(sids) >= 3:
            best_in, near_in = {w: 0 for w in b["weapons"]}, {w: 0 for w in b["weapons"]}
            for s in sids:
                sc = {}
                for w in b["weapons"]:
                    d, tm = m[f"matchup.{s}.{w}.death_rate"].value, m[f"matchup.{s}.{w}.clear_time"].value
                    sc[w] = (d if d is not None else 1.0, tm if tm is not None else TIME_CAP)
                bw = min(sc, key=lambda w: (round(sc[w][0] / 0.03), sc[w][1]))
                best_in[bw] += 1
                for w in sc:
                    if sc[w][0] <= sc[bw][0] + 0.05 and sc[w][1] <= sc[bw][1] * 1.15:
                        near_in[w] += 1
            costs = {w: b["weapons"][w].get("cost", 0) for w in b["weapons"]}
            for w in b["weapons"]:
                if best_in[w] == len(sids) and costs[w] <= min(c for x, c in costs.items() if x != w):
                    add("WARN", "dominant_weapon", w, f"무기 {w}: 가장 싼데 모든 스테이지에서 가장 좋다. 다른 무기를 살 이유가 없다")
                if near_in[w] == 0 and costs[w] > 0:
                    add("WARN", "dead_weapon", w, f"무기 {w}: 값({costs[w]})을 치르는데 어느 스테이지에서도 최선에 가깝지 않다")
    if bible and Path(bible).exists():
        try:
            art = json.loads(Path(bible).read_text())
            mo = art.get("motion", {})
            atk = mo.get("actions", {}).get("attack")
            if atk and mo.get("fps"):
                length = atk["frames"] / mo["fps"]
                for wid, w in b["weapons"].items():
                    if w["cooldown"] < length - 1e-9:
                        add("WARN", "anim_cooldown", wid, f"무기 {wid}: 쿨다운 {w['cooldown']}초가 공격 모션({atk['frames']}프레임, {length:.2f}초)보다 짧다. 모션이 끊기거나 실제 공격 간격이 길어진다")
        except (ValueError, KeyError, TypeError):
            add("WARN", "bible", bible, "아트 바이블을 읽지 못했다")
    return out


# ----------------------------------------------------------------------------- report

def verdict(rows: list[dict], finds: list[dict]) -> tuple[str, int, int]:
    fails = sum(r["status"] == "FAIL" for r in rows) + sum(f["level"] == "FAIL" for f in finds)
    warns = sum(r["status"] == "WARN" for r in rows) + sum(f["level"] == "WARN" for f in finds)
    return ("FAIL" if fails else ("WARN" if warns else "PASS")), fails, warns


def md_table(head: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def tables(b: dict, M: dict) -> str:
    foc = focus_of(b)
    ws, es = list(b["weapons"]), list(b["enemies"])
    parts = ["### 무기", md_table(["무기", "DPS(기본)", "가격", "한 번에 맞는 수", "거리"],
                               [[w, fmt(M["-"][f"dps.{w}"].value), b["weapons"][w].get("cost", 0), b["weapons"][w].get("targets", 1),
                                 b["weapons"][w].get("reach", "melee")] for w in ws])]
    parts += [f"### 적 하나를 잡는 시간(초, {foc}, 기본 능력치)", md_table(["무기 \\ 적"] + es, [[w] + [fmt(M[foc][f"ttk.{w}.{e}"].value) for e in es] for w in ws])]
    parts += ["### 적 하나에게 죽는 시간(초, 기본 체력)", md_table(["프로필"] + es, [[p] + [fmt(M[p][f"ttd.{e}"].value) for e in es] for p in b["profiles"]])]
    ups = b.get("economy", {}).get("upgrades", {})
    if ups:
        parts += ["### 업그레이드 가격", md_table(["업그레이드", "효과", "단계별 가격", "합계"],
                                           [[u, f"{d['stat']} {'+' if d['op'] == 'add' else '×'}{d['value']}",
                                             ", ".join(str(upgrade_cost(d, k)) for k in range(d["max_level"])), fmt(M["-"][f"cost.{u}"].value)] for u, d in ups.items()])]
    return "\n\n".join(parts)


def stage_tables(b: dict, M: dict) -> str:
    foc = focus_of(b)
    if "run.capped_rate" not in M.get(foc, {}):
        return "내장 스테이지 시뮬레이션을 돌리지 않았다(sim.builtin = false)."
    sids = [str(s["id"]) for s in b["stages"]]
    parts = ["### 스테이지별 첫 시도 사망률", md_table(["프로필"] + sids + ["끝까지 깬 비율", "총 사망", "총 시간(초)"],
                                             [[p] + [show(M[p][f"stage.{s}.death_rate"]) for s in sids] +
                                              [show(M[p]["run.clear_rate"]), fmt(M[p]["run.deaths"].value), fmt(M[p]["run.time"].value)] for p in b["profiles"]])]
    parts += [f"### 스테이지 흐름({foc})", md_table(["스테이지", "적 수", "적 체력 합", "클리어 시간(초)", "남은 체력", "시도 수", "들어갈 때 레벨", "들어갈 때 지갑", "번 돈"],
                                              [[s, fmt(M["-"][f"stage.{s}.enemy_count"].value), fmt(M["-"][f"stage.{s}.enemy_hp"].value)] +
                                               [fmt(M[foc][k].value) for k in (f"stage.{s}.clear_time", f"stage.{s}.hp_left", f"stage.{s}.attempts", f"level.{s}", f"economy.wallet.{s}", f"economy.income.{s}")]
                                               for s in sids])]
    items = list(b["weapons"]) + list(b.get("economy", {}).get("upgrades", {}))
    parts += [f"### 상점({foc})", md_table(["항목", "가격 합", "산 비율", "처음 산 스테이지(평균)", "쓰인 비율"],
                                         [[i, fmt(M["-"][f"cost.{i}"].value), show(M[foc][f"economy.owned.{i}.rate"]), fmt(M[foc][f"economy.owned.{i}.stage"].value),
                                           show(M[foc][f"usage.{i}"]) if i in b["weapons"] else "-"] for i in items]),
              f"번 돈 평균 {fmt(M[foc]['economy.earned_total'].value)}, 쓴 돈 {fmt(M[foc]['economy.spent_total'].value)}, "
              f"남긴 비율 {fmt(M[foc]['economy.unspent_share'].value)}, 살 수 있는 것 전부의 값 {fmt(M['-']['economy.cost_total'].value)}."]
    parts += [f"### 무기별 스테이지 결과({foc}, 같은 능력치와 같은 운에서 무기만 바꿈)",
              md_table(["무기"] + sids, [[w] + [f"{fmt(M[foc][f'matchup.{s}.{w}.death_rate'].value)} / {fmt(M[foc][f'matchup.{s}.{w}.clear_time'].value)}초" for s in sids] for w in b["weapons"]]),
              "칸은 사망률 / 클리어 시간."]
    return "\n\n".join(parts)


def write_report(b: dict, M: dict, rows: list[dict], finds: list[dict], sha: str, runs: int, seed, out: Path, file: str, measured: str | None):
    v, fails, warns = verdict(rows, finds)
    out.mkdir(parents=True, exist_ok=True)
    unread = unread_keys(b)
    lines = [f"# 밸런스 검사: {b.get('game', '')}", "",
             f"**결과: {v}** (FAIL {fails}, WARN {warns}). 파일 `{file}` sha {sha}, seed {seed}, runs {runs}.", "",
             "다시 만들기: `python3 \"$S/scripts/bal.py\" check`" + (f" `--measured {measured}`" if measured else ""), "",
             "## 목표 지표", "",
             md_table(["결과", "지표", "프로필", "측정(95% 구간)", "목표", "이유", "비고"],
                      [[r["status"], f"`{r['metric']}`", r["profile"], r["got"], r["want"], r["why"], r["note"]] for r in rows]) if rows else "목표가 없다.", "",
             "## 항상 하는 점검", "",
             "\n".join(f"- **{f['level']}** `{f['check']}`: {f['msg']}" for f in finds) if finds else "걸린 것이 없다.", "",
             "## 표", "", tables(b, M), "", stage_tables(b, M), "",
             "## 이 숫자가 말하지 않는 것", "",
             "- 플레이어는 세 숫자로만 모델링했다: " + "; ".join(f"{p}(명중 {d['accuracy']}, 회피 {d['dodge']}, 공격 유지 {d['uptime']})" for p, d in b["profiles"].items()) + ". 이 값은 가정이다. 실제 플레이 기록으로 맞춘 적이 없으면 사망률의 절대값은 믿지 않는다.",
             "- 이동, 지형, 패턴 회피, 조작감, 재미는 재지 않는다. 직접 플레이해서 확인한다.",
             ("- 시뮬레이터가 읽지 않는 값(게임 전용, 어떤 검사도 받지 않음): " + ", ".join(f"`{k}`" for k in unread) + ".") if unread else "- 파일의 모든 키를 시뮬레이터가 읽었다.",
             ]
    srcs = sorted({s.src for m in M.values() for s in m.values() if s.src.startswith("game:")})
    if srcs:
        lines.append("- 게임이 직접 잰 값이 섞여 있다: " + ", ".join(srcs) + ".")
    (out / "report.md").write_text("\n".join(lines) + "\n")
    (out / "report.json").write_text(json.dumps({
        "schema": "game-balance.report.v1", "game": b.get("game"), "file": file, "sha": sha, "seed": seed, "runs": runs,
        "verdict": v, "fails": fails, "warns": warns, "targets": rows, "findings": finds, "unread_keys": unread,
        "metrics": {p: {k: s.as_dict() for k, s in m.items()} for p, m in M.items()},
    }, ensure_ascii=False, indent=1) + "\n")


def print_result(b: dict, rows: list[dict], finds: list[dict], head: str):
    v, fails, warns = verdict(rows, finds)
    print(head)
    order = {"FAIL": 0, "WARN": 1, "PASS": 2}
    for r in sorted(rows, key=lambda r: order[r["status"]]):
        line = f"  {r['status']:4} {r['metric']} [{r['profile']}] {r['got']}  목표 {r['want']}"
        if r["why"]:
            line += f"  — {r['why']}"
        if r["note"]:
            line += f"  ({r['note']})"
        print(line)
    for f in finds:
        print(f"  {f['level']:4} {f['check']}: {f['msg']}")
    n_pass = sum(r["status"] == "PASS" for r in rows)
    print(f"목표 {len(rows)}줄: PASS {n_pass}, WARN {sum(r['status'] == 'WARN' for r in rows)}, FAIL {sum(r['status'] == 'FAIL' for r in rows)}"
          f" / 점검 {sum(f['level'] in ('FAIL', 'WARN') for f in finds)}건")
    print(f"결과: {v}")


# ----------------------------------------------------------------------------- commands

def cmd_init(a):
    p = Path(a.file)
    if p.exists() and not a.force:
        die(f"{a.file} 가 이미 있다. 덮어쓰려면 --force")
    b = copy.deepcopy(TEMPLATE)
    b["game"] = a.game
    b["targets"] = copy.deepcopy(EXAMPLE_TARGETS)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(dumps(b))
    print(json.dumps({"wrote": str(p), "next": "숫자와 targets 를 게임에 맞게 고친 뒤 bal.py check"}, ensure_ascii=False))


def dumps(b: dict) -> str:
    """JSON with one weapon, enemy, wave, upgrade, profile or target per line, so a diff reads well."""
    def one(x):
        return json.dumps(x, ensure_ascii=False)

    out = ["{"]
    keys = list(b)
    for ki, k in enumerate(keys):
        v, comma = b[k], "," if ki < len(keys) - 1 else ""
        if k in ("weapons", "enemies", "profiles") and isinstance(v, dict):
            body = ",\n".join(f"    {one(i)}: {one(d)}" for i, d in v.items())
            out.append(f"  {one(k)}: {{\n{body}\n  }}{comma}")
        elif k == "stages":
            body = []
            for s in v:
                rest = {x: y for x, y in s.items() if x != "waves"}
                ws = ",\n".join(f"        {one(w)}" for w in s["waves"])
                body.append("    {" + one(rest)[1:-1] + ', "waves": [\n' + ws + "\n      ]}")
            out.append(f"  {one(k)}: [\n" + ",\n".join(body) + f"\n  ]{comma}")
        elif k == "economy":
            rest = {x: y for x, y in v.items() if x != "upgrades"}
            ups = ",\n".join(f"      {one(i)}: {one(d)}" for i, d in v.get("upgrades", {}).items())
            out.append(f"  {one(k)}: {{\n    " + one(rest)[1:-1] + (",\n" if rest else "") + f'    "upgrades": {{\n{ups}\n    }}\n  }}{comma}')
        elif k in ("targets", "allow") and isinstance(v, list) and v:
            out.append(f"  {one(k)}: [\n" + ",\n".join(f"    {one(t)}" for t in v) + f"\n  ]{comma}")
        elif k == "player":
            out.append(f"  {one(k)}: {{\n" + ",\n".join(f"    {one(x)}: {one(y)}" for x, y in v.items()) + f"\n  }}{comma}")
        else:
            out.append(f"  {one(k)}: {one(v)}{comma}")
    out.append("}")
    return "\n".join(out) + "\n"


EXAMPLE_TARGETS = [
    {"metric": "ttk.sword.slime", "min": 0.8, "max": 1.6, "why": "잡몹은 기본 무기로 두세 번 휘두르면 잡힌다"},
    {"metric": "ttk.*.slime", "max": 3.0, "why": "잡몹은 어떤 무기로도 3초 안에 잡힌다"},
    {"metric": "ttk.bow.golem", "min": 15, "max": 30, "why": "보스는 단일 대상 무기로 15~30초"},
    {"metric": "stage.*.clear_time", "max_ratio": 2.0, "why": "스테이지 길이가 두 배 넘게 차이 나지 않는다"},
    {"metric": "stage.1.death_rate", "max": 0.05, "why": "첫 스테이지에서는 거의 안 죽는다"},
    {"metric": "stage.1.death_rate", "profile": "careless", "max": 0.25, "why": "서툰 사람도 첫 스테이지는 대개 넘긴다"},
    {"metric": "stage.*.death_rate", "shape": "rise", "max_step": 0.35, "dip": 0.05, "why": "난이도는 뒤로 갈수록 오르되 한 번에 벽이 되지 않는다"},
    {"metric": "stage.5.death_rate", "min": 0.25, "max": 0.60, "why": "보스 스테이지는 두세 번 만에 깬다"},
    {"metric": "stage.*.death_rate", "profile": "expert", "max": 0.25, "why": "잘하는 사람은 어디서든 대개 한 번에 깬다"},
    {"metric": "run.clear_rate", "min": 0.95, "why": "보통 사람은 재시도하면 끝을 본다"},
    {"metric": "run.clear_rate", "profile": "careless", "min": 0.60, "why": "서툰 사람도 절반 넘게 끝을 본다"},
    {"metric": "run.deaths", "strong": "expert", "weak": "careless", "min_gap": 2, "why": "실력이 결과를 바꾼다"},
    {"metric": "run.time", "min": 150, "max": 420, "why": "한 판은 2분 반에서 7분"},
    {"metric": "economy.owned.bow.stage", "min": 2, "max": 3.5, "why": "두 번째 무기는 2~3 스테이지에 산다"},
    {"metric": "economy.owned.staff.rate", "min": 0.8, "why": "세 번째 무기는 대부분 보스 전에 산다"},
    {"metric": "economy.unspent_share", "max": 0.30, "why": "번 돈은 대부분 쓸 곳이 있다"},
    {"metric": "usage.*", "min": 0.10, "why": "모든 무기가 실제로 쓰인다"},
]


def prepare(a) -> tuple[dict, str]:
    b, sha = load(a.file)
    for s in getattr(a, "set", None) or []:
        if "=" not in s:
            die(f"--set {s}: 경로=값 형식으로 쓴다")
        k, _, v = s.partition("=")
        set_path(b, k, v)
    errs = validate(b)
    if errs:
        for x in errs:
            print(f"error: {x}", file=sys.stderr)
        sys.exit(2)
    return b, sha


def run_check(b: dict, a) -> tuple[dict, list, list, int, object]:
    runs = int(a.runs or b.get("sim", {}).get("runs", 300))
    seed = b.get("sim", {}).get("seed", 1) if a.seed is None else a.seed
    M = measure(b, runs, seed)
    if getattr(a, "measured", None):
        merge_measured(M, a.measured)
    return M, judge(b, M), lint(b, M, getattr(a, "bible", None)), runs, seed


def cmd_check(a):
    b, sha = prepare(a)
    M, rows, finds, runs, seed = run_check(b, a)
    out = Path(a.out) if a.out else Path(a.file).parent / "report"
    write_report(b, M, rows, finds, sha, runs, seed, out, a.file, a.measured)
    print_result(b, rows, finds, f"game-balance check: {b.get('game', '')}  seed={seed} runs={runs} sha={sha}  → {out}/report.md")
    v, _, _ = verdict(rows, finds)
    sys.exit(1 if v == "FAIL" or (a.strict and v == "WARN") else 0)


def cmd_table(a):
    b, _ = prepare(a)
    print(tables(b, measure(b, stages=False)))


def cmd_whatif(a):
    if not a.set:
        die("--set 경로=값 이 하나 이상 필요하다")
    base, _ = load(a.file)
    errs = validate(base)
    if errs:
        die("; ".join(errs))
    b, _ = prepare(a)
    M0, r0, f0, runs, seed = run_check(base, a)
    M1, r1, f1, _, _ = run_check(b, a)
    print(f"game-balance whatif: {', '.join(a.set)}  seed={seed} runs={runs} (같은 시드, 파일은 바꾸지 않음)")
    key = lambda r: (r["metric"], r["profile"], r["want"])
    before = {key(r): r for r in r0}
    for r in r1:
        o = before.get(key(r))
        mark = "  " if o and o["status"] == r["status"] else "→ "
        print(f"  {mark}{(o['status'] if o else '-'):4} → {r['status']:4} {r['metric']} [{r['profile']}] {(o['got'] if o else '-')} → {r['got']}  목표 {r['want']}")
    k0 = {(f["check"], f["id"]): f for f in f0 if f["level"] in ("FAIL", "WARN")}
    k1 = {(f["check"], f["id"]): f for f in f1 if f["level"] in ("FAIL", "WARN")}
    for k in k1.keys() - k0.keys():
        print(f"  새로 생김 {k1[k]['level']} {k1[k]['check']}: {k1[k]['msg']}")
    for k in k0.keys() - k1.keys():
        print(f"  사라짐 {k0[k]['check']}: {k0[k]['msg']}")
    v0, v1 = verdict(r0, f0), verdict(r1, f1)
    print(f"결과: {v0[0]} (FAIL {v0[1]}, WARN {v0[2]}) → {v1[0]} (FAIL {v1[1]}, WARN {v1[2]})")
    sys.exit(1 if v1[0] == "FAIL" else 0)


def cmd_solve(a):
    b, _ = prepare(a)
    analytic = a.metric.split(".")[0] in ("ttk", "ttd", "dps", "hits", "cost")
    runs = int(a.runs or min(200, b.get("sim", {}).get("runs", 300)))
    prof = a.profile or focus_of(b)

    def f(x: float) -> float:
        c = copy.deepcopy(b)
        set_path(c, a.param, json.dumps(int(round(x)) if a.int else x))
        errs = validate(c)
        if errs:
            die(f"{a.param}={x}: {errs[0]}")
        M = measure(c, runs, a.seed, stages=not analytic)
        s = M.get(prof, {}).get(a.metric) or M["-"].get(a.metric)
        if s is None or s.value is None:
            die(f"지표 {a.metric} [{prof}] 를 잴 수 없다")
        return s.value

    cur = get_path(b, a.param)
    lo = a.lo if a.lo is not None else cur / 4
    hi = a.hi if a.hi is not None else cur * 4
    flo, fhi = f(lo), f(hi)
    if (flo - a.target) * (fhi - a.target) > 0:
        die(f"{a.param} 를 {fmt(lo)}~{fmt(hi)} 사이에서 바꿔도 {a.metric} 는 {fmt(flo)}~{fmt(fhi)} 라서 {a.target} 에 닿지 않는다. --lo, --hi 를 넓히거나 다른 숫자를 고른다", 1)
    best = min([(abs(flo - a.target), lo, flo), (abs(fhi - a.target), hi, fhi)])
    for _ in range(40):
        mid = (lo + hi) / 2
        if a.int:
            mid = float(round(mid))
            if mid in (lo, hi):
                break
        fm = f(mid)
        best = min(best, (abs(fm - a.target), mid, fm))
        if (flo - a.target) * (fm - a.target) <= 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
        if abs(hi - lo) < 1e-4 * max(1.0, abs(hi)):
            break
    x = int(round(best[1])) if a.int else round(best[1], 4)
    print(json.dumps({"param": a.param, "now": cur, "value": x, "metric": a.metric, "profile": prof, "target": a.target,
                      "got": round(best[2], 4), "runs": None if analytic else runs,
                      "note": "파일은 바꾸지 않았다. 값을 넣고 bal.py check 로 다른 목표가 깨지지 않는지 본다"}, ensure_ascii=False))


STAT_WORDS = r"(?:hp|health|damage|dmg|attack_?interval|cooldown|fire_?rate|crit_?(?:chance|mult|rate)?|armor|defen[cs]e|gold|coins?|price|cost|xp|exp|drop_?(?:rate|chance)|cost_?growth)"
# an identifier that is, or ends in, a stat word (hp, maxHp, SLIME_HP, baseDamage), given a number literal
HARD = re.compile(r"(?<![\w.])(?:this\.|self\.)?((?:[A-Za-z_]\w*?(?:_|(?<=[a-z])(?=[A-Z])))?" + STAT_WORDS + r")\s*(?::\s*(?:int|float|number)\s*)?[:=](?!=)\s*(-?\d+(?:\.\d+)?)\b", re.I)
SRC_EXT = {".js", ".mjs", ".ts", ".tsx", ".jsx", ".gd", ".cs", ".py", ".lua", ".rs", ".html"}
SKIP_DIR = {"node_modules", ".git", "dist", "build", "balance", "art", ".godot", "vendor", "__pycache__", ".claude"}


def cmd_guard(a):
    b, sha = load(a.file)
    root = Path(a.src)
    if not root.exists():
        die(f"{a.src} 가 없다")
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix in SRC_EXT and not (set(p.relative_to(root).parts[:-1]) & SKIP_DIR)]
    if not files:
        die(f"{a.src} 에 소스 파일이 없다", 1)
    name = Path(a.file).name
    loads, hard, text_all = [], [], []
    for p in sorted(files):
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        text_all.append(text)
        if name in text:
            loads.append(str(p))
        for i, line in enumerate(text.splitlines(), 1):
            if "balance-ok" in line or "balance" in line.lower().split("//")[0].split("#")[0]:
                continue
            for mm in HARD.finditer(line):
                if float(mm.group(2)) != 0:
                    hard.append(f"{p}:{i}: {line.strip()[:100]}")
                    break
    joined = "\n".join(text_all)
    ids = list(b.get("weapons", {})) + list(b.get("enemies", {})) + list(b.get("economy", {}).get("upgrades", {}))
    missing = [i for i in ids if not re.search(r"(?<![\w])" + re.escape(i) + r"(?![\w])", joined)]
    fails = 0
    print(f"game-balance guard: {a.src} ({len(files)}개 파일), {a.file} sha {sha}")
    if loads:
        print(f"  PASS {name} 를 읽는 곳: {', '.join(loads[:5])}")
    else:
        fails += 1
        print(f"  FAIL 소스 어디에도 {name} 가 없다: 게임이 이 파일을 읽지 않는다")
    if hard:
        print(f"  WARN 코드에 직접 적힌 수치로 보이는 줄 {len(hard)}개(파일에서 읽게 고치거나, 밸런스와 무관하면 줄 끝에 balance-ok 주석):")
        for h in hard[:40]:
            print(f"       {h}")
    else:
        print("  PASS 코드에 직접 적힌 수치로 보이는 줄이 없다")
    if missing:
        print(f"  참고 파일에는 있는데 소스에 이름이 안 나오는 id: {', '.join(missing)} (목록을 돌며 읽는 코드라면 정상)")
    rep = Path(a.file).parent / "report" / "report.json"
    if rep.exists():
        r = json.loads(rep.read_text())
        if r.get("sha") != sha:
            fails += 1
            print(f"  FAIL 마지막 검사는 다른 내용의 파일로 했다(sha {r.get('sha')}): bal.py check 를 다시 돌린다")
        else:
            print(f"  {'PASS' if r.get('verdict') != 'FAIL' else 'FAIL'} 마지막 검사 결과: {r.get('verdict')} (지금 파일과 같은 sha)")
            fails += r.get("verdict") == "FAIL"
    else:
        fails += 1
        print("  FAIL 검사 기록이 없다: bal.py check 를 돌린다")
    print("결과: " + ("FAIL" if fails else ("WARN" if hard else "PASS")))
    sys.exit(1 if fails or (a.strict and hard) else 0)


PLANTED = [
    ("기본 무기 피해 2배", ["weapons.sword.damage=*2"], ["ttk.sword.slime"]),
    ("보스 체력 3배", ["enemies.golem.hp=*3"], ["ttk.bow.golem", "stage.5.death_rate"]),
    ("3스테이지 적 수 폭증", ["stages.3.waves.0.0.count=12", "stages.3.waves.1.0.count=12"], ["stage.*.death_rate"]),
    ("처치 보상 4배", ["enemies.slime.gold=[8,16]", "enemies.bat.gold=[12,20]", "enemies.skeleton.gold=[24,36]"], ["economy.unspent_share"]),
    ("활 가격 10배", ["weapons.bow.cost=900"], ["economy.owned.bow.stage"]),
    ("방어가 피해보다 큰 적", ["enemies.skeleton.armor=40"], ["unkillable"]),
    ("한 대에 죽이는 적", ["enemies.golem.damage=500"], ["one_shot"]),
    ("회피가 통하지 않을 만큼 약한 적", ["enemies.slime.damage=0", "enemies.bat.damage=0", "enemies.skeleton.damage=0", "enemies.golem.damage=1"], ["run.deaths", "no_tension"]),
    ("목표를 다 지움", ["targets=[]"], ["no_targets"]),
]


def cmd_selftest(a):
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        ok &= bool(cond)
        print(f"  {'PASS' if cond else 'FAIL'} {name}" + (f": {detail}" if detail else ""))

    b = copy.deepcopy(TEMPLATE)
    b["targets"] = copy.deepcopy(EXAMPLE_TARGETS)
    check("예시 파일이 스키마를 지킨다", not validate(b), "; ".join(validate(b)))
    print("정확 계산과 시뮬레이션")
    w = {"id": "t", "damage": 7.0, "cooldown": 0.5, "crit_chance": 0.0, "crit_mult": 2.0, "targets": 1, "ranged": True}
    en = {"hp": 45, "armor": 2, "damage": 0, "attack_interval": 1.0, "approach": 0.0, "gold": [0, 0], "xp": 0}
    check("치명타 없는 무기의 TTK = ceil(체력/(피해-방어)) × 쿨다운", abs(ttk(w, en) - math.ceil(45 / 5) * 0.5) < 1e-9, f"{ttk(w, en)}")
    check("명중 0.8이면 기대 공격 수가 1/0.8배", abs(expected_attacks(45.0, 7.0, 0.0, 2.0, 2.0, 0.8) - 9 / 0.8) < 1e-9)
    w2 = dict(w, crit_chance=0.25, damage=9.0)
    prof = {"accuracy": 0.8, "dodge": 0.0, "uptime": 1.0}
    stage = {"id": "t", "waves": [[{"enemy": "e", "count": 1, "every": 1.0}]]}
    bb = {"enemies": {"e": en}}
    n = 4000
    counts = [fight(bb, stage, {"hp": 1e9, "defense": 0}, w2, prof, stream("selftest", i))["time"] / w2["cooldown"] + 1 for i in range(n)]
    s = mean(counts)
    exact = expected_attacks(45.0, 9.0, 0.25, 2.0, 2.0, 0.8)
    check(f"치명타·빗나감이 있는 1:1을 {n}번 시뮬레이션한 구간이 정확값을 포함한다", s.lo <= exact <= s.hi, f"정확 {exact:.3f}, 시뮬레이션 {s.value:.3f} ({s.lo:.3f}~{s.hi:.3f})")
    runs = a.runs or 200
    print(f"결정성과 예시 게임 (runs={runs})")
    M1, M2 = measure(b, runs, 1), measure(b, runs, 1)
    j = lambda M: json.dumps({p: {k: s.as_dict() for k, s in m.items()} for p, m in M.items()}, sort_keys=True)
    check("같은 시드는 같은 결과", j(M1) == j(M2))
    check("다른 시드는 다른 결과", j(M1) != j(measure(b, runs, 2)))
    rows, finds = judge(b, M1), lint(b, M1)
    v, fails, warns = verdict(rows, finds)
    bad = [r["metric"] for r in rows if r["status"] != "PASS"] + [f["check"] for f in finds if f["level"] in ("FAIL", "WARN")]
    check("예시 게임이 모든 목표를 통과한다", v == "PASS", f"{v} {bad}")
    print("일부러 깨뜨린 수치")
    for name, sets, expect in PLANTED:
        c = copy.deepcopy(b)
        for s_ in sets:
            k, _, val = s_.partition("=")
            set_path(c, k, val)
        errs = validate(c)
        if errs:
            check(name, False, f"스키마 오류 {errs}")
            continue
        M = measure(c, runs, 1)
        rows, finds = judge(c, M), lint(c, M)
        caught = {r["target"] for r in rows if r["status"] == "FAIL"} | {f["check"] for f in finds if f["level"] in ("FAIL", "WARN")}
        check(f"{name} ({', '.join(sets)})", all(x in caught for x in expect), f"걸린 것 {sorted(caught)}")
    print("결과: " + ("PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description="game-balance: 수치 파일 하나, 시드 고정 시뮬레이터, 목표 지표 검사")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, sim=True):
        p.add_argument("--file", default=DEFAULT_FILE, help=f"수치 파일 (기본 {DEFAULT_FILE})")
        if sim:
            p.add_argument("--runs", type=int, help="프로필마다 플레이 횟수 (기본: 파일의 sim.runs)")
            p.add_argument("--seed", help="시드 (기본: 파일의 sim.seed)")
            p.add_argument("--set", action="append", help="파일을 바꾸지 않고 값만 바꿔 본다: weapons.sword.damage=14, enemies.golem.hp=*1.5")

    p = sub.add_parser("init", help="balance/balance.json 을 만든다")
    common(p, sim=False)
    p.add_argument("--game", default="game")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("check", help="목표 지표를 재고 어긋나면 종료 코드 1")
    common(p)
    p.add_argument("--measured", help="게임이 직접 잰 지표 JSON. 같은 이름의 내장 지표를 대신한다")
    p.add_argument("--bible", default="art/art-bible.json", help="pixel-director 의 아트 바이블(있으면 공격 모션 길이와 쿨다운을 비교)")
    p.add_argument("--out", help="보고서 폴더 (기본: 수치 파일 옆 report/)")
    p.add_argument("--strict", action="store_true", help="WARN 도 실패로 본다")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("table", help="정확 계산 표만 출력한다")
    common(p)
    p.set_defaults(fn=cmd_table)

    p = sub.add_parser("whatif", help="같은 시드에서 값을 바꾸기 전과 후를 비교한다")
    common(p)
    p.add_argument("--measured")
    p.add_argument("--bible", default="art/art-bible.json")
    p.set_defaults(fn=cmd_whatif)

    p = sub.add_parser("solve", help="한 지표가 목표값이 되는 숫자를 찾는다")
    common(p)
    p.add_argument("--param", required=True, help="바꿀 숫자의 경로: weapons.sword.damage")
    p.add_argument("--metric", required=True, help="맞출 지표: ttk.sword.slime, stage.5.death_rate")
    p.add_argument("--target", type=float, required=True)
    p.add_argument("--profile")
    p.add_argument("--lo", type=float)
    p.add_argument("--hi", type=float)
    p.add_argument("--int", action="store_true", help="정수만")
    p.set_defaults(fn=cmd_solve)

    p = sub.add_parser("guard", help="게임 소스에 직접 적힌 수치를 찾는다")
    common(p, sim=False)
    p.add_argument("--src", default="src", help="게임 소스 폴더 (기본 src)")
    p.add_argument("--strict", action="store_true", help="직접 적힌 수치가 있으면 실패")
    p.set_defaults(fn=cmd_guard)

    p = sub.add_parser("selftest", help="시뮬레이터와 검사 자체를 시험한다")
    p.add_argument("--runs", type=int)
    p.set_defaults(fn=cmd_selftest)

    a = ap.parse_args()
    if getattr(a, "seed", None) is not None:
        a.seed = int(a.seed) if str(a.seed).lstrip("-").isdigit() else a.seed
    a.fn(a)


if __name__ == "__main__":
    main()
