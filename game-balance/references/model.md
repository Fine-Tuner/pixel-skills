# 모델: 시뮬레이터가 계산하는 방식

게임 코드는 아래 식을 그대로 써야 한다. 식이 다르면 검사는 다른 게임을 잰 것이 된다. 식을 바꿔야 하면 `scripts/bal.py`의 해당 함수도 같이 바꾸거나, 게임이 직접 잰 값을 `--measured`로 넣는다.

## 계산식

| 무엇 | 식 | 함수 |
|---|---|---|
| 한 번의 피해 | `max(1, 무기 피해 × (치명타면 crit_mult) − 적 armor)` | `fight` |
| 무기 피해(성장 반영) | `(damage + 더하기 업그레이드) × 곱하기 업그레이드 × (1 + damage_mult × (레벨 − 1))` | `Build.weapon` |
| 공격 간격 | `cooldown ÷ uptime` (봇만. 게임에서는 `cooldown`) | `fight` |
| 플레이어가 받는 피해 | `max(1, 적 damage − defense)`. 적 `damage`가 0이면 0 | `fight` |
| 최대 체력 | `(hp + per_level.hp × (레벨 − 1) + 더하기) × 곱하기` | `Build.player` |
| 다음 레벨까지 경험치 | `floor(base_xp × growth^(레벨 − 1))`, `max` 레벨에서 멈춤 | `xp_need` |
| 업그레이드 가격(n단계 → n+1) | `floor(base_cost × cost_growth^n)` | `upgrade_cost` |
| 처치 보상 | `gold`의 `[최소, 최대]`에서 고른 정수 × `gold_gain` | `fight` |
| 스테이지 보상 | 클리어하면 `clear_gold × gold_gain`. 죽으면 그 시도에서 주운 돈의 `keep_on_death`배 | `play_run` |

업그레이드의 `stat`은 `player.hp`, `player.defense`, `weapon.damage`, `weapon.cooldown`, `weapon.crit_chance`, `economy.gold_gain` 중 하나다. `weapon.*`은 모든 무기에 적용된다.

## 전투의 진행

- 스테이지는 웨이브의 목록이다. 한 웨이브의 묶음들은 동시에 시작하고, 묶음 안에서는 `every`초마다 하나씩 나온다. 웨이브를 다 잡으면 `wave_gap`초(기본 1) 뒤에 다음 웨이브가 시작한다.
- 적은 나온 뒤 `approach`초가 지나면 붙고, 그 뒤 `attack_interval`초마다 때린다(첫 공격은 붙고 나서 `attack_interval`초 뒤).
- 플레이어는 쿨다운이 돌 때마다 때린다. `melee` 무기는 붙은 적만, `ranged` 무기는 나온 적이면 때린다. 먼저 나온 적부터 `targets`마리까지 맞는다.
- 같은 시각의 사건은 스폰, 플레이어의 공격, 적의 공격(나온 순서) 순으로 처리한다.
- 체력은 한 스테이지 안에서 웨이브를 넘어 이어진다. 스테이지 사이에는 `heal_between_stages`만큼(최대 체력의 비율) 회복한다. 1이면 매번 가득 찬다.
- 죽으면 `sim.on_death`에 따른다. `retry`: 경험치와 주운 돈(`keep_on_death`배)을 갖고 가득 찬 체력으로 같은 스테이지를 다시 한다. `max_attempts`번 실패하면 그 판은 거기서 멈춘다(`stuck_rate`). `end`: 그 판이 끝난다.
- 한 시도가 600초를 넘으면 진 것으로 치고 `capped`로 표시한다.

## 봇(플레이어 모델)

프로필은 네 숫자다. 이것은 **가정**이다.

| 키 | 뜻 |
|---|---|
| `accuracy` | 공격이 맞는 비율 |
| `dodge` | 적의 공격을 피하는 비율 |
| `uptime` | 공격을 유지하는 시간의 비율(이동, 재정비를 뺀 것) |
| `swing` | 시도마다의 컨디션. 시도 시작에 −swing~+swing에서 하나를 뽑아 `accuracy`와 `dodge`에 `1 + 값`을 곱한다 |

- **무기 선택.** 가진 무기마다 그 스테이지를 12번 미리 해 보고(무기마다 같은 운), 가장 많이 살아남는 것, 다음으로 체력이 많이 남는 것(10% 단위), 다음으로 빠른 것을 든다. DPS 표를 읽는 것이 아니라 해 보고 고르는 사람이다. 프로필에 `"weapon": "sword"`를 주면 그 무기만 쓴다.
- **구매.** 매 시도 전에 상점에 들른다. `buy_order`가 있으면 목록의 다음 항목을 살 돈이 모일 때까지 기다렸다 사고, 목록이 끝나면 살 수 있는 가장 싼 것을 산다. `buy_order`가 없으면 늘 가장 싼 것부터 산다. 프로필에 따로 `buy_order`를 줄 수 있다.
- 봇은 잊지 않고, 지루해하지 않고, 화면을 잘못 읽지 않는다. 이동과 위치 선정은 `uptime`과 `dodge` 안에 뭉뚱그려져 있다.

## 정확 계산과 시뮬레이션

