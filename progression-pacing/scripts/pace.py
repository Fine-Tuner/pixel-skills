#!/usr/bin/env python3
"""progression-pacing: how a game's progression feels over a whole playthrough.

  pace.py init      write balance/pacing.json (a small idle economy to edit)
  pace.py check     simulate a playthrough per policy, then judge dead zones, gap growth, price jumps and
                    upgrades too small to notice; write balance/pacing/report.md, exit 1 on FAIL
  pace.py whatif    the same playthrough with some numbers changed: before -> after
  pace.py selftest  the simulator against exact answers, planted problems against the checks

The economy is declared, not coded: named stats are safe arithmetic expressions over constants, item
levels and other stats (`income` is money per second), and every purchasable thing is an item with a
cost, prerequisites, an optional research time and queue. A purchase's effect is whatever it changes in
the watched stats. A policy (best payoff, cheapest first, fixed order) plays it deterministically.

Python 3.9+, standard library only.
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

SCHEMA = "progression-pacing.v1"
DEFAULT_FILE = "balance/pacing.json"
EPS = 1e-9


class BadFile(Exception):
    pass


def die(msg: str, code: int = 2):
    print(f"오류: {msg}", file=sys.stderr)
    sys.exit(code)


# ------------------------------------------------------------------ safe expressions
_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.Name, ast.Load,
          ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Not,
          ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
FUNCS = {"min", "max", "clamp", "floor", "ceil", "round", "log", "log2", "log10", "sqrt", "exp", "abs", "pow",
         "lv", "has", "count", "levels", "total", "avg", "wavg", "top"}
ITEM_REF_FUNCS = {"lv", "has"}
TAG_FUNCS = {"count", "levels", "total", "avg", "wavg", "top"}
_compiled: dict = {}


class Expr:
    """A number or a compiled expression. Strings inside tag functions are item-level expressions."""
    __slots__ = ("src", "code", "const", "refs", "tags", "inner")

    def __init__(self, src, where: str):
        self.src = src
        self.code = None
        self.const = None
        self.refs, self.tags, self.inner = set(), set(), []
        if isinstance(src, bool):
            self.const = 1.0 if src else 0.0
            return
        if isinstance(src, (int, float)):
            self.const = float(src)
            return
        if not isinstance(src, str):
            raise BadFile(f"{where}: 숫자나 식(문자열)이어야 한다: {src!r}")
        try:
            tree = ast.parse(src.strip(), mode="eval")
        except SyntaxError as e:
            raise BadFile(f"{where}: 식을 읽을 수 없다: {src!r} ({e.msg})")
        for n in ast.walk(tree):
            if not isinstance(n, _NODES):
                raise BadFile(f"{where}: 식에 쓸 수 없는 문법 {type(n).__name__}: {src!r}")
            if isinstance(n, ast.Name) and n.id.startswith("_"):
                raise BadFile(f"{where}: 밑줄로 시작하는 이름은 못 쓴다: {n.id}")
            if isinstance(n, ast.Constant) and not isinstance(n.value, (int, float, str, bool)):
                raise BadFile(f"{where}: 쓸 수 없는 상수 {n.value!r}")
            if isinstance(n, ast.Call):
                if not (isinstance(n.func, ast.Name) and n.func.id in FUNCS) or n.keywords:
                    raise BadFile(f"{where}: 쓸 수 있는 함수는 {sorted(FUNCS)} 뿐이다: {src!r}")
                f = n.func.id
                if f in ITEM_REF_FUNCS and n.args and isinstance(n.args[0], ast.Constant):
                    self.refs.add(n.args[0].value)
                if f in TAG_FUNCS and n.args:
                    if isinstance(n.args[0], ast.Constant):
                        self.tags.add(n.args[0].value)
                    for a in n.args[1:]:
                        if isinstance(a, ast.Constant) and isinstance(a.value, str):
                            self.inner.append(Expr(a.value, f"{where} 안의 {a.value!r}"))
        if src not in _compiled:
            _compiled[src] = compile(tree, "<expr>", "eval")
        self.code = _compiled[src]

    def __call__(self, g: dict, loc=None) -> float:
        if self.const is not None:
            return self.const
        try:
            v = eval(self.code, g, loc if loc is not None else {})
        except NameError as e:
            raise BadFile(f"식 {self.src!r}: 모르는 이름 ({e})")
        except ZeroDivisionError:
            raise BadFile(f"식 {self.src!r}: 0으로 나눴다")
        return float(v)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


MATH = {"min": min, "max": max, "clamp": _clamp, "floor": math.floor, "ceil": math.ceil, "round": round,
        "log": math.log, "log2": math.log2, "log10": math.log10, "sqrt": math.sqrt, "exp": math.exp, "abs": abs,
        "pow": pow}


# ------------------------------------------------------------------ model
class Item:
    def __init__(self, d: dict, where: str):
        self.id = d["id"]
        self.name = d.get("name", self.id)
        self.tags = list(d.get("tags", []))
        self.fields = dict(d.get("fields", {}))
        self.max = Expr(d.get("max", 1), f"{where}.max")
        cost = d.get("cost", 0)
        self.cost_list = [float(c) for c in cost] if isinstance(cost, list) else None
        self.cost = None if self.cost_list is not None else Expr(cost, f"{where}.cost")
        self.time = Expr(d.get("time", 0), f"{where}.time")
        self.queue = d.get("queue", "default")
        req = d.get("req", {})
        self.req = {r: 1 for r in req} if isinstance(req, list) else dict(req)
        ex = d.get("excl", [])
        self.excl = [ex] if isinstance(ex, str) else list(ex)
        self.visible = Expr(d.get("visible", False), f"{where}.visible")
        self.buy = d.get("buy", True)  # false: listed and analysed, never bought by a policy
        self.note = d.get("note", "")


class Model:
    def __init__(self, P: dict):
        self.P = P
        self.game = P.get("game", "game")
        self.currency = P.get("currency", "")
        self.vars = {k: float(v) for k, v in P.get("vars", {}).items()}
        if "stats" not in P or "income" not in P["stats"]:
            raise BadFile("stats 에 income(초당 수입)이 있어야 한다")
        self.stats = [(k, Expr(v, f"stats.{k}")) for k, v in P["stats"].items()]
        self.item_stats = [(k, Expr(v, f"item_stats.{k}")) for k, v in P.get("item_stats", {}).items()]
        templates = P.get("templates", {})
        self.items: dict[str, Item] = {}
        for i, raw in enumerate(P.get("items", [])):
            if "id" not in raw:
                raise BadFile(f"items[{i}] 에 id 가 없다")
            d = {}
            for t in ([raw["use"]] if isinstance(raw.get("use"), str) else raw.get("use", [])):
                if t not in templates:
                    raise BadFile(f"items.{raw['id']}: 없는 템플릿 {t!r}")
                d.update(copy.deepcopy(templates[t]))
            for k, v in raw.items():
                if k == "fields":
                    d.setdefault("fields", {}).update(v)
                elif k == "tags":
                    d["tags"] = list(dict.fromkeys(d.get("tags", []) + v))
                else:
                    d[k] = v
            if d["id"] in self.items:
                raise BadFile(f"items: id {d['id']!r} 가 두 번 나온다")
            self.items[d["id"]] = Item(d, f"items.{d['id']}")
        self.by_tag: dict[str, list[str]] = {}
        for it in self.items.values():
            for t in it.tags:
                self.by_tag.setdefault(t, []).append(it.id)
        self.queues = {k: Expr(v, f"queues.{k}") for k, v in P.get("queues", {}).items()}
        st = P.get("start", {})
        self.start_money = float(st.get("money", 0))
        self.start_levels = {k: int(v) for k, v in st.get("levels", {}).items()}
        self.watch = P.get("watch", ["income"])
        self.accum = [(k, Expr(v, f"accumulate.{k}")) for k, v in P.get("accumulate", {}).items()]
        self.horizon = float(P.get("horizon_min", 240)) * 60
        self._validate()
        self._ix = {}

    def _validate(self):
        exprs = [(f"stats.{k}", e) for k, e in self.stats] + [(f"item_stats.{k}", e) for k, e in self.item_stats] + \
            [(f"accumulate.{k}", e) for k, e in self.accum]
        for it in self.items.values():
            exprs += [(f"items.{it.id}.max", it.max), (f"items.{it.id}.time", it.time), (f"items.{it.id}.visible", it.visible)]
            if it.cost:
                exprs.append((f"items.{it.id}.cost", it.cost))
            for r in list(it.req) + it.excl:
                if r not in self.items:
                    raise BadFile(f"items.{it.id}: req/excl 의 {r!r} 가 items 에 없다")
            if it.queue != "default" and it.queue not in self.queues:
                raise BadFile(f"items.{it.id}.queue {it.queue!r} 가 queues 에 없다")
        for where, e in exprs:
            stack = [e]
            while stack:
                x = stack.pop()
                for r in x.refs:
                    if r not in self.items:
                        raise BadFile(f"{where}: lv/has 의 {r!r} 가 items 에 없다")
                for t in x.tags:
                    if t not in self.by_tag:
                        raise BadFile(f"{where}: 태그 {t!r} 를 가진 item 이 없다")
                stack.extend(x.inner)
        for k in self.start_levels:
            if k not in self.items:
                raise BadFile(f"start.levels 의 {k!r} 가 items 에 없다")
        for w in self.watch:
            if w not in {k for k, _ in self.stats}:
                raise BadFile(f"watch 의 {w!r} 가 stats 에 없다")

    # -- evaluation ---------------------------------------------------
    def evaluate(self, levels: dict, t: float, acc: dict | None = None) -> dict:
        g = {"__builtins__": {}}
        g.update(MATH)
        g.update(self.vars)
        g["t"] = t
        for k, _ in self.accum:
            g[k] = (acc or {}).get(k, 0.0)
        envs: dict = {}
        items = self.items

        def lv(i):
            return levels.get(i, 0)

        item_stats = dict(self.item_stats)

        class Env(dict):
            """An item's fields and level; item_stats are computed the first time they are named."""
            def __missing__(self, k):
                ex = item_stats.get(k)
                if ex is None:
                    raise KeyError(k)
                v = self[k] = ex(g, self)
                return v

            def copy_at(self, level):
                e = Env({k: v for k, v in self.items() if k not in item_stats})
                e["level"] = level
                return e

        def env(iid):
            e = envs.get(iid)
            if e is None:
                e = Env(items[iid].fields)
                e["level"] = levels.get(iid, 0)
                envs[iid] = e
            return e

        def owned(tag):
            return [i for i in self.by_tag.get(tag, ()) if levels.get(i, 0) > 0]

        def val(src, iid):
            ex = self._ix.get(src)
            if ex is None:
                ex = self._ix[src] = Expr(src, f"식 안의 {src!r}")
            return ex(g, env(iid))

        def count(tag):
            return float(len(owned(tag)))

        def levels_(tag):
            return float(sum(levels.get(i, 0) for i in self.by_tag.get(tag, ())))

        def total(tag, v):
            return sum(val(v, i) * levels[i] for i in owned(tag))

        def avg(tag, v):
            o = owned(tag)
            return sum(val(v, i) for i in o) / len(o) if o else 0.0

        def wavg(tag, v, w):
            s = ws = 0.0
            for i in owned(tag):
                wi = val(w, i)
                s += wi * val(v, i)
                ws += wi
            return s / ws if ws > 0 else 0.0

        def top(tag, key, v):
            o = owned(tag)
            if not o:
                return 0.0
            return val(v, max(o, key=lambda i: val(key, i)))

        g.update({"lv": lv, "has": lambda i: 1.0 if lv(i) > 0 else 0.0, "count": count, "levels": levels_,
                  "total": total, "avg": avg, "wavg": wavg, "top": top})
        out = {}
        for k, ex in self.stats:
            v = ex(g)
            g[k] = v
            out[k] = v
        out["_g"] = g
        out["_env"] = env
        out["_rates"] = {k: ex(g) for k, ex in self.accum}
        return out

    def max_level(self, it: Item, S: dict) -> int:
        return int(it.max(S["_g"]))

    def cost_at(self, it: Item, level: int, S: dict) -> float | None:
        if it.cost_list is not None:
            return it.cost_list[level] if level < len(it.cost_list) else None
        return max(0.0, it.cost(S["_g"], S["_env"](it.id).copy_at(level)))

    def time_at(self, it: Item, level: int, cost: float, S: dict) -> float:
        e = S["_env"](it.id).copy_at(level)
        e["cost"] = cost
        return max(0.0, it.time(S["_g"], e))

    def visible_at(self, it: Item, level: int, S: dict) -> bool:
        return it.visible(S["_g"], S["_env"](it.id).copy_at(level)) > 0


