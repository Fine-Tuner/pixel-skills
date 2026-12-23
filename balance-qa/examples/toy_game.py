#!/usr/bin/env python3
"""A toy "game runner" that follows the balance-qa contract. Used by `bqa.py selftest` and as a model for real runners.

  python3 toy_game.py --seed=3 --rounds=20 --map=plaza

One independent round per seed*1000+i, one `@bqa {json}` line per round, same seed → same lines.
"""
import argparse
import json
import random
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, required=True)
ap.add_argument("--rounds", type=int, default=10)
ap.add_argument("--map", default="plaza")
ap.add_argument("--bias", type=float, default=0.0, help="술래 승률을 이만큼 올린다(수치를 고친 척)")
ap.add_argument("--crash-seed", type=int, help="이 시드에서 죽는다")
ap.add_argument("--stop-early-seed", type=int, help="이 시드에서 절반만 돌고 정상 종료한다")
ap.add_argument("--clock", action="store_true", help="시계를 기록에 섞는다(재현되지 않는 실행기)")
a = ap.parse_args()

print("toy game starting")
if a.crash_seed == a.seed:
    print("SCRIPT ERROR: boom")
    sys.exit(3)
rounds = a.rounds // 2 if a.stop_early_seed == a.seed else a.rounds
edge = {"plaza": 0.03, "alley": -0.03}.get(a.map, 0.0)
for i in range(rounds):
    rng = random.Random(f"{a.map}:{a.seed * 1000 + i}")
    won = rng.random() < 0.5 + edge + a.bias
    catches = random.Random(f"c:{a.map}:{a.seed * 1000 + i}").randint(0, 3)  # its own stream: --bias does not touch it
    items = [x for x in ("lamp", "drum", "mask") if rng.random() < 0.4]
    rec = {"k": "round", "round": a.seed * 1000 + i, "winner": "seeker" if won else "hiders", "catches": catches, "items": items}
    if a.clock:
        rec["jitter"] = time.perf_counter_ns() % 1000
    print("@bqa " + json.dumps(rec))
print("done")