- `ttk`는 시뮬레이션이 아니라 정확한 기댓값이다. 남은 체력 `h`에서의 기대 공격 수는 `E(h) = (1 + a(1−c)·E(h−d) + a·c·E(h−d_crit)) / a` (`a` 명중, `c` 치명타 확률)이고, `ttk = E(hp) × cooldown ÷ uptime`. 공격 수가 400을 넘으면 평균 피해로 나눈 근사를 쓴다.
- `ttk`는 "그 적 하나에 쓰는 시간"이다(첫 공격부터 처치까지가 아니라 공격 수 × 간격). 한 대에 잡는 적의 `ttk`는 0이 아니라 공격 간격 하나다.
- 스테이지, 경제, 쓰임새 지표는 `runs`번의 판을 프로필마다 돌려 잰다. 비율에는 Wilson 95% 구간, 평균에는 정규 근사 95% 구간이 붙는다. 비율의 오차는 대략 ±1/√runs다(300판이면 ±6%p, 1000판이면 ±3%p).
- `selftest`는 치명타와 빗나감이 있는 1:1 전투 4,000판의 구간이 정확값을 포함하는지 확인한다.

## 난수

- 모든 난수는 `stream(키...)`에서 나온다. 키의 SHA-256으로 시드를 만들기 때문에 실행 순서와 무관하다.
- 스테이지 시도 하나의 스트림은 `(seed, 판 번호, 스테이지 id, 시도 번호)`다. 3스테이지의 수치를 바꿔도 4스테이지의 운은 그대로다.
- 모든 프로필과 모든 `whatif`가 같은 스트림을 쓴다(공통 난수). 전후의 차이는 운이 아니라 바꾼 수치에서 온다.
- `matchup` 지표는 그 판의 능력치와 같은 스트림에서 무기만 바꿔 다시 싸운 결과다.
- 같은 파일, 같은 `seed`, 같은 `runs`면 결과가 글자 하나까지 같다(Python의 `random.Random`과 `hashlib`만 쓴다).

## 지표 전체

프로필이 없는 지표(프로필 `-`): `dps.<무기>`, `hits.<무기>.<적>`, `cost.<항목>`, `economy.cost_total`, `stage.<id>.enemy_hp`, `stage.<id>.enemy_count`.

프로필마다: `ttk.<무기>.<적>`, `ttd.<적>`, `stage.<id>.death_rate`, `.reach_rate`, `.stuck_rate`, `.attempts`, `.clear_time`, `.hp_left`, `level.<id>`, `economy.wallet.<id>`, `economy.income.<id>`, `economy.earned.<id>`, `economy.earned_total`, `economy.spent_total`, `economy.unspent_share`, `economy.owned.<항목>.rate`, `economy.owned.<항목>.stage`, `economy.maxed.<업그레이드>.rate`, `usage.<무기>`, `run.clear_rate`, `run.deaths`, `run.time`, `run.capped_rate`.

기준 프로필(`sim.focus`)만: `matchup.<id>.<무기>.death_rate`, `matchup.<id>.<무기>.clear_time`.

모든 값은 `balance/report/report.json`의 `metrics`에 있다.

## 게임이 직접 잰 값 (`--measured`)

```json
{
  "source": "balance/sim.mjs, seed 1, 200판",
  "metrics": {
    "typical": {
      "stage.1.death_rate": {"value": 0.10, "n": 200},
      "stage.1.clear_time": {"value": 31.2, "sd": 4.1, "n": 180},
      "run.time": 312,
      "wave.12.leak_rate": {"value": 0.3, "n": 200}
    },
    "-": {"tower.cannon.cost_per_dps": 4.2}
  }
}
```

- `lo`와 `hi`가 있으면 그 구간을 그대로 쓴다(balance-qa가 쓰는 `measured.json`이 이 경우다. 경기 단위로 묶어 센 구간이라 다시 계산하지 않는다).
- 그렇지 않고 이름이 `_rate`로 끝나고 `n`이 있으면 비율로 보고 Wilson 구간을 붙인다. `sd`와 `n`이 있으면 평균의 구간을 붙인다. 숫자만 주면 구간 없이 쓴다.
- 내장 지표와 같은 이름이면 대신한다. 새 이름을 써도 된다(`wave.12.leak_rate`). `targets`에서 그 이름으로 목표를 건다.
- 게임의 규칙 코드로 많이 돌려 이 파일을 만드는 일은 balance-qa가 맡는다(`bqa.py run`이 `balance/qa/<이름>/measured.json`을 쓴다. 프로필 하나만 담으므로 서툰/잘하는 프로필은 `qa.json`의 `profile`을 바꿔 따로 돌린다). 게임 안 봇이 직접 집계해 손으로 쓰는 경우(lampwick의 `tools/bot.js`)도 이 형식을 따른다.
- 보고서에 어느 값이 게임에서 왔는지 표시된다.

## 이 모델이 재지 않는 것

- 이동, 지형, 탄막 패턴, 사거리의 실제 거리(`reach`는 두 가지뿐이다).
- 적의 특수 행동(돌진, 분열, 페이즈), 상태 이상, 무기 조합의 시너지.
- 랜덤 보상 선택지(로그라이트의 3택 1)와 빌드 다양성.
- 가챠, 강화 확률, 리텐션, 과금.
- 사람의 학습(같은 스테이지를 반복하면 잘해지는 것). 재시도에서 나아지는 것은 경험치와 돈뿐이다.

필요하면 게임 자신의 코드로 재서 `--measured`로 넣는다.
