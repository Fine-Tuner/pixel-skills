#!/usr/bin/env python3
"""balance-qa: run a game's own headless balance runner as many processes at once,
merge the per-unit records they print, and judge the merged numbers against targets.

The game keeps its rules; this script only fans out, collects, counts and judges.
Standard library only (Python 3.9+).

Contract with the game's runner
  - it takes a seed (and usually a unit count) on the command line
  - it prints one line per fact it wants measured:  @bqa {"k": "round", "winner": "seeker", ...}
  - the same seed gives the same records
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import itertools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import NormalDist

PREFIX = "@bqa "
Z95 = 1.959964
DEFAULT_ALARMS = [r"SCRIPT ERROR", r"^ERROR", r"Traceback \(most recent call last\)", r"stack traceback", r"Segmentation fault"]


def die(msg: str, code: int = 2):
    print("오류: " + msg, file=sys.stderr)
    sys.exit(code)


# ----------------------------------------------------------------------------- config

def load_cfg(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        die(f"{path} 가 없다. `bqa.py init` 으로 만든 뒤 게임에 맞게 고친다")
    try:
        cfg = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        die(f"{path} 를 읽을 수 없다: {e}")
    run = cfg.get("run")
    if not isinstance(run, dict) or not isinstance(run.get("cmd"), list) or not run["cmd"]:
        die("run.cmd 가 없다: 게임의 실행기를 부르는 명령을 목록으로 적는다")
    joined = " ".join(map(str, run["cmd"]))
    if "{seed}" not in joined:
        die("run.cmd 에 {seed} 가 없다: 조각마다 다른 시드를 줄 수 없으면 같은 판을 여러 번 세게 된다")
    for k in (run.get("matrix") or {}):
        if "{" + k + "}" not in joined:
            die(f"run.matrix.{k} 가 run.cmd 에 쓰이지 않는다: {{{k}}} 를 명령에 넣는다")
    seen = set()
    for m in cfg.get("metrics", []):
        if "id" not in m:
            die(f"metrics 항목에 id 가 없다: {m}")
        if m["id"] in seen:
            die(f"metrics 의 id 가 겹친다: {m['id']}")
        seen.add(m["id"])
        if sum(k in m for k in ("rate", "mean", "ratio", "share")) != 1:
            die(f"지표 {m['id']}: rate, mean, ratio, share 중 정확히 하나를 적는다")
    for t in cfg.get("targets", []):
        if "metric" not in t:
            die(f"targets 항목에 metric 이 없다: {t}")
        if not any(k in t for k in ("min", "max", "max_spread", "max_ratio")):
            die(f"목표 {t['metric']}: min, max, max_spread, max_ratio 중 하나는 있어야 한다")
    return cfg


def default_jobs() -> int:
    """Performance cores on Apple silicon (efficiency cores slow every process down), else all but one."""
    if sys.platform == "darwin":
        try:
            n = int(subprocess.run(["sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True, timeout=5).stdout.strip())
            if n > 0:
                return n
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
    return max(1, (os.cpu_count() or 2) - 1)


# ----------------------------------------------------------------------------- running

def plan(cfg: dict, units: int) -> list[dict]:
    """Shards depend only on the config and the unit count, never on --jobs: same request, same records."""
    run = cfg["run"]
    ups = max(1, int(run.get("units_per_shard", 10)))
    base = int(run.get("seed_base", 1))
    matrix = run.get("matrix") or {}
    keys = list(matrix)
    cells = [dict(zip(keys, c)) for c in itertools.product(*[matrix[k] for k in keys])] or [{}]
    takes_units = "{units}" in " ".join(map(str, run["cmd"]))
    shards = []
    for cell in cells:
        left, j = units, 0
        while left > 0:
            n = min(ups, left) if takes_units else ups
            shards.append({"cell": cell, "seed": base + j, "units": n})
            left -= n
            j += 1
    for i, s in enumerate(shards):
        s["idx"] = i
    return shards


def cell_name(cell: dict) -> str:
    return ",".join(f"{k}={v}" for k, v in cell.items())


def fill(arg, sub: dict) -> str:
    out = str(arg)
    for k, v in sub.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def where_ok(rec: dict, where: dict | None) -> bool:
    for k, v in (where or {}).items():
        x = rec.get(k)
        if isinstance(v, list):
            if x not in v:
                return False
        elif x != v:
            return False
    return True


def run_shard(cfg: dict, s: dict, logdir: Path) -> dict:
    run = cfg["run"]
    cmd = [fill(a, {"seed": s["seed"], "units": s["units"], **s["cell"]}) for a in run["cmd"]]
    t0 = time.time()
    status, rc, out = "ok", None, ""
    try:
        p = subprocess.run(cmd, cwd=run.get("cwd") or None, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=float(run.get("timeout", 900)), text=True, errors="replace")
        out, rc = p.stdout or "", p.returncode
    except subprocess.TimeoutExpired as e:
        raw = e.stdout or ""
        out = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        status = f"시간 초과({run.get('timeout', 900)}초)"
    except OSError as e:
        status = f"실행 실패: {e}"
    secs = time.time() - t0
    (logdir / f"shard-{s['idx']:04d}.log").write_text("$ " + " ".join(cmd) + "\n" + out)

    records, bad = [], 0
    alarms = []
    alarm_re = [re.compile(p) for p in cfg.get("log_alarms", DEFAULT_ALARMS)]
    ignore_re = [re.compile(i["pattern"] if isinstance(i, dict) else i) for i in cfg.get("log_ignore", [])]
    for line in out.splitlines():
        st = line.lstrip()
        if st.startswith(PREFIX):
            try:
                rec = json.loads(st[len(PREFIX):])
                if not isinstance(rec, dict):
                    raise ValueError
            except ValueError:
                bad += 1
                continue
            for k, v in s["cell"].items():
                rec.setdefault(k, v)
            rec["_seed"], rec["_shard"], rec["_cell"] = s["seed"], s["idx"], cell_name(s["cell"])
            records.append(rec)
        elif any(r.search(line) for r in alarm_re) and not any(r.search(line) for r in ignore_re):
            alarms.append(line.strip()[:200])
    if status == "ok":
        ok_codes = run.get("ok_codes", [0])
        if rc not in ok_codes:
            status = f"종료 코드 {rc}"
        elif bad:
            status = f"읽을 수 없는 기록 {bad}줄"
        elif not records:
            status = "기록 없음"
        elif run.get("unit"):
            got = sum(1 for r in records if where_ok(r, run["unit"]))
            if got != s["units"]:
                status = f"덜 끝남({got}/{s['units']})"
    return {"idx": s["idx"], "cell": s["cell"], "seed": s["seed"], "units": s["units"], "status": status, "rc": rc,
            "secs": round(secs, 2), "records": records, "alarms": alarms, "cmd": " ".join(cmd)}


def run_all(cfg: dict, shards: list[dict], jobs: int, logdir: Path, quiet: bool = False) -> list[dict]:
    logdir.mkdir(parents=True, exist_ok=True)
    results = [None] * len(shards)
    done = 0
    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = {ex.submit(run_shard, cfg, s, logdir): s for s in shards}
        for f in cf.as_completed(futs):
            r = f.result()
            results[r["idx"]] = r
            done += 1
            if not quiet:
                mark = "" if r["status"] == "ok" else "  ← " + r["status"]
                print(f"  [{done:>3}/{len(shards)}] {cell_name(r['cell']) or '-':<24} seed={r['seed']:<4} "
                      f"{r['units']}단위 {r['secs']:.1f}초 기록 {len(r['records'])}{mark}", flush=True)
    return results


def records_sha(cfg: dict, records: list[dict]) -> str:
    vol = set(cfg.get("volatile", []))
    h = hashlib.sha256()
    for r in records:
        h.update(json.dumps({k: v for k, v in r.items() if k not in vol}, sort_keys=True, ensure_ascii=False).encode())
        h.update(b"\n")
    return h.hexdigest()[:16]


def git_info(cwd: str | None) -> dict:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=10)
        if sha.returncode != 0:
            return {}
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=cwd, capture_output=True, text=True, timeout=10)
        return {"sha": sha.stdout.strip(), "dirty": bool(dirty.stdout.strip())}
    except (OSError, subprocess.SubprocessError):
        return {}


# ----------------------------------------------------------------------------- statistics

class Stat:
    __slots__ = ("value", "lo", "hi", "n", "den", "se", "pct")

    def __init__(self, value, lo, hi, n, den, se, pct):
        self.value, self.lo, self.hi, self.n, self.den, self.se, self.pct = value, lo, hi, n, den, se, pct


def wilson(k: float, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def ratio_stat(pairs: dict, ratelike: bool) -> Stat | None:
    """R = sum(N) / sum(D) over independent clusters (one match, one round: whatever was played from its own seed).
    Records inside one cluster move together, so the error comes from the spread between clusters
    (ratio estimator, linearised): var = n/(n-1) * sum((N_i - R*D_i)^2) / (sum D)^2."""
    cl = [(a, b) for a, b in pairs.values() if b > 0]
    n = len(cl)
    sn, sd = sum(a for a, _ in cl), sum(b for _, b in cl)
    if n == 0 or sd == 0:
        return None
    r = sn / sd
    if n < 2:
        return Stat(r, None, None, n, sd, None, ratelike)
    se = math.sqrt(n / (n - 1) * sum((a - r * b) ** 2 for a, b in cl)) / sd
    if ratelike and (se == 0 or r <= 0 or r >= 1):
        lo, hi = wilson(r * n, n)  # no spread seen (all 0s or all 1s): fall back to clusters as trials
        return Stat(r, lo, hi, n, sd, (hi - lo) / (2 * Z95), True)
    lo, hi = r - Z95 * se, r + Z95 * se
    if ratelike:
        lo, hi = max(0.0, lo), min(1.0, hi)
    return Stat(r, lo, hi, n, sd, se, ratelike)


def gname(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).replace(".", "_").strip() or "-"


def is_num(x) -> bool:
    return isinstance(x, (int, float)) and not (isinstance(x, float) and math.isnan(x))


def rate_hit(spec, rec):
    """-> True/False, or None when the record has no value for it."""
    if isinstance(spec, str):
        x = rec.get(spec)
        return None if x is None else bool(x)
    x = rec.get(spec["field"])
    if x is None:
        return None
    if "eq" in spec:
        return x == spec["eq"]
    if "in" in spec:
        return x in spec["in"]
    for op, fn in (("gt", lambda a, b: a > b), ("ge", lambda a, b: a >= b), ("lt", lambda a, b: a < b), ("le", lambda a, b: a <= b)):
        if op in spec:
            return is_num(x) and fn(x, spec[op])
    return bool(x)


def compute(cfg: dict, records: list[dict]) -> tuple[dict, list[dict]]:
    """-> ({metric name: Stat}, [per-metric notes])"""
    cfields = cfg.get("cluster", [])

    def ckey(r):
        return (r.get("_cell"), r.get("_seed")) + tuple(r.get(f) for f in cfields)

    stats, notes = {}, []
    for m in cfg.get("metrics", []):
        where, by = m.get("where"), m.get("by")
        acc: dict = {}
        used = skipped = 0
        ratelike = "rate" in m or "share" in m or bool(m.get("pct"))  # pct: a ratio that is a proportion (hits / shots)
        if "share" in m:
            tot: dict = {}
            hit: dict = {}
            for r in records:
                if not where_ok(r, where):
                    continue
                c = ckey(r)
                tot[c] = tot.get(c, 0) + 1
                used += 1
                vals = r.get(m["share"])
                vals = [] if vals is None else (vals if isinstance(vals, list) else [vals])
                for v in {gname(x) for x in vals}:
                    hit.setdefault(v, {})
                    hit[v][c] = hit[v].get(c, 0) + 1
            for v in m.get("values", []):
                hit.setdefault(gname(v), {})
            for v, h in hit.items():
                acc[v] = {c: [h.get(c, 0), t] for c, t in tot.items()}
        else:
            for r in records:
                if not where_ok(r, where):
                    continue
                if "rate" in m:
                    h = rate_hit(m["rate"], r)
                    if h is None:
                        skipped += 1
                        continue
                    num, den = (1.0 if h else 0.0), 1.0
                elif "mean" in m:
                    x = r.get(m["mean"])
                    if not is_num(x):
                        skipped += 1
                        continue
                    num, den = float(x), 1.0
                else:
                    a, b = r.get(m["ratio"][0]), r.get(m["ratio"][1])
                    if not (is_num(a) and is_num(b)):
                        skipped += 1
                        continue
                    num, den = float(a), float(b)
                if by:
                    g = r.get(by)
                    if g is None:
                        skipped += 1
                        continue
                    groups = {gname(x) for x in g} if isinstance(g, list) else {gname(g)}
                else:
                    groups = {""}
                used += 1
                c = ckey(r)
                for g in groups:
                    cell = acc.setdefault(g, {}).setdefault(c, [0.0, 0.0])
                    cell[0] += num
                    cell[1] += den
        made = 0
        for g, pairs in acc.items():
            st = ratio_stat(pairs, ratelike)
            if st is not None:
                stats[m["id"] + ("." + g if g != "" else "")] = st
                made += 1
        notes.append({"id": m["id"], "used": used, "skipped": skipped, "made": made})
    return stats, notes


# ----------------------------------------------------------------------------- targets

def match(pattern: str, names) -> list[str]:
    pt = pattern.split(".")
    out = []
    for n in names:
        nt = n.split(".")
        if len(nt) == len(pt) and all(a == "*" or a == b for a, b in zip(pt, nt)):
            out.append(n)
    return out


def metric_def(cfg: dict, name: str) -> dict:
    best = {}
    for m in cfg.get("metrics", []):
        if name == m["id"] or name.startswith(m["id"] + "."):
            if len(m["id"]) > len(best.get("id", "")):
                best = m
    return best


def fmt(v, st: Stat | None = None, m: dict | None = None, pct: bool | None = None) -> str:
    if v is None:
        return "-"
    as_pct = pct if pct is not None else (st.pct if st is not None else False)
    if as_pct:
        return f"{v * 100:.1f}%"
    return f"{v:.{int((m or {}).get('digits', 2))}f}{(m or {}).get('unit', '')}"


def judge(cfg: dict, stats: dict) -> list[dict]:
    rows = []
    default_min_n = int(cfg.get("min_n", 30))
    for ti, t in enumerate(cfg.get("targets", [])):
        names = match(t["metric"], stats)
        why = t.get("why", "")
        if not names:
            rows.append({"ti": ti, "metric": t["metric"], "verdict": "FAIL", "value": "측정값 없음", "target": target_text(t, None),
                         "note": "이 이름의 지표가 없다: 지표 id 와 실행기의 기록을 확인한다", "why": why})
            continue
        k = len(names)
        zk = NormalDist().inv_cdf(1 - 0.025 / k)  # one target over k metrics: keep the family at 95%
        min_n = int(t.get("min_n", default_min_n))
        if "min" in t or "max" in t:
            lo_t, hi_t = t.get("min", -math.inf), t.get("max", math.inf)
            for n in sorted(names):
                s = stats[n]
                base = {"ti": ti, "metric": n, "value": f"{fmt(s.value, s, metric_def(cfg, n))} [{fmt(s.lo, s, metric_def(cfg, n))}, {fmt(s.hi, s, metric_def(cfg, n))}]",
                        "target": target_text(t, s), "n": s.n, "why": why}
                if t.get("exact"):  # an invariant (stuck NPCs = 0): one sighting is a failure, no sampling slack
                    hit = lo_t <= s.value <= hi_t
                    rows.append({**base, "verdict": "PASS" if hit else "FAIL", "note": "" if hit else "허용 오차 없는 목표(exact)"})
                elif s.se is None or s.n < min_n:
                    rows.append({**base, "verdict": "WARN", "note": f"표본 부족: 독립 표본 {s.n}개(최소 {min_n}). 판정하지 않았다"})
                elif lo_t <= s.value <= hi_t:
                    edge = s.value - zk * s.se < lo_t or s.value + zk * s.se > hi_t
                    rows.append({**base, "verdict": "PASS", "note": "구간이 목표 경계에 걸친다" if edge else ""})
                elif s.value + zk * s.se >= lo_t and s.value - zk * s.se <= hi_t:
                    rows.append({**base, "verdict": "WARN", "note": "표본 오차 안: 목표 밖이지만 구간이 목표에 걸친다. 단위를 늘려 다시 잰다"})
                else:
                    rows.append({**base, "verdict": "FAIL", "note": ""})
        for key in ("max_spread", "max_ratio"):
            if key not in t:
                continue
            el = [(n, stats[n]) for n in names if stats[n].se is not None and stats[n].n >= min_n]
            base = {"ti": ti, "metric": t["metric"], "target": f"{'최대-최소' if key == 'max_spread' else '최대/최소'} ≤ {t[key]:g}", "why": why}
            if len(el) < 2:
                rows.append({**base, "verdict": "WARN", "value": "-", "note": f"표본 부족: 독립 표본 {min_n}개 이상인 지표가 둘 미만"})
                continue
            hi_n, hi_s = max(el, key=lambda x: x[1].value)
            lo_n, lo_s = min(el, key=lambda x: x[1].value)
            if key == "max_spread":
                point = hi_s.value - lo_s.value
                sure = (hi_s.value - zk * hi_s.se) - (lo_s.value + zk * lo_s.se)
                shown = fmt(point, hi_s, metric_def(cfg, hi_n)) + ("p" if hi_s.pct else "")
            else:
                point = hi_s.value / lo_s.value if lo_s.value > 0 else math.inf
                den = lo_s.value + zk * lo_s.se
                sure = (hi_s.value - zk * hi_s.se) / den if den > 0 else math.inf
                shown = f"{point:.2f}배"
            who = f"최대 {hi_n.split('.')[-1]}, 최소 {lo_n.split('.')[-1]}"
            if point <= t[key]:
                rows.append({**base, "verdict": "PASS", "value": shown, "note": who})
            elif sure > t[key]:
                rows.append({**base, "verdict": "FAIL", "value": shown, "note": who})
            else:
                rows.append({**base, "verdict": "WARN", "value": shown, "note": who + ". 표본 오차 안: 단위를 늘려 다시 잰다"})
    return rows


def target_text(t: dict, s: Stat | None) -> str:
    pct = s.pct if s is not None else False
    f = (lambda v: f"{v * 100:g}%") if pct else (lambda v: f"{v:g}")
    if "min" in t and "max" in t:
        return f"{f(t['min'])}~{f(t['max'])}"
    if "min" in t:
        return f"≥ {f(t['min'])}"
    if "max" in t:
        return f"≤ {f(t['max'])}"
    return ""


# ----------------------------------------------------------------------------- run storage

def qa_dir(cfg_path: str) -> Path:
    return Path(cfg_path).resolve().parent / "qa"


def resolve_run(cfg_path: str, label: str | None) -> Path:
    base = qa_dir(cfg_path)
    if not label:
        latest = base / "LATEST"
        if not latest.exists():
            die("아직 실행한 적이 없다. 먼저 `bqa.py run`")
        label = latest.read_text().strip()
    d = base / label
    if not (d / "records.jsonl").exists():
        die(f"실행 기록이 없다: {d}")
    return d


def load_records(d: Path) -> list[dict]:
    return [json.loads(line) for line in (d / "records.jsonl").read_text().splitlines() if line.strip()]


def write_report(cfg: dict, d: Path, meta: dict, stats: dict, notes: list[dict], rows: list[dict]) -> str:
    L = []
    g = meta.get("git") or {}
    code = f"{g.get('sha', '?')}{' + 커밋 안 된 수정' if g.get('dirty') else ''}" if g else "git 아님"
    bad = [s for s in meta["shards"] if s["status"] != "ok"]
    L += [f"# 밸런스 QA: {cfg.get('game', '')} · {meta['label']}", "",
          f"- 단위: {meta['units_done']}{cfg['run'].get('unit_name', '단위')} (조각 {len(meta['shards'])}개, 동시 {meta['jobs']}개, {meta['elapsed']:.0f}초)",
          f"- 시드: {meta['seed_first']}~{meta['seed_last']} · 기록 {meta['records']}줄 · 기록 지문 `{meta['records_sha']}`",
          f"- 코드: {code} · 설정 지문 `{meta['config_sha']}`",
          "- 숫자는 봇끼리의 결과다. 구간은 95%이고, 한 판(같은 시드) 안의 기록은 묶어서 오차를 셌다.", ""]
    if bad:
        L += [f"## 실패한 조각 {len(bad)}개", "", "이 조각의 기록은 합계에서 빠졌다. 아래 숫자는 남은 조각만의 것이다.", "",
              "| 조각 | 칸 | 시드 | 상태 | 로그 |", "|---|---|---|---|---|"]
        L += [f"| {s['idx']} | {cell_name(s['cell']) or '-'} | {s['seed']} | {s['status']} | logs/shard-{s['idx']:04d}.log |" for s in bad]
        L.append("")
    alarms = meta.get("alarms") or []
    if alarms:
        L += [f"## 로그 경보 {meta['alarm_lines']}줄", "", "실행기 로그에 오류로 보이는 줄이 있다. 알고 있는 잡음이면 설정의 `log_ignore` 에 이유와 함께 적는다.", ""]
        L += [f"- `{a}`" for a in alarms[:8]]
        L.append("")
    L += ["## 목표", ""]
    if not rows:
        L += ["목표가 없다. 검사한 것이 없으니 통과가 아니다. 설정의 `targets` 에 사용자가 정한 범위를 적는다.", ""]
    else:
        for ti, t in enumerate(cfg.get("targets", [])):
            mine = [r for r in rows if r["ti"] == ti]
            c = {v: sum(1 for r in mine if r["verdict"] == v) for v in ("PASS", "WARN", "FAIL")}
            L.append(f"- **{t['metric']}** {mine[0]['target'] if mine else ''}: PASS {c['PASS']} · WARN {c['WARN']} · FAIL {c['FAIL']}. {t.get('why', '(이유 없음)')}")
        L.append("")
        rest = [r for r in rows if r["verdict"] != "PASS"]
        if rest:
            L += ["통과하지 못한 것(통과한 값은 아래 지표 표에 있다):", "", "| 판정 | 지표 | 값 [95% 구간] | 목표 | 독립 표본 | 비고 |", "|---|---|---|---|---|---|"]
            order = {"FAIL": 0, "WARN": 1}
            for r in sorted(rest, key=lambda r: order[r["verdict"]]):
                L.append(f"| {r['verdict']} | {r['metric']} | {r['value']} | {r['target']} | {r.get('n', '')} | {r.get('note', '')} |")
            L.append("")
    L += ["## 지표", ""]
    for m in cfg.get("metrics", []):
        names = [n for n in stats if n == m["id"] or n.startswith(m["id"] + ".")]
        names = [n for n in names if metric_def(cfg, n).get("id") == m["id"]]
        note = next((x for x in notes if x["id"] == m["id"]), {})
        title = m.get("title", "")
        L.append(f"### {m['id']}" + (f": {title}" if title else ""))
        if note.get("skipped"):
            L.append(f"값이 없는 기록 {note['skipped']}개는 뺐다.")
        if not names:
            L += ["", "값이 나오지 않았다. " + ("맞는 기록은 있는데 분모가 전부 0이거나 값이 비어 있다: 실행기가 이 항목을 실제로 세고 있는지 확인한다."
                                       if note.get("used") or note.get("skipped") else "실행기가 이 지표에 필요한 줄을 내지 않았다."), ""]
            continue
        L += ["", "| 지표 | 값 | 95% 구간 | 독립 표본 | 분모 |", "|---|---|---|---|---|"]
        for n in sorted(names, key=lambda n: -stats[n].value):
            s = stats[n]
            L.append(f"| {n} | {fmt(s.value, s, m)} | {fmt(s.lo, s, m)} ~ {fmt(s.hi, s, m)} | {s.n} | {s.den:g} |")
        L.append("")
    text = "\n".join(L)
    (d / "report.md").write_text(text)
    measured = {"source": f"balance-qa:{meta['label']}", "records_sha": meta["records_sha"],
                "metrics": {cfg.get("profile", "typical"): {n: {"value": s.value, "lo": s.lo, "hi": s.hi, "n": s.n} for n, s in sorted(stats.items())}}}
    (d / "measured.json").write_text(json.dumps(measured, ensure_ascii=False, indent=1))
    return text


def summarize(cfg: dict, d: Path, meta: dict) -> int:
    records = load_records(d)
    stats, notes = compute(cfg, records)
    rows = judge(cfg, stats)
    write_report(cfg, d, meta, stats, notes, rows)
    bad = [s for s in meta["shards"] if s["status"] != "ok"]
    c = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("PASS", "WARN", "FAIL")}
    print(f"\n{cfg.get('game', '')} · {meta['label']} · {meta['units_done']}{cfg['run'].get('unit_name', '단위')} · "
          f"{meta['elapsed']:.0f}초 · 기록 지문 {meta['records_sha']}")
    if bad:
        print(f"실패한 조각 {len(bad)}/{len(meta['shards'])}: " + "; ".join(f"#{s['idx']} {s['status']}" for s in bad[:5]))
    if meta.get("alarm_lines"):
        print(f"로그 경보 {meta['alarm_lines']}줄 (예: {meta['alarms'][0]})")
    if not rows:
        print("목표가 없다: 검사한 것이 없으니 통과가 아니다")
    for r in rows:
        if r["verdict"] != "PASS":
            print(f"  {r['verdict']} {r['metric']}: {r['value']} (목표 {r['target']}) {r.get('note', '')}")
    print(f"목표 PASS {c['PASS']} · WARN {c['WARN']} · FAIL {c['FAIL']} → {d / 'report.md'}")
    return 1 if (c["FAIL"] or bad or not records) else 0


# ----------------------------------------------------------------------------- commands

def cmd_run(a) -> int:
    cfg = load_cfg(a.config)
    units = a.units or int(cfg["run"].get("units", 0))
    if units <= 0:
        die("몇 단위를 돌릴지 모른다: --units N 또는 설정의 run.units")
    jobs = a.jobs or default_jobs()
    label = a.label or time.strftime("%Y%m%d-%H%M%S")
    if not re.fullmatch(r"[\w.\-]+", label):
        die("--label 은 글자, 숫자, -, _, . 만 쓴다")
    d = qa_dir(a.config) / label
    if d.exists():
        if any(d.iterdir()) and not (d / "run.json").exists():
            die(f"{d} 에 이 도구가 만들지 않은 파일이 있다. 다른 --label 을 쓴다")
        shutil.rmtree(d)
    (d / "logs").mkdir(parents=True)
    shards = plan(cfg, units)
    cells = len({cell_name(s["cell"]) for s in shards})
    print(f"{cfg.get('game', '')}: {cells}칸 × {units}{cfg['run'].get('unit_name', '단위')} = 조각 {len(shards)}개, 동시 {jobs}개")
    t0 = time.time()
    results = run_all(cfg, shards, jobs, d / "logs", a.quiet)
    elapsed = time.time() - t0
    good = [r for r in results if r["status"] == "ok"]
    records = [rec for r in good for rec in r["records"]]
    with (d / "records.jsonl").open("w") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    alarms = [x for r in results for x in r["alarms"]]
    meta = {"label": label, "game": cfg.get("game", ""), "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
            "elapsed": round(elapsed, 1), "jobs": jobs, "units": units, "units_done": sum(r["units"] for r in good),
            "seed_first": min(s["seed"] for s in shards), "seed_last": max(s["seed"] for s in shards),
            "records": len(records), "records_sha": records_sha(cfg, records),
            "config_sha": hashlib.sha256(Path(a.config).read_bytes()).hexdigest()[:12], "git": git_info(cfg["run"].get("cwd")),
            "alarm_lines": len(alarms), "alarms": sorted(set(alarms))[:20],
            "shards": [{k: v for k, v in r.items() if k not in ("records", "alarms")} | {"n_records": len(r["records"])} for r in results]}
    (d / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    (qa_dir(a.config) / "LATEST").write_text(label)
    return summarize(cfg, d, meta)


def cmd_report(a) -> int:
    cfg = load_cfg(a.config)
    d = resolve_run(a.config, a.run)
    meta = json.loads((d / "run.json").read_text())
    return summarize(cfg, d, meta)


def cmd_compare(a) -> int:
    cfg = load_cfg(a.config)
    da, db = resolve_run(a.config, a.before), resolve_run(a.config, a.after)
    ma, mb = json.loads((da / "run.json").read_text()), json.loads((db / "run.json").read_text())
    sa, _ = compute(cfg, load_records(da))
    sb, _ = compute(cfg, load_records(db))
    print(f"{cfg.get('game', '')}: {ma['label']} ({ma['units_done']}단위) → {mb['label']} ({mb['units_done']}단위)")
    if ma["records_sha"] == mb["records_sha"]:
        print("두 실행의 기록이 완전히 같다. 고친 수치가 실행기에 반영되지 않았거나 결과에 영향이 없다.")
        return 0
    fam: dict = {}
    for n in set(sa) & set(sb):
        fam.setdefault(metric_def(cfg, n).get("id", n), []).append(n)
    rows = []
    for mid, names in fam.items():
        zk = NormalDist().inv_cdf(1 - 0.025 / len(names))
        for n in names:
            x, y = sa[n], sb[n]
            if x.se is None or y.se is None:
                continue
            dlt = y.value - x.value
            se = math.hypot(x.se, y.se)
            sig = se > 0 and abs(dlt) > zk * se
            rows.append((n, x, y, dlt, se, sig, abs(dlt) / se if se > 0 else 0.0))
    rows.sort(key=lambda r: (not r[5], -r[6]))
    shown = [r for r in rows if r[5] or a.all or r[0] == metric_def(cfg, r[0]).get("id")]
    out = ["| 지표 | 전 | 후 | 차이 | 차이의 95% 구간 | 판정 |", "|---|---|---|---|---|---|"]
    for n, x, y, dlt, se, sig, _ in shown:
        m = metric_def(cfg, n)
        f = lambda v: fmt(v, x, m)
        sign = "+" if dlt >= 0 else ""
        unit = "p" if x.pct else ""
        out.append(f"| {n} | {f(x.value)} | {f(y.value)} | {sign}{f(dlt)}{unit} | {f(dlt - Z95 * se)}{unit} ~ {f(dlt + Z95 * se)}{unit} | "
                   f"{('▲ 올랐다' if dlt > 0 else '▼ 내렸다') if sig else '표본 오차 안'} |")
    hidden = len(rows) - len(shown)
    text = "\n".join(out)
    print(text)
    if hidden:
        print(f"\n나머지 {hidden}개 지표는 표본 오차 안이다(--all 로 본다).")
    only = sorted((set(sa) ^ set(sb)))
    if only:
        print(f"한쪽에만 있는 지표 {len(only)}개: {', '.join(only[:8])}")
    ja = {r["metric"]: r["verdict"] for r in judge(cfg, sa)}
    jb = {r["metric"]: r["verdict"] for r in judge(cfg, sb)}
    moved = [(k, ja.get(k, "-"), v) for k, v in jb.items() if ja.get(k, "-") != v]
    if moved:
        print("\n목표 판정이 바뀐 것:")
        for k, x, y in sorted(moved):
            print(f"  {k}: {x} → {y}")
    (db / f"compare-{ma['label']}.md").write_text(text + "\n")
    return 0


def cmd_doctor(a) -> int:
    """Is the runner fit to be fanned out? Runs the first shard twice at the same time and compares."""
    cfg = load_cfg(a.config)
    shard = plan(cfg, int(cfg["run"].get("units_per_shard", 10)))[0]
    tmp = Path(tempfile.mkdtemp(prefix="bqa-doctor-"))
    print("같은 조각을 동시에 두 번 돌린다:", cell_name(shard["cell"]) or "-", f"seed={shard['seed']} {shard['units']}단위")
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        r1, r2 = [f.result() for f in [ex.submit(run_shard, cfg, {**shard, "idx": i}, tmp) for i in (0, 1)]]
    problems, ok = [], []
    for r in (r1, r2):
        if r["status"] != "ok":
            problems.append(f"조각이 실패했다: {r['status']} (로그 {tmp}/shard-{r['idx']:04d}.log)")
    if not problems:
        ok.append(f"실행된다: {r1['secs']:.1f}초에 기록 {len(r1['records'])}줄")
        strip = lambda rs: [{k: v for k, v in x.items() if k != "_shard"} for x in rs]
        h1, h2 = records_sha(cfg, strip(r1["records"])), records_sha(cfg, strip(r2["records"]))
        if h1 == h2:
            ok.append(f"같은 시드는 같은 기록을 낸다(지문 {h1})")
        else:
            diff = set()
            for x, y in zip(strip(r1["records"]), strip(r2["records"])):
                diff |= {k for k in set(x) | set(y) if x.get(k) != y.get(k)}
            problems.append("같은 시드인데 기록이 다르다. 달라진 항목: " + (", ".join(sorted(diff)) or "(줄 수가 다르다)") +
                            ". 시간을 재는 값이면 설정의 `volatile` 에 넣고, 아니면 실행기가 시드 밖의 난수나 시계를 쓰는 것이다")
        stats, notes = compute(cfg, r1["records"])
        for n in notes:
            if n["used"] == 0:
                problems.append(f"지표 {n['id']}: 맞는 기록이 한 줄도 없다(where, 항목 이름을 확인)")
            elif n["made"] == 0:
                problems.append(f"지표 {n['id']}: 기록은 있는데 값이 나오지 않는다(분모가 전부 0). 실행기가 이 항목을 실제로 세는지 확인")
        if not cfg.get("metrics"):
            problems.append("지표가 없다: 설정의 `metrics` 를 적는다")
        if not cfg.get("targets"):
            problems.append("목표가 없다: 사용자가 정한 범위를 `targets` 에 적는다(없으면 검사한 것이 없다)")
        if not cfg["run"].get("unit"):
            problems.append("`run.unit` 이 없다: 조각이 도중에 끊겨도 알 수 없다")
        if r1["alarms"]:
            problems.append(f"로그 경보 {len(r1['alarms'])}줄 (예: {r1['alarms'][0]}). 알고 있는 잡음이면 `log_ignore` 에 이유와 함께 적는다")
        if r1["secs"] > 0:
            ok.append(f"한 단위에 약 {r1['secs'] / max(1, shard['units']):.2f}초(둘이 같이 돌 때). 동시 실행 기본값 {default_jobs()}개")
    for line in ok:
        print("  OK  ", line)
    for line in problems:
        print("  문제", line)
    return 1 if problems else 0


TEMPLATE = {
    "game": "<게임 이름>",
    "run": {
        "cmd": ["<실행기>", "--seed={seed}", "--units={units}", "--records"],
        "units": 200, "units_per_shard": 10, "unit_name": "판", "unit": {"k": "round"}, "seed_base": 1, "timeout": 600,
    },
    "cluster": ["round"],
    "min_n": 30,
    "metrics": [
        {"id": "win", "title": "선공 승률", "where": {"k": "round"}, "rate": {"field": "winner", "eq": "first"}},
        {"id": "length", "title": "한 판 길이(초)", "where": {"k": "round"}, "mean": "seconds", "unit": "초", "digits": 1},
    ],
    "targets": [],
    "log_ignore": [],
    "volatile": [],
}


def cmd_init(a) -> int:
    p = Path(a.config)
    if p.exists():
        die(f"{p} 가 이미 있다")
    p.parent.mkdir(parents=True, exist_ok=True)
    t = json.loads(json.dumps(TEMPLATE))
    t["game"] = a.game or t["game"]
    p.write_text(json.dumps(t, ensure_ascii=False, indent=2) + "\n")
    print(f"{p} 를 만들었다. run.cmd 와 metrics 를 게임에 맞게 고치고 `bqa.py doctor` 로 확인한다")
    return 0


# ----------------------------------------------------------------------------- selftest

def cmd_selftest(a) -> int:
    fails = []

    def check(name, cond, detail=""):
        print(("  OK   " if cond else "  FAIL ") + name + (f" ({detail})" if detail else ""))
        if not cond:
            fails.append(name)

    # 1. the interval covers the truth about 95% of the time, even when records inside a cluster move together
    rng = random.Random(7)
    cover = naive_cover = 0
    trials = 400
    for _ in range(trials):
        pairs = {}
        k = n = 0
        for c in range(60):
            p = rng.betavariate(1.5, 3.5)  # each match has its own luck; mean 0.3
            hits = sum(rng.random() < p for _ in range(8))
            pairs[c] = [hits, 8]
            k, n = k + hits, n + 8
        s = ratio_stat(pairs, True)
        cover += s.lo <= 0.3 <= s.hi
        lo, hi = wilson(k, n)
        naive_cover += lo <= 0.3 <= hi
    check("묶음을 고려한 구간이 참값을 덮는 비율 91~99%", 0.91 <= cover / trials <= 0.99, f"{cover / trials:.1%}")
    check("기록을 독립으로 세면 구간이 너무 좁다(대조)", naive_cover / trials < 0.88, f"{naive_cover / trials:.1%}")

    # 2. end to end with the toy runner
    here = Path(__file__).resolve().parent.parent
    toy = here / "examples" / "toy_game.py"
    tmp = Path(tempfile.mkdtemp(prefix="bqa-selftest-"))

    def cfg_with(extra_args, targets):
        cfg = {"game": "toy", "run": {"cmd": [sys.executable, str(toy), "--seed={seed}", "--rounds={units}", "--map={map}"] + extra_args,
                                      "units_per_shard": 20, "unit": {"k": "round"}, "matrix": {"map": ["plaza", "alley"]}, "timeout": 60},
               "cluster": ["round"], "min_n": 30,
               "metrics": [{"id": "win", "where": {"k": "round"}, "rate": {"field": "winner", "eq": "seeker"}},
                           {"id": "map.win", "where": {"k": "round"}, "by": "map", "rate": {"field": "winner", "eq": "seeker"}},
                           {"id": "catches", "where": {"k": "round"}, "mean": "catches"},
                           {"id": "item.pick", "where": {"k": "round"}, "share": "items"}],
               "targets": targets}
        p = tmp / f"qa-{len(list(tmp.glob('qa-*.json')))}.json"
        p.write_text(json.dumps(cfg))
        return str(p)

    def run(cfgp, label, jobs, units=200):
        ns = argparse.Namespace(config=cfgp, units=units, jobs=jobs, label=label, quiet=True)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cmd_run(ns)
        return code, json.loads((qa_dir(cfgp) / label / "run.json").read_text()), buf.getvalue()

    base = cfg_with([], [{"metric": "win", "min": 0.4, "max": 0.6, "why": "t"}])
    c1, m1, _ = run(base, "j1", 1)
    c4, m4, _ = run(base, "j4", 4)
    check("동시 실행 수가 달라도 기록이 같다", m1["records_sha"] == m4["records_sha"], m1["records_sha"])
    check("목표 안이면 종료 코드 0", c1 == 0 and c4 == 0)
    check("400판을 다 모았다", m4["units_done"] == 400 and m4["records"] == 400, f"{m4['units_done']}판")
    tight = cfg_with([], [{"metric": "win", "min": 0.7, "max": 0.8, "why": "t"}])
    c, _, out = run(tight, "tight", 4)
    check("목표 밖이면 FAIL 과 종료 코드 1", c == 1 and "FAIL win" in out)
    crash = cfg_with(["--crash-seed=3"], [{"metric": "win", "min": 0.4, "max": 0.6, "why": "t"}])
    c, m, out = run(crash, "crash", 4)
    check("죽은 조각을 실패로 알린다", c == 1 and sum(s["status"] != "ok" for s in m["shards"]) == 2 and "실패한 조각" in out)
    cut = cfg_with(["--stop-early-seed=2"], [{"metric": "win", "min": 0.4, "max": 0.6, "why": "t"}])
    c, m, _ = run(cut, "cut", 4)
    check("도중에 끊긴 조각을 실패로 알린다", c == 1 and any("덜 끝남" in s["status"] for s in m["shards"]))
    few = cfg_with([], [{"metric": "win", "min": 0.9, "why": "t"}])
    c, _, out = run(few, "few", 4, units=10)
    check("표본이 모자라면 판정하지 않는다", c == 0 and "표본 부족" in out)
    none = cfg_with([], [{"metric": "nope", "min": 0, "why": "t"}])
    c, _, out = run(none, "none", 4, units=40)
    check("없는 지표를 겨눈 목표는 FAIL", c == 1 and "측정값 없음" in out)
    # 3. compare: a real change is flagged, an unchanged metric is not
    c, _, _ = run(base, "before", 4, units=600)
    biased = cfg_with(["--bias=0.15"], [{"metric": "win", "min": 0.4, "max": 0.6, "why": "t"}])
    run(biased, "after", 4, units=600)
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_compare(argparse.Namespace(config=biased, before="before", after="after", all=True))
    out = buf.getvalue()
    win_line = next((l for l in out.splitlines() if l.startswith("| win ")), "")
    catch_line = next((l for l in out.splitlines() if l.startswith("| catches ")), "")
    check("바뀐 지표를 올랐다고 알린다", "▲" in win_line, win_line.strip())
    check("안 바뀐 지표는 표본 오차 안", "표본 오차 안" in catch_line, catch_line.strip())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_compare(argparse.Namespace(config=base, before="j1", after="j4", all=False))
    check("같은 기록이면 같다고 말한다", "완전히 같다" in buf.getvalue())
    noisy = cfg_with(["--clock"], [{"metric": "win", "min": 0.4, "max": 0.6, "why": "t"}])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cmd_doctor(argparse.Namespace(config=noisy))
    check("시계에 기대는 실행기를 doctor 가 잡는다", code == 1 and "기록이 다르다" in buf.getvalue())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cmd_doctor(argparse.Namespace(config=base))
    check("멀쩡한 실행기는 doctor 통과", code == 0, buf.getvalue().strip().splitlines()[-1] if code else "")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'전부 통과' if not fails else f'실패 {len(fails)}개: ' + ', '.join(fails)}")
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="게임의 헤드리스 밸런스 실행기를 병렬로 돌리고, 기록을 합쳐 목표에 대어 본다")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--config", default="balance/qa.json", help="설정 파일 (기본 balance/qa.json)")
        return p

    p = common(sub.add_parser("init", help="설정 틀을 만든다"))
    p.add_argument("--game")
    p.set_defaults(fn=cmd_init)
    p = common(sub.add_parser("doctor", help="실행기가 병렬로 돌려도 되는지 확인한다"))
    p.set_defaults(fn=cmd_doctor)
    p = common(sub.add_parser("run", help="병렬로 돌리고 보고서를 쓴다"))
    p.add_argument("--units", type=int, help="칸마다 돌릴 단위 수 (기본 run.units)")
    p.add_argument("--jobs", type=int, help="동시에 띄울 프로세스 수")
    p.add_argument("--label", help="이 실행의 이름 (기본 시각). 같은 이름은 덮어쓴다")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_run)
    p = common(sub.add_parser("report", help="저장된 기록으로 보고서를 다시 쓴다(지표나 목표를 고친 뒤)"))
    p.add_argument("--run", help="실행 이름 (기본 마지막 실행)")
    p.set_defaults(fn=cmd_report)
    p = common(sub.add_parser("compare", help="두 실행을 비교한다(수치를 고치기 전과 후)"))
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--all", action="store_true", help="표본 오차 안의 지표도 전부 보인다")
    p.set_defaults(fn=cmd_compare)
    p = sub.add_parser("selftest", help="장난감 실행기로 이 도구 자체를 확인한다")
    p.set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