# ------------------------------------------------------------------ simulation
def available(M: Model, it: Item, levels: dict, active: list, S: dict) -> tuple | None:
    lvl = levels.get(it.id, 0)
    if lvl >= M.max_level(it, S):
        return None
    if any(a["id"] == it.id for a in active):
        return None
    for r, n in it.req.items():
        if levels.get(r, 0) < n:
            return None
    if any(levels.get(x, 0) > 0 or any(a["id"] == x for a in active) for x in it.excl):
        return None
    cost = M.cost_at(it, lvl, S)
    if cost is None:
        return None
    dur = M.time_at(it, lvl, cost, S)
    if dur > 0:
        cap = int(M.queues[it.queue](S["_g"])) if it.queue in M.queues else 1
        if sum(1 for a in active if a["queue"] == it.queue) >= cap:
            return None
    return cost, dur


def effect(M: Model, before: dict, after: dict) -> dict:
    out = {}
    for w in M.watch:
        b, a = before[w], after[w]
        if abs(b) > EPS:
            out[w] = (a - b) / abs(b) * 100.0
        else:
            out[w] = math.inf if abs(a) > EPS else 0.0
    return out


def simulate(M: Model, pol: dict, tg: dict) -> dict:
    kind = pol.get("type", "best_payoff")
    every = float(pol.get("check_every", 30))
    horizon = float(pol.get("horizon_min", M.horizon / 60)) * 60
    cos_share = float(pol.get("cosmetic_share", 0.0))
    always = pol.get("always", [])
    order = list(pol.get("order", []))
    min_eff = float(tg.get("min_effect_pct", 5.0))
    levels = dict(M.start_levels)
    money = M.start_money
    t = 0.0
    acc = {k: 0.0 for k, _ in M.accum}
    active: list = []
    events: list = []
    S = M.evaluate(levels, t, acc)
    gain_cache: dict = {}
    version = 0
    stuck = None
    saves: list = []  # (t, item, level, cost): what the player was saving for at each look
    marks, m = [], float(tg.get("first_window_min", 15)) * 60
    while m < horizon:
        marks.append(m)
        m *= 2
    marks.append(horizon)
    snaps = [(0.0, {k: v for k, v in S0.items() if not k.startswith("_")})] if (S0 := M.evaluate(dict(M.start_levels), 0.0, {k: 0.0 for k, _ in M.accum})) else []
    earned = 0.0

    def buyable(it):
        return it.buy and (it.id not in pol.get("never", []))

    def gain_of(iid):
        key = (iid, version)
        if key not in gain_cache:
            lv2 = dict(levels)
            lv2[iid] = lv2.get(iid, 0) + 1
            gain_cache[key] = M.evaluate(lv2, t, acc)["income"] - S["income"]
        return gain_cache[key]

    def record(kind_, iid, lvl_from, cost, before_levels, visible):
        nonlocal S, version
        b = M.evaluate(before_levels, t, acc)
        S = M.evaluate(levels, t, acc)
        version += 1
        eff = effect(M, b, S)
        big = max((abs(v) for v in eff.values()), default=0.0)
        events.append({"t": t, "kind": kind_, "id": iid, "level": lvl_from + 1, "cost": cost,
                       "income_before": b["income"], "income_after": S["income"], "effect": eff,
                       "visible": visible, "felt": visible or big >= min_eff, "money_after": money})

    def buy(iid, cost, dur):
        nonlocal money, S, version
        it = M.items[iid]
        lvl = levels.get(iid, 0)
        vis = M.visible_at(it, lvl, S)
        money -= cost
        if dur <= 0:
            before = dict(levels)
            levels[iid] = lvl + 1
            record("buy", iid, lvl, cost, before, vis)
        else:
            active.append({"id": iid, "end": t + dur, "queue": it.queue, "cost": cost, "visible": vis, "from": lvl})
            events.append({"t": t, "kind": "start", "id": iid, "level": lvl + 1, "cost": cost, "dur": dur,
                           "income_before": S["income"], "income_after": S["income"], "effect": {}, "visible": False,
                           "felt": False, "money_after": money})
            S = M.evaluate(levels, t, acc)
            version += 1

    acc_step = float(M.P.get("accumulate_step", 10))

    def advance(dt):
        """Money and accumulated totals over dt. With accumulators the stats are refreshed every acc_step seconds."""
        nonlocal money, earned, S
        tt = t
        while dt > EPS:
            h = min(dt, acc_step) if M.accum else dt
            money += S["income"] * h
            earned += S["income"] * h
            for k, r in S["_rates"].items():
                acc[k] += r * h
            dt -= h
            tt += h
            if M.accum:
                S = M.evaluate(levels, tt, acc)

    last_refresh = 0.0
    while True:
        if t - last_refresh > 600:
            version += 1  # stats may depend on t: refresh the payoff estimates every 10 minutes
            last_refresh = t
            S = M.evaluate(levels, t, acc)
        # ---- the player looks at the game
        for _ in range(400):
            cands = []
            for it in M.items.values():
                if not buyable(it):
                    continue
                a = available(M, it, levels, active, S)
                if a:
                    cands.append((it.id, a[0], a[1]))
            if not cands:
                break
            pick = None
            for iid in always:
                c = next((c for c in cands if c[0] == iid), None)
                if c and c[1] <= money + EPS:
                    pick = c
                    break
            if pick is None and kind == "order":
                while order and not any(c[0] == order[0] for c in cands) and (
                        levels.get(order[0], 0) >= M.max_level(M.items[order[0]], S)):
                    order.pop(0)
                if order:
                    pick = next((c for c in cands if c[0] == order[0]), None)
                    if pick is None:
                        break  # waiting for a prerequisite or a free queue
            if pick is None and kind == "cheapest":
                pick = min(cands, key=lambda c: (c[1], c[0]))
            if pick is None:  # best payoff (also the fallback after an order list runs out)
                inc = S["income"]
                scored = []
                for iid, cost, dur in cands:
                    wait = max(0.0, cost - money) / inc if inc > EPS else (0.0 if cost <= money + EPS else math.inf)
                    scored.append((wait + dur, iid, cost, dur))
                scored.sort()
                best, best_s = None, math.inf
                for lb, iid, cost, dur in scored:
                    if lb >= best_s:
                        break
                    gn = gain_of(iid)
                    if gn <= EPS * max(1.0, abs(inc)):
                        continue
                    s = lb + cost / gn
                    if s < best_s:
                        best, best_s = (iid, cost, dur), s
                pick = best
                if pick is None or pick[1] > money + EPS:
                    # saving up: a visible zero-gain item is bought only when it is cheap next to the wallet
                    cos = [c for c in cands if c[1] <= cos_share * money + EPS and M.visible_at(M.items[c[0]], levels.get(c[0], 0), S)
                           and gain_of(c[0]) <= EPS * max(1.0, abs(inc))]
                    if cos:
                        pick = min(cos, key=lambda c: (c[1], c[0]))
                if pick is None:
                    break
            if pick[1] > money + EPS:
                saves.append((t, pick[0], levels.get(pick[0], 0) + 1, pick[1]))
                break
            buy(*pick)
        # ---- time passes until the next look; research finishes on its own
        nxt = t + every
        while active:
            a = min(active, key=lambda x: x["end"])
            if a["end"] > nxt:
                break
            advance(a["end"] - t)
            t = a["end"]
            active.remove(a)
            before = dict(levels)
            levels[a["id"]] = a["from"] + 1
            record("done", a["id"], a["from"], a["cost"], before, a["visible"])
        advance(nxt - t)
        t = nxt
        while marks and t >= marks[0] - EPS:
            snaps.append((marks.pop(0), {k: v for k, v in S.items() if not k.startswith("_")}))
        if t >= horizon:
            break
        if S["income"] <= EPS and not active:
            if not any(available(M, it, levels, active, S) and (M.cost_at(it, levels.get(it.id, 0), S) or 0) <= money + EPS
                       for it in M.items.values() if buyable(it)):
                stuck = t
                break
    return {"events": events, "levels": levels, "money": money, "t_end": t, "stuck": stuck, "earned": earned,
            "final_income": S["income"], "acc": acc, "final_stats": {k: v for k, v in S.items() if not k.startswith("_")},
            "horizon": horizon, "policy": pol, "S": S, "saves": saves, "snaps": snaps}


# ------------------------------------------------------------------ analysis
def ft(s: float) -> str:
    if s is None or (isinstance(s, float) and math.isinf(s)):
        return "∞"
    if s < 90:
        return f"{s:.0f}초"
    if s < 5400:
        return f"{s / 60:.1f}분"
    return f"{s / 3600:.1f}시간"


def fm(v: float) -> str:
    if v is None:
        return "-"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    if abs(v) >= 1:
        return f"{v:.1f}"
    return f"{v:.3f}"


def fp(v: float) -> str:
    if math.isinf(v):
        return "새로 생김"
    return f"{v:+.1f}%"


def nice(x: float) -> float:
    if x <= 0:
        return 0.0
    m = 10 ** math.floor(math.log10(x))
    for step in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if x <= step * m * 1.0001:
            return round(step * m, 6)
    return x


def phase_limit(tg: dict, t: float) -> float | None:
    for ph in tg.get("gap_phases", []):
        if ph.get("until_min") is None or t < ph["until_min"] * 60:
            return ph["max_gap_min"] * 60
    return None


def item_label(M: Model, iid: str, level: int) -> str:
    it = M.items[iid]
    mx = it.max.const
    return it.name if mx == 1 else f"{it.name} {level}"


def analyse(M: Model, R: dict, tg: dict) -> dict:
    ev = R["events"]
    horizon = R["horizon"]
    land = [e for e in ev if e["kind"] in ("buy", "done")]
    felt = [e for e in land if e["felt"]]
    # gaps between felt moments, from the start of play to the end of the horizon
    gaps = []
    prev_t, prev_e = 0.0, None
    moments = []
    for e in felt:
        if moments and e["t"] - moments[-1]["t"] < 1.0:
            continue  # several things landing in the same look are one moment
        moments.append(e)
    for e in moments + [None]:
        end = e["t"] if e else horizon
        inside = [x for x in R["saves"] if prev_t <= x[0] < end]
        target = None
        if inside:
            cnt = {}
            for x in inside:
                cnt[(x[1], x[2])] = cnt.get((x[1], x[2]), 0) + 1
            key = max(cnt, key=cnt.get)
            target = {"id": key[0], "level": key[1], "cost": next(x[3] for x in reversed(inside) if (x[1], x[2]) == key)}
        gaps.append({"start": prev_t, "end": end, "len": end - prev_t, "after": prev_e, "until": e, "open": e is None, "saving": target})
        if e:
            prev_t, prev_e = e["t"], e
    # windows doubling in length: median felt gap per window
    windows = []
    a, b = 0.0, float(tg.get("first_window_min", 15)) * 60
    while a < horizon:
        inside = [g["len"] for g in gaps if a <= g["start"] < b and not g["open"]]
        n_felt = sum(1 for e in felt if a <= e["t"] < b)
        windows.append({"from": a, "to": min(b, horizon), "median": statistics.median(inside) if inside else None,
                        "n": n_felt})
        a, b = b, b * 2
    # ladders
    lad_def = M.P.get("ladders") or {}
    ladders = {}
    first_buy = {}
    for e in land:
        first_buy.setdefault((e["id"], e["level"]), e)
    S = R["S"]
    for name, spec in lad_def.items():
        steps = []
        if isinstance(spec, str):
            it = M.items[spec]
            for lvl in range(M.max_level(it, S)):
                c = M.cost_at(it, lvl, S)
                if c is None:
                    break
                steps.append((spec, lvl + 1, c))
        else:
            for iid in spec:
                c = M.cost_at(M.items[iid], 0, S)
                steps.append((iid, 1, c if c is not None else 0.0))
        rows = []
        for i, (iid, lvl, c) in enumerate(steps):
            e = first_buy.get((iid, lvl))
            if e:
                c = e["cost"]
            r = {"id": iid, "level": lvl, "label": item_label(M, iid, lvl), "cost": c,
                 "ratio": (c / rows[-1]["cost"]) if rows and rows[-1]["cost"] > 0 else None,
                 "t": e["t"] if e else None, "effect": e["effect"].get("income") if e else None,
                 "visible": e["visible"] if e else None,
                 "payback": (c / (e["income_after"] - e["income_before"])) if e and e["income_after"] - e["income_before"] > EPS else None}
            # how long the next step takes at the income the player had when the previous one landed
            if rows and rows[-1]["t"] is not None:
                inc = next((x["income_after"] for x in reversed(land) if x["t"] <= rows[-1]["t"] + EPS), None)
                r["afford_from_prev"] = c / inc if inc and inc > EPS else None
            else:
                r["afford_from_prev"] = None
            rows.append(r)
        ladders[name] = rows
    never = [it.id for it in M.items.values() if it.buy and R["levels"].get(it.id, 0) == M.start_levels.get(it.id, 0)]
    return {"land": land, "felt": felt, "gaps": gaps, "windows": windows, "ladders": ladders, "never": never}


def judge(M: Model, R: dict, A: dict, tg: dict, pname: str) -> list:
    rows = []

    def add(status, check, detail, why=""):
        rows.append({"policy": pname, "status": status, "check": check, "detail": detail, "why": why})

    if R["stuck"] is not None:
        add("FAIL", "stuck", f"{ft(R['stuck'])}에 수입이 0이고 살 수 있는 것이 없다", "진행이 멈춘다")
    # dead zones per phase
    for g in A["gaps"]:
        lim = phase_limit(tg, g["start"])
        if lim is None or g["len"] <= lim:
            continue
        if g["open"] and g["len"] < lim * 1.0:
            continue
        st = "FAIL" if g["len"] > lim * float(tg.get("fail_factor", 2.0)) else "WARN"
        left = [it for it in M.items.values() if it.buy and R["levels"].get(it.id, 0) < M.max_level(it, R["S"])
                and not any(R["levels"].get(x, 0) > 0 for x in it.excl)]
        cheapest = min((M.cost_at(it, R["levels"].get(it.id, 0), R["S"]) or 0 for it in left), default=None)
        rest = (f"끝날 때까지 체감 변화 없음. 남은 상품 {len(left)}개, 가장 싼 것 {fm(cheapest)}, 끝 지갑 {fm(R['money'])}, 수입 {fm(R['final_income'])}/초"
                if left else "끝날 때까지 체감 변화 없음. 살 것이 다 떨어졌다(콘텐츠 소진)")
        what = rest if g["open"] else f"다음 체감: {item_label(M, g['until']['id'], g['until']['level'])}"
        sv = g.get("saving")
        if sv:
            what += f". 그동안 모은 것: {item_label(M, sv['id'], sv['level'])}({fm(sv['cost'])})"
        add(st, "dead_zone", f"{ft(g['start'])}~{ft(g['end'])}: {ft(g['len'])} 동안 체감되는 변화 없음 (한도 {ft(lim)}). {what}",
            "구간마다 정한 최대 공백")
    # first felt moment
    ff = A["felt"][0]["t"] if A["felt"] else None
    lim0 = float(tg.get("first_felt_max_min", 1.0)) * 60
    if ff is None or ff > lim0:
        add("FAIL" if ff is None or ff > lim0 * 3 else "WARN", "first_felt",
            f"첫 체감 변화까지 {ft(ff) if ff is not None else '없음'} (한도 {ft(lim0)})", "처음 몇 분이 가장 중요하다")
    # gap growth between doubling windows
    mg = float(tg.get("max_gap_growth", 2.5))
    meds = [(w, w["median"]) for w in A["windows"] if w["median"]]
    for (w0, m0), (w1, m1) in zip(meds, meds[1:]):
        if m0 > 0 and m1 / m0 > mg:
            add("WARN", "gap_growth", f"공백 중앙값 {ft(m0)}({ft(w0['from'])}~) → {ft(m1)}({ft(w1['from'])}~), {m1 / m0:.1f}배",
                f"구간이 두 배로 길어질 때 공백은 {mg}배 이하로")
    # income that multiplies too fast outruns every fixed price ladder
    mi = float(tg.get("max_income_growth", 10))
    sn = R["snaps"]
    for (t0, a), (t1, b) in zip(sn, sn[1:]):
        if a["income"] > EPS and b["income"] / a["income"] > mi:
            drv = []
            for k in a:
                if k == "income" or abs(a[k]) < EPS or a[k] == b[k]:
                    continue
                r = b[k] / a[k]
                if r > 0:
                    drv.append((abs(math.log(r)), k, a[k], b[k]))
            drv.sort(reverse=True)
            names = ", ".join(f"{k} {fm(x)}→{fm(y)}" for _, k, x, y in drv[:4])
            add("WARN", "income_spike", f"{ft(t0)}~{ft(t1)}: 수입 {fm(a['income'])} → {fm(b['income'])}/초 ({b['income'] / a['income']:.0f}배). 크게 변한 값: {names}",
                f"구간이 두 배로 길어질 때 수입은 {mi:g}배 이하로. 넘으면 고정된 가격 사다리가 한꺼번에 싸진다")
    # steep price jumps inside ladders
    mr = float(tg.get("max_cost_ratio", 4.0))
    for name, steps in A["ladders"].items():
        for s in steps:
            if s["ratio"] and s["ratio"] > mr:
                eff = f", 효과 {fp(s['effect'])}" if s["effect"] is not None else ", 시간 안에 못 삼"
                aff = f", 직전 단계 때 수입으로 {ft(s['afford_from_prev'])}" if s.get("afford_from_prev") else ""
                add("FAIL" if s["ratio"] > mr * 2 else "WARN", "price_jump",
                    f"[{name}] {s['label']}: 가격 {fm(s['cost'])} = 앞 단계의 {s['ratio']:.1f}배{eff}{aff}", f"이웃 단계 가격비 {mr}배 이하")
    # upgrades nobody would notice
    me = float(tg.get("min_effect_pct", 5.0))
    unfelt = [e for e in A["land"] if not e["felt"]]
    for e in unfelt:
        big = max(e["effect"].items(), key=lambda kv: abs(kv[1]), default=("income", 0.0))
        add("WARN", "unfelt", f"{ft(e['t'])} {item_label(M, e['id'], e['level'])} (가격 {fm(e['cost'])}): 가장 큰 변화 {big[0]} {fp(big[1])}, 보이는 변화 없음",
            f"한 번의 구매는 {me}% 이상 바꾸거나 화면에 보여야 한다")
    # visible but numerically small: counted as felt, reported so nobody mistakes "it shows up" for "it matters"
    weak = {}
    for e in A["land"]:
        if e["visible"] and max((abs(v) for v in e["effect"].values()), default=0.0) < me:
            weak.setdefault((M.items[e["id"]].tags or ["-"])[0], []).append(e)
    for tag, es in weak.items():
        effs = sorted(max((abs(v) for v in e["effect"].values()), default=0.0) for e in es)
        names = ", ".join(dict.fromkeys(item_label(M, e["id"], e["level"]) for e in es[:5]))
        add("INFO", "visible_only", f"[{tag}] {len(es)}번: 화면에는 보이지만 수치 변화가 {me}% 미만(중앙값 {statistics.median(effs):.1f}%). 예: {names}",
            "보이는 것으로 체감 처리했다. 수치로도 느껴져야 하는지 정할 것")
    share = len(unfelt) / len(A["land"]) if A["land"] else 0.0
    ms = float(tg.get("max_unfelt_share", 0.25))
    if share > ms:
        add("FAIL", "unfelt_share", f"체감 안 되는 구매가 {len(unfelt)}/{len(A['land'])} ({share:.0%})", f"{ms:.0%} 이하")
    # first-hour rhythm
    if "min_felt_first_hour" in tg:
        n = sum(1 for e in A["felt"] if e["t"] < 3600)
        if n < tg["min_felt_first_hour"]:
            add("WARN", "first_hour", f"첫 1시간의 체감 변화 {n}번 (목표 {tg['min_felt_first_hour']}번 이상)", "첫 시간의 리듬")
    return rows


def suggest(M: Model, R: dict, A: dict, tg: dict) -> tuple[list, list]:
    """Text suggestions, and the price changes among them that can be verified by re-running."""
    out, sets = [], {}
    land = A["land"]

    def income_at(tt):
        return next((e["income_after"] for e in reversed(land) if e["t"] <= tt + EPS), R["events"][0]["income_before"] if R["events"] else 0.0)

    def price_path(it: Item, level: int, factor: float):
        if it.cost_list is not None:
            new = list(it.cost_list)
            new[level - 1] = nice(new[level - 1] * factor)
            return f"items.{it.id}.cost", new
        if "base" in it.fields:
            return f"items.{it.id}.fields.base", nice(float(it.fields["base"]) * factor)
        if it.cost.const is not None:
            return f"items.{it.id}.cost", nice(it.cost.const * factor)
        return None, None

    for g in A["gaps"]:
        lim = phase_limit(tg, g["start"])
        if lim is None or g["len"] <= lim:
            continue
        inc = income_at(g["start"])
        goal = nice(inc * lim * 0.5)
        lines = [f"**{ft(g['start'])}~{ft(g['end'])} 공백 {ft(g['len'])}** (한도 {ft(lim)}). 이때 수입 {fm(inc)}/초."]
        if g["open"]:
            lines.append(f"- 시간 끝까지 체감되는 것이 없다. 남은 상품이 다 체감 안 되거나 떨어졌다(끝 지갑 {fm(R['money'])}). 값을 깎을 문제가 아니라 "
                         f"목표가 모자란 것이다: 수입 {ft(lim * 0.5)}~{ft(lim * 2)}치(약 {fm(nice(inc * lim * 0.5))}~{fm(nice(inc * lim * 2))})인 새 목표(다음 단계, 큰 확장, 리셋 보상)를 둔다.")
            out.append("\n".join(lines))
            continue
        lines.append(f"- 중간 목표 넣기: 값 약 **{fm(goal)}** (수입 {ft(lim * 0.5)}치)인 보이는 것(가구, 손님, 메뉴)을 이 구간에 둔다.")
        u = g.get("saving") or g["until"]
        if u is not None:
            it = M.items[u["id"]]
            factor = max(0.15, min(1.0, lim * 0.8 / g["len"]))
            path, new = price_path(it, u["level"], factor)
            role = "그동안 모은" if g.get("saving") else "공백을 끝낸"
            if path and factor < 0.98:
                sets[path] = new
                lines.append(f"- {role} {item_label(M, u['id'], u['level'])}(가격 {fm(u['cost'])})을 약 {factor:.2f}배로: `--set {path}={json.dumps(new) if isinstance(new, list) else new}`")
        prev = [e for e in land if e["t"] <= g["start"] + EPS and not e["felt"]]
        if prev:
            lines.append(f"- 직전의 체감 안 되는 구매 {len(prev)}개를 합치거나 효과를 키우면 이 구간 앞쪽이 덜 비어 보인다.")
        out.append("\n".join(lines))
    mr = float(tg.get("max_cost_ratio", 4.0))
    for name, steps in A["ladders"].items():
        bad = [s for s in steps if s["ratio"] and s["ratio"] > mr]
        if not bad or len(steps) < 2:
            continue
        first, last = steps[0]["cost"], steps[-1]["cost"]
        n = len(steps) - 1
        if first > 0:
            r = (last / first) ** (1 / n)
            smooth = [nice(first * r ** i) for i in range(n + 1)]
            capped = [nice(first * min(mr, r) ** i) for i in range(n + 1)]
            cur = " → ".join(fm(s["cost"]) for s in steps)
            txt = [f"**[{name}] 가격 사다리** 지금: {cur}"]
            uneven = max(s_["ratio"] for s_ in steps[1:]) / max(min(s_["ratio"] for s_ in steps[1:]), EPS) > 1.3
            if uneven:
                txt.append(f"- 양 끝을 두고 고르게(단계마다 {r:.1f}배): {' → '.join(fm(x) for x in smooth)}")
            if r > mr:
                txt.append(f"- 단계 비율을 {mr}배로 묶으면: {' → '.join(fm(x) for x in capped)}. 끝 가격이 내려가는 만큼 뒤에 목표(다음 단계, 확장)를 더 둔다.")
            effs = [s for s in steps if s["effect"] is not None]
            if effs:
                txt.append("- 값을 그대로 두려면 효과를 가격비만큼 키운다: 가격이 k배 뛰면 수입 효과도 k배 가까이 커야 회수 시간이 유지된다. "
                           + ", ".join(f"{s['label']} {fp(s['effect'])} / 회수 {ft(s['payback']) if s['payback'] else '-'}" for s in effs))
            out.append("\n".join(txt))
            for s, new in zip(steps, capped if r > mr else smooth):
                it = M.items[s["id"]]
                if s["cost"] > 0 and abs(new / s["cost"] - 1) > 0.05:
                    path, val = price_path(it, s["level"], new / s["cost"])
                    if path and path not in sets:
                        sets[path] = val
    me = float(tg.get("min_effect_pct", 5.0))
    seen = {}
    for e in land:
        if e["felt"]:
            continue
        seen.setdefault(e["id"], []).append(e)
    for iid, es in seen.items():
        med = statistics.median(max((abs(v) for v in e["effect"].values()), default=0.0) for e in es)
        it = M.items[iid]
        k = math.ceil(me / med) if med > EPS else None
        tip = (f"효과를 약 {me / med:.1f}배로 키우거나, 단계 {k}개를 하나로 합친다(값은 합)" if k else
               "이 모델의 watch 값은 하나도 바꾸지 않는다: 실제로 주는 효과(연구 시간, 만족도 등)를 stats 로 넣어 재거나, 화면에 보이는 변화를 붙이거나(visible), 효과를 준다")
        out.append(f"**체감 안 됨: {it.name}** ({len(es)}번, 효과 중앙값 {med:.2f}%) → {tip}.")
    return out, [f"{k}={json.dumps(v)}" for k, v in sets.items()]


# ------------------------------------------------------------------ overrides
def apply_set(P: dict, spec: str):
    if "=" not in spec:
        die(f"--set 은 경로=값: {spec}")
    path, raw = spec.split("=", 1)
    keys = path.split(".")
    node = P
    for i, k in enumerate(keys[:-1]):
        if isinstance(node, list):
            node = next((x for x in node if x.get("id") == k), None)
            if node is None:
                die(f"--set {path}: {k!r} 가 없다")
        else:
            if k not in node:
                if keys[0] == "items" and i == 0:
                    die(f"--set {path}: 없음")
                node[k] = {}
            node = node[k]
    last = keys[-1]
    if isinstance(node, list):
        die(f"--set {path}: 목록 안의 항목은 id 로 고른다")
    old = node.get(last)
    if raw.startswith("*") or (raw.startswith("+") and len(raw) > 1):
        f = float(raw[1:])
        op = (lambda x: x * f) if raw[0] == "*" else (lambda x: x + f)
        if isinstance(old, list):
            node[last] = [op(float(x)) for x in old]
        elif isinstance(old, (int, float)):
            node[last] = op(float(old))
        else:
            die(f"--set {path}: 숫자가 아니라 곱할 수 없다 ({old!r})")
        return
    try:
        node[last] = json.loads(raw)
    except json.JSONDecodeError:
        node[last] = raw


def load(path: str, sets=None) -> tuple[dict, str]:
    p = Path(path)
    if not p.exists():
        die(f"{path} 가 없다. 먼저 pace.py init")
    txt = p.read_text()
    try:
        P = json.loads(txt)
    except json.JSONDecodeError as e:
        die(f"{path}: JSON 오류 {e}")
    for s in sets or []:
        apply_set(P, s)
    sha = hashlib.sha256(json.dumps(P, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    return P, sha


def run_all(P: dict, only=None) -> dict:
    try:
        M = Model(P)
    except BadFile as e:
        die(str(e))
    tg = P.get("targets", {})
    pols = P.get("policies") or {"best": {"type": "best_payoff", "check_every": 30}}
    out = {}
    for name, pol in pols.items():
        if only and name != only:
            continue
        ptg = {**tg, **pol.get("targets", {})}
        try:
            R = simulate(M, pol, ptg)
            A = analyse(M, R, ptg)
        except BadFile as e:
            die(str(e))
        rows = judge(M, R, A, ptg, name) if pol.get("judge", True) else []
        out[name] = {"R": R, "A": A, "rows": rows, "tg": ptg}
    return {"M": M, "tg": tg, "runs": out}


def verdict(rows) -> str:
    rows = [r for r in rows if r["status"] != "INFO"]
    if any(r["status"] == "FAIL" for r in rows):
        return "FAIL"
    if any(r["status"] == "WARN" for r in rows):
        return "WARN"
    return "PASS"


# ------------------------------------------------------------------ report
def md_table(head, rows):
    s = "| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n"
    for r in rows:
        s += "| " + " | ".join(str(x).replace("|", "/") for x in r) + " |\n"
    return s


def summary_line(M, name, run):
    R, A = run["R"], run["A"]
    longest = max((g for g in A["gaps"] if not g["open"]), key=lambda g: g["len"], default=None)
    n1 = sum(1 for e in A["felt"] if e["t"] < 3600)
    return {"policy": name, "verdict": verdict(run["rows"]), "purchases": len(A["land"]), "felt": len(A["felt"]),
            "felt_first_hour": n1, "longest_gap": longest["len"] if longest else None,
            "longest_gap_at": longest["start"] if longest else None, "final_income": R["final_income"],
            "never_bought": len(A["never"]), "fail": sum(r["status"] == "FAIL" for r in run["rows"]),
            "warn": sum(r["status"] == "WARN" for r in run["rows"])}


def write_report(res: dict, P: dict, sha: str, file: str, out: Path, sug_by_pol: dict):
    M, tg = res["M"], res["tg"]
    out.mkdir(parents=True, exist_ok=True)
    all_rows = [r for run in res["runs"].values() for r in run["rows"]]
    v = verdict(all_rows)
    L = [f"# 진행 속도 검사: {M.game}\n",
         f"**결과: {v}** (FAIL {sum(r['status'] == 'FAIL' for r in all_rows)}, WARN {sum(r['status'] == 'WARN' for r in all_rows)}). "
         f"파일 `{file}` sha {sha}. 결정적 시뮬레이션(난수 없음).\n",
         f"다시 만들기: `python3 \"$S/scripts/pace.py\" check --file {file}`\n"]
    if P.get("assumptions"):
        L.append("## 모델의 가정\n")
        L += [f"- {a}" for a in P["assumptions"]]
        L.append("")
    L.append("## 정책별 요약\n")
    head = ["정책", "판정", "구매", "체감", "첫 1시간 체감", "가장 긴 공백", "그 시작", "끝 수입/초", "못 산 것"]
    L.append(md_table(head, [[s["policy"], s["verdict"], s["purchases"], s["felt"], s["felt_first_hour"], ft(s["longest_gap"]) if s["longest_gap"] else "-",
                              ft(s["longest_gap_at"]) if s["longest_gap_at"] is not None else "-", fm(s["final_income"]), s["never_bought"]]
                             for s in (summary_line(M, n, r) for n, r in res["runs"].items())]))
    L.append("## 목표\n")
    L.append(md_table(["키", "값"], [[k, json.dumps(v_, ensure_ascii=False)] for k, v_ in tg.items()]))
    for name, run in res["runs"].items():
        R, A, rows = run["R"], run["A"], run["rows"]
        tg = run["tg"]
        pol = R["policy"]
        L.append(f"\n## 정책 `{name}`: {pol.get('type', 'best_payoff')}, {ft(float(pol.get('check_every', 30)))}마다 확인, {ft(R['horizon'])}\n")
        if pol.get("why"):
            L.append(f"{pol['why']}\n")
        if pol.get("targets"):
            L.append("이 정책만의 목표: `" + json.dumps(pol["targets"], ensure_ascii=False) + "`\n")
        L.append("### 판정\n")
        order = {"FAIL": 0, "WARN": 1, "INFO": 2}
        L.append(md_table(["결과", "검사", "내용", "기준"], [[r["status"], r["check"], r["detail"], r["why"]]
                                                       for r in sorted(rows, key=lambda r: order[r["status"]])]) if rows else "걸린 것이 없다.\n")
        L.append("\n### 구간별 리듬 (구간 길이가 두 배씩)\n")
        L.append(md_table(["구간", "체감 변화 수", "공백 중앙값", "공백 한도"],
                          [[f"{ft(w['from'])}~{ft(w['to'])}", w["n"], ft(w["median"]) if w["median"] else "-",
                            ft(phase_limit(tg, w["from"])) if phase_limit(tg, w["from"]) else "-"] for w in A["windows"]]))
        L.append("\n### 수입 곡선\n")
        keys = [w for w in M.watch if w != "income"]
        L.append(md_table(["시각", "수입/초"] + keys, [[ft(tt), fm(st["income"])] + [fm(st[k]) for k in keys] for tt, st in R["snaps"]]))
        L.append("\n### 가장 긴 공백 10개\n")
        top = sorted(A["gaps"], key=lambda g: -g["len"])[:10]
        L.append(md_table(["시작", "길이", "한도", "앞의 체감", "공백을 끝낸 것", "그동안 모은 것"],
                          [[ft(g["start"]), ft(g["len"]), ft(phase_limit(tg, g["start"])) if phase_limit(tg, g["start"]) else "-",
                            item_label(M, g["after"]["id"], g["after"]["level"]) if g["after"] else "(시작)",
                            "(시간 끝)" if g["open"] else item_label(M, g["until"]["id"], g["until"]["level"]),
                            f"{item_label(M, g['saving']['id'], g['saving']['level'])} ({fm(g['saving']['cost'])})" if g.get("saving") else "-"] for g in top]))
        if A["ladders"]:
            L.append("\n### 가격 사다리\n")
            for lname, steps in A["ladders"].items():
                L.append(f"**{lname}**\n")
                L.append(md_table(["단계", "가격", "앞 단계 대비", "산 시각", "수입 효과", "회수 시간", "직전 단계 때 수입으로"],
                                  [[s["label"], fm(s["cost"]), f"{s['ratio']:.1f}배" if s["ratio"] else "-", ft(s["t"]) if s["t"] is not None else "못 삼",
                                    fp(s["effect"]) if s["effect"] is not None else "-", ft(s["payback"]) if s["payback"] else "-",
                                    ft(s["afford_from_prev"]) if s.get("afford_from_prev") else "-"] for s in steps]))
        L.append("\n### 구매 기록\n")
        w = M.watch
        trs = []
        last_felt = 0.0
        for e in R["events"]:
            if e["kind"] == "start":
                trs.append([ft(e["t"]), "연구 시작", item_label(M, e["id"], e["level"]), fm(e["cost"]), f"{ft(e['dur'])} 걸림", "", ""])
                continue
            gap = e["t"] - last_felt if e["felt"] else None
            if e["felt"]:
                last_felt = e["t"]
            effs = ", ".join(f"{k} {fp(e['effect'][k])}" for k in w if abs(e["effect"].get(k, 0)) > 0.05)
            trs.append([ft(e["t"]), "구매" if e["kind"] == "buy" else "연구 완료", item_label(M, e["id"], e["level"]), fm(e["cost"]),
                        effs or "변화 없음", ("보임" if e["visible"] else "") + (" 체감" if e["felt"] else " **체감 안 됨**"), ft(gap) if gap is not None else ""])
        L.append(md_table(["시각", "종류", "항목", "가격", "효과", "체감", "앞 체감 이후"], trs))
        if A["never"]:
            L.append(f"\n**{ft(R['horizon'])} 안에 사지 않은 것 {len(A['never'])}개:** " + ", ".join(M.items[i].name for i in A["never"]) + "\n")
        sug, sets = sug_by_pol.get(name, ([], []))
        if sug:
            L.append("\n### 제안\n")
            L += [s + "\n" for s in sug]
            if sets:
                L.append("확인 명령(파일은 바꾸지 않는다):\n\n```bash\npython3 \"$S/scripts/pace.py\" whatif --file " + file + " " +
                         " ".join(f"--set '{s}'" for s in sets) + "\n```\n")
    (out / "report.md").write_text("\n".join(L))
    js = {"game": M.game, "sha": sha, "verdict": v, "rows": all_rows,
          "summary": [summary_line(M, n, r) for n, r in res["runs"].items()],
          "events": {n: [{k: (None if isinstance(x, float) and math.isinf(x) else x) for k, x in e.items() if k != "effect"} | {"effect": {k: (None if math.isinf(x) else x) for k, x in e["effect"].items()}}
                         for e in r["R"]["events"]] for n, r in res["runs"].items()}}
    (out / "report.json").write_text(json.dumps(js, ensure_ascii=False, indent=1))
    return v


# ------------------------------------------------------------------ commands
def cmd_check(a):
    P, sha = load(a.file, a.set)
    res = run_all(P, a.policy)
    sug = {}
    for name, run in res["runs"].items():
        sug[name] = suggest(res["M"], run["R"], run["A"], run["tg"])
    out = Path(a.out) if a.out else Path(a.file).parent / "pacing"
    v = write_report(res, P, sha, a.file, out, sug)
    print(f"{v}  {res['M'].game}  (sha {sha})")
    for n, run in res["runs"].items():
        s = summary_line(res["M"], n, run)
        print(f"  [{n}] {s['verdict']}  구매 {s['purchases']}, 체감 {s['felt']}, 첫 1시간 체감 {s['felt_first_hour']}, "
              f"가장 긴 공백 {ft(s['longest_gap']) if s['longest_gap'] else '-'}"
              f"{' (' + ft(s['longest_gap_at']) + '부터)' if s['longest_gap_at'] is not None else ''}, FAIL {s['fail']} WARN {s['warn']}")
        for r in [r for r in run["rows"] if r["status"] == "FAIL"][:a.show] + [r for r in run["rows"] if r["status"] == "WARN"][:max(0, a.show - s["fail"])]:
            print(f"    {r['status']} {r['check']}: {r['detail']}")
    print(f"보고서: {out / 'report.md'}")
    if a.verify:
        for n, run in res["runs"].items():
            sets = sug[n][1]
            if not sets:
                continue
            P2, _ = load(a.file, (a.set or []) + sets)
            r2 = run_all(P2, n)["runs"][n]
            b, c = summary_line(res["M"], n, run), summary_line(res["M"], n, r2)
            print(f"\n[{n}] 제안한 가격 {len(sets)}개를 한꺼번에 넣으면: 판정 {b['verdict']} → {c['verdict']}, FAIL {b['fail']} → {c['fail']}, "
                  f"WARN {b['warn']} → {c['warn']}, 가장 긴 공백 {ft(b['longest_gap'])} → {ft(c['longest_gap'])}, 첫 1시간 체감 {b['felt_first_hour']} → {c['felt_first_hour']}")
    sys.exit(1 if v == "FAIL" or (a.strict and v == "WARN") else 0)


def cmd_whatif(a):
    if not a.set:
        die("--set 이 하나 이상 있어야 한다")
    P0, _ = load(a.file)
    P1, _ = load(a.file, a.set)
    r0, r1 = run_all(P0, a.policy), run_all(P1, a.policy)
    print("바꾼 것: " + ", ".join(a.set))
    for n in r0["runs"]:
        b, c = summary_line(r0["M"], n, r0["runs"][n]), summary_line(r1["M"], n, r1["runs"][n])
        print(f"\n[{n}]")
        for k, lab, f in [("verdict", "판정", str), ("fail", "FAIL", str), ("warn", "WARN", str), ("purchases", "구매", str), ("felt", "체감", str),
                          ("felt_first_hour", "첫 1시간 체감", str), ("longest_gap", "가장 긴 공백", ft), ("final_income", "끝 수입/초", fm),
                          ("never_bought", "못 산 것", str)]:
            x, y = b[k], c[k]
            print(f"  {lab:<12} {f(x) if x is not None else '-':>10} → {f(y) if y is not None else '-'}")
        old = {(r["check"], r["detail"]) for r in r0["runs"][n]["rows"]}
        new = [r for r in r1["runs"][n]["rows"] if (r["check"], r["detail"]) not in old and r["status"] == "FAIL"]
        if new:
            print("  새로 생긴 FAIL:")
            for r in new[:8]:
                print(f"    {r['check']}: {r['detail']}")
        f0 = {(e["id"], e["level"]): e["t"] for e in r0["runs"][n]["A"]["land"]}
        f1 = {(e["id"], e["level"]): e["t"] for e in r1["runs"][n]["A"]["land"]}
        moved = []
        for key in f0.keys() | f1.keys():
            x, y = f0.get(key), f1.get(key)
            if x is None or y is None or abs(x - y) > max(60, 0.15 * max(x, y)):
                moved.append((min(v for v in (x, y) if v is not None), key, x, y))
        if moved:
            print("  구매 시각이 크게 바뀐 것:")
            for _, key, x, y in sorted(moved)[:15]:
                print(f"    {item_label(r0['M'], key[0], key[1])}: {ft(x) if x is not None else '못 삼'} → {ft(y) if y is not None else '못 삼'}")


EXAMPLE = {
    "schema": SCHEMA,
    "game": "example idle",
    "currency": "coin",
    "horizon_min": 120,
    "assumptions": ["손님은 쉬지 않고 온다", "오프라인 수입은 넣지 않았다"],
    "vars": {"BASE_PRICE": 2.0, "SPAWN": 6.0},
    "stats": {
        "price": "BASE_PRICE * (1 + 0.5*lv('recipe')) * (1 + total('menu', 'bonus'))",
        "visitors": "(1 + lv('ad')*0.5) / SPAWN",
        "income": "price * min(visitors, 2*lv('table')/10)"
    },
    "watch": ["income", "visitors"],
    "queues": {"research": "1"},
    "templates": {"res": {"queue": "research", "time": "8 * (cost/20)**0.5", "tags": ["research"]}},
    "start": {"money": 0, "levels": {"table": 1}},
    "items": [
        {"id": "table", "name": "테이블", "tags": ["seat"], "max": 8, "fields": {"base": 15}, "cost": "floor(base*1.6**(level-1))", "visible": True},
        {"id": "ad", "name": "광고", "max": 5, "fields": {"base": 40}, "cost": "floor(base*2.2**level)"},
        {"id": "recipe", "name": "레시피 연구", "use": "res", "max": 5, "fields": {"base": 60}, "cost": "floor(base*3**level)"},
        {"id": "cake", "name": "케이크", "tags": ["menu"], "fields": {"bonus": 0.3}, "cost": 300, "visible": True},
        {"id": "pie", "name": "파이", "tags": ["menu"], "fields": {"bonus": 0.3}, "cost": 6000, "visible": True},
        {"id": "sign", "name": "간판 색칠", "max": 3, "fields": {"base": 50}, "cost": "base*(level+1)", "visible": False}
    ],
    "ladders": {"메뉴": ["cake", "pie"], "광고": "ad"},
    "policies": {
        "active": {"type": "best_payoff", "check_every": 15, "why": "자주 들여다보고 가장 빨리 본전을 뽑는 것부터 산다"},
        "cheapest": {"type": "cheapest", "check_every": 30, "why": "보이는 가장 싼 것부터 산다"}
    },
    "targets": {
        "gap_phases": [{"until_min": 30, "max_gap_min": 2}, {"until_min": 120, "max_gap_min": 8}],
        "first_felt_max_min": 1, "max_gap_growth": 2.5, "max_cost_ratio": 4, "min_effect_pct": 5,
        "max_unfelt_share": 0.25, "min_felt_first_hour": 10
    }
}


def cmd_init(a):
    p = Path(a.file)
    if p.exists() and not a.force:
        die(f"{a.file} 가 이미 있다. 덮어쓰려면 --force")
    P = copy.deepcopy(EXAMPLE)
    P["game"] = a.game
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(P, ensure_ascii=False, indent=1))
    print(json.dumps({"wrote": str(p), "next": "stats, items, targets 를 게임에 맞게 고친 뒤 pace.py check"}, ensure_ascii=False))


def cmd_selftest(a):
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(f"{'ok  ' if cond else 'FAIL'} {name}{(' — ' + detail) if detail and not cond else ''}")
        ok = ok and cond

    # 1. exact timing: income 1/s, a generator ladder, buy-cheapest
    P = {"game": "t", "horizon_min": 10, "vars": {}, "stats": {"income": "1 + lv('a') + lv('b')"}, "watch": ["income"],
         "items": [{"id": "a", "cost": 30}, {"id": "b", "cost": 62}],
         "policies": {"c": {"type": "cheapest", "check_every": 1}}, "targets": {"min_effect_pct": 5}}
    r = run_all(P)["runs"]["c"]
    ts = [e["t"] for e in r["A"]["land"]]
    # a at 30s (30 coins at 1/s), then b needs 62 at 2/s = 31s more -> 61s
    check("구매 시각이 정확값과 같다 (30초, 61초)", ts == [30.0, 61.0], str(ts))
    check("효과 %가 정확하다 (+100%, +50%)", [round(e["effect"]["income"], 6) for e in r["A"]["land"]] == [100.0, 50.0])
    # 2. a planted dead zone and a planted steep price jump
    P2 = copy.deepcopy(P)
    P2["items"].append({"id": "c", "cost": 3000, "req": ["b"]})
    P2["ladders"] = {"L": ["a", "b", "c"]}
    P2["targets"] = {"gap_phases": [{"until_min": None, "max_gap_min": 2}], "max_cost_ratio": 4, "min_effect_pct": 5}
    res = run_all(P2)["runs"]["c"]
    checks = {r_["check"] for r_ in res["rows"]}
    check("심어 둔 공백(3000 짜리)을 dead_zone 으로 잡는다", "dead_zone" in checks, str(checks))
    check("심어 둔 가격 점프(62→3000)를 price_jump 로 잡는다", "price_jump" in checks, str(checks))
    # 3. a planted unnoticeable upgrade
    P3 = copy.deepcopy(P)
    P3["stats"]["income"] = "1 + lv('a') + lv('b') + 0.01*lv('tiny')"
    P3["items"].append({"id": "tiny", "cost": 5})
    res = run_all(P3)["runs"]["c"]
    check("효과 1%짜리를 unfelt 로 잡는다", any(r_["check"] == "unfelt" for r_ in res["rows"]))
    P3["items"][-1]["visible"] = True
    res = run_all(P3)["runs"]["c"]
    check("화면에 보이는(visible) 것은 효과가 작아도 넘어간다", not any(r_["check"] == "unfelt" for r_ in res["rows"]))
    # 4. research queue and time
    P4 = {"game": "t", "horizon_min": 5, "stats": {"income": "1 + lv('r')"}, "watch": ["income"], "queues": {"q": "1"},
          "items": [{"id": "r", "cost": 10, "time": 20, "queue": "q", "max": 2}], "policies": {"c": {"type": "cheapest", "check_every": 1}}}
    ev = run_all(P4)["runs"]["c"]["R"]["events"]
    seq = [(e["kind"], e["t"]) for e in ev]
    check("연구는 시작에 돈을 내고 끝나야 효과가 난다 (10초 시작, 30초 완료)", seq[:2] == [("start", 10.0), ("done", 30.0)], str(seq[:3]))
    # 5. best payoff prefers the better deal
    P5 = {"game": "t", "horizon_min": 2, "stats": {"income": "1 + 0.1*lv('weak') + 2*lv('strong')"}, "watch": ["income"],
          "items": [{"id": "weak", "cost": 20}, {"id": "strong", "cost": 30}], "policies": {"b": {"type": "best_payoff", "check_every": 1}}}
    first = run_all(P5)["runs"]["b"]["A"]["land"][0]["id"]
    check("best_payoff 는 회수가 빠른 것을 먼저 산다", first == "strong", first)
    # 6. sandbox
    for bad in ["__import__('os')", "open('x')", "(1).real", "[1,2]"]:
        try:
            Expr(bad, "test")
            check(f"식 샌드박스가 {bad!r} 를 막는다", False)
        except BadFile:
            check(f"식 샌드박스가 {bad!r} 를 막는다", True)
    # 7. determinism
    a1 = json.dumps(run_all(copy.deepcopy(EXAMPLE))["runs"]["active"]["R"]["events"], default=str)
    a2 = json.dumps(run_all(copy.deepcopy(EXAMPLE))["runs"]["active"]["R"]["events"], default=str)
    check("같은 파일은 같은 결과", a1 == a2)
    # 8. aggregates
    P8 = {"game": "t", "stats": {"income": "1", "w": "wavg('m', 'p', 'wt')", "tt": "total('m', 'p')", "tp": "top('m', 'p', 'wt')"},
          "items": [{"id": "x", "tags": ["m"], "fields": {"p": 10, "wt": 1}, "max": 3}, {"id": "y", "tags": ["m"], "fields": {"p": 40, "wt": 3}}]}
    M8 = Model(P8)
    S = M8.evaluate({"x": 2, "y": 1}, 0)
    check("wavg, total, top 이 정확하다", (S["w"], S["tt"], S["tp"]) == (32.5, 60.0, 3.0), str((S["w"], S["tt"], S["tp"])))
    print("selftest:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description="progression-pacing: 진행 속도(공백, 가격 점프, 체감 안 되는 업그레이드) 검사")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--file", default=DEFAULT_FILE, help=f"진행 파일 (기본 {DEFAULT_FILE})")
        p.add_argument("--set", action="append", help="파일을 바꾸지 않고 값만 바꿔 본다: items.rabbit.cost=400, items.ad.fields.base=*0.8, vars.SPAWN=5")
        p.add_argument("--sets-file", help="--set 을 한 줄에 하나씩 적은 파일(# 주석 가능). 제안 묶음을 저장해 두고 다시 잴 때")
        p.add_argument("--policy", help="이 정책만 돌린다")

    p = sub.add_parser("init", help="balance/pacing.json 예시를 만든다")
    p.add_argument("--file", default=DEFAULT_FILE)
    p.add_argument("--game", default="game")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("check", help="정책마다 한 판을 돌려 판정하고 보고서를 쓴다. FAIL 이면 종료 코드 1")
    common(p)
    p.add_argument("--out", help="보고서 폴더 (기본: 진행 파일 옆 pacing/)")
    p.add_argument("--strict", action="store_true", help="WARN 도 실패로 본다")
    p.add_argument("--verify", action="store_true", help="제안한 가격을 한꺼번에 넣고 다시 돌려 전후를 보인다")
    p.add_argument("--show", type=int, default=12, help="화면에 보일 판정 줄 수")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("whatif", help="값을 바꾸기 전과 후를 비교한다")
    common(p)
    p.set_defaults(fn=cmd_whatif)

    p = sub.add_parser("selftest", help="시뮬레이터와 검사 자체를 시험한다")
    p.set_defaults(fn=cmd_selftest)

    a = ap.parse_args()
    if getattr(a, "sets_file", None):
        extra = [ln.strip() for ln in Path(a.sets_file).read_text().splitlines() if ln.strip() and not ln.strip().startswith("#")]
        a.set = (a.set or []) + extra
    a.fn(a)


if __name__ == "__main__":
    main()
