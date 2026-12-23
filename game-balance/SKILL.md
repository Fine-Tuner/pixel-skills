---
name: game-balance
description: 2D 게임의 밸런스 책임자. 게임마다 수치 파일 하나(balance/balance.json: 플레이어, 무기, 적, 스테이지, 경제, 플레이어 프로필, 목표 지표)를 정하고, 시드를 고정한 시뮬레이터로 목표 지표(적 처치 시간 TTK, 스테이지별 사망률과 난이도 곡선, 재화 수급과 구매 시점, 무기별 쓰임)를 재서 어긋나면 실패로 알린다. 게임 코드는 그 파일만 읽게 하고, 코드에 직접 적힌 수치를 찾아낸다. 게임을 새로 만들며 체력, 피해, 쿨다운, 적 수, 가격, 보상을 정할 때, "너무 쉽다/어렵다", "이 무기만 쓴다", "돈이 남는다/모자란다"는 말이 나올 때, 수치 후보를 같은 시드로 전후 비교할 때 쓴다. Use when designing or tuning any game numbers: damage, HP, cooldowns, DPS, time to kill, enemy waves, difficulty curve, drop rates, prices, upgrade costs, economy, progression. 이미 돌아가는 게임을 게임 자신의 코드와 봇으로 수백 판 돌려 승률을 재고 판정하거나 고친 뒤 효과를 확인하는 일은 balance-qa 가, 그림 규격은 pixel-director, 이펙트는 pixelfx 가 맡는다.
---

# game-balance

밸런스가 시킬 때마다 달라지는 이유는 수치가 코드 곳곳에 흩어져 있고, "적당히 어렵게" 같은 말로만 정해져서다. 이 스킬은 세 가지로 고정한다.

1. **수치는 파일 하나다.** 게임마다 `balance/balance.json`. 체력, 피해, 쿨다운, 적 구성, 가격, 보상이 전부 여기 있고, 게임 코드는 이 파일을 읽어 쓴다. 코드에 숫자를 적지 않는다.
2. **의도는 목표 지표로 적는다.** "잡몹은 두세 번에 잡힌다"는 `ttk.sword.slime` 0.8~1.6초, "보스는 두세 번 만에 깬다"는 `stage.5.death_rate` 0.25~0.6. 목표마다 이유(`why`)를 붙인다.
3. **재고 나서 말한다.** `check`가 정확 계산과 시드 고정 시뮬레이션으로 모든 목표를 재고, 어긋나면 종료 코드 1로 끝난다. 수치를 고칠 때는 같은 시드로 전후를 비교한다. 감으로 "이 정도면 될 것"이라고 말하지 않는다.

`$S`는 이 스킬 폴더의 절대 경로다. 명령은 게임 프로젝트 루트에서 실행한다. Python 3.9+만 있으면 된다(추가 패키지 없음).

## 누가 무엇을 맡나

| 필요한 것 | 맡는 곳 |
|---|---|
| 체력, 피해, 쿨다운, 적 구성, 난이도 곡선, 가격과 보상 | **이 스킬** |
| 돌아가는 게임을 게임 자신의 코드와 봇으로 병렬로 많이 돌려 재기, 실행기 만들기, 실제 게임에서의 수정 전후 비교 | **balance-qa** (`balance/qa.json`. 그 결과를 `check --measured`로 받는다) |
| 시간에 따라 수입이 흐르는 게임(방치형, 경영, 업그레이드 트리)의 진행 리듬: 다음 구매까지의 공백, 가격 사다리의 점프, 체감 안 되는 업그레이드 | **progression-pacing** (`balance/pacing.json`) |
| 캐릭터, 소품, 아이콘의 규격과 검수, 모션 프레임 수 | **pixel-director** (`art/art-bible.json`) |
| 타격, 폭발 같은 이펙트와 타격감(멈춤, 흔들림) | **pixelfx** |
| 그림과 소리의 생성 | asset-gen |
| 엔진 선택과 빌드 | engine-guide |

## 순서

1. **파일.** `balance/balance.json`이 있으면 읽고 그대로 따른다. 없으면 만든다(아래). 이미 있는 수치는 `check`가 실패했거나 사용자가 바꾸자고 할 때만 바꾼다.
2. **목표.** 사용자의 말을 `targets`로 옮긴다. 정해지지 않은 것만 묻는다: 한 판의 길이, 죽으면 재시도인지 끝인지, 보통 사람이 보스에서 몇 번 죽기를 바라는지. 나머지는 기본값을 제안하고 진행한다.
3. **검사.** `check`를 돌리고 `balance/report/report.md`를 읽는다. FAIL이 하나라도 있으면 게임에 넣지 않는다.
4. **고치기.** `whatif`로 후보를 같은 시드에서 비교하고, 한 숫자로 한 지표를 맞출 때는 `solve`를 쓴다. 정한 값을 파일에 적고 다시 `check`.
5. **게임에 연결.** 게임 코드가 파일을 읽게 하고(아래 "게임 코드의 규칙") `guard`로 확인한다.
6. **보고.** 결과, 남은 WARN, 가정, 재지 못한 것을 그대로 전한다.

## 파일 만들기

```bash
python3 "$S/scripts/bal.py" init --game "<이름>"
```

무기 3종, 적 4종, 스테이지 5개에 목표 17개가 든 동작하는 예시가 생긴다(`examples/balance.example.json`과 같다). 이것을 게임에 맞게 고친다. 구역은 이렇다.

| 구역 | 내용 |
|---|---|
| `player` | `hp`, `defense`, `heal_between_stages`(1이면 스테이지마다 완전 회복), `level`(필요 경험치와 레벨당 성장) |
| `weapons` | `damage`, `cooldown`(초), `crit_chance`, `crit_mult`, `targets`(한 번에 맞는 수), `reach`(`melee`는 적이 붙어야 때리고 `ranged`는 나오자마자 때린다), `cost`(0이면 시작 무기), `unlock_stage` |
| `enemies` | `hp`, `armor`, `damage`, `attack_interval`, `approach`(나와서 때리기까지 걸리는 초), `gold`(`[최소, 최대]`), `xp` |
| `stages` | `id`, `clear_gold`, `waves`: 웨이브의 목록이고 한 웨이브는 `{enemy, count, every}` 묶음의 목록. 묶음들은 같이 나오고, 웨이브는 앞 웨이브를 다 잡으면 시작한다 |
| `economy` | `start`, `keep_on_death`, `upgrades`(`stat`, `op`, `value`, `base_cost`, `cost_growth`, `max_level`), `buy_order`(봇이 사는 순서) |
| `profiles` | 플레이어 모델: `accuracy`(명중), `dodge`(회피), `uptime`(공격을 유지하는 비율), `swing`(판마다 컨디션 편차) |
| `sim` | `seed`, `runs`, `on_death`(`retry`: 같은 스테이지 재시도, `end`: 한 판 끝), `max_attempts`, `focus`(기준 프로필) |
| `targets` | 목표 지표 |
| `allow` | 일부러 둔 것: `{"check": "one_shot", "id": "golem", "why": "..."}` |

게임에만 필요한 값(이동 속도, 넉백, 점프 높이)도 이 파일에 둔다. 시뮬레이터가 읽지 않는 키는 보고서에 "검사받지 않는 값"으로 나온다. 계산식과 봇의 행동은 `references/model.md`에 있다.

## 목표 쓰기

```json
{"metric": "ttk.sword.slime", "min": 0.8, "max": 1.6, "why": "잡몹은 두세 번 휘두르면 잡힌다"}
{"metric": "stage.*.death_rate", "shape": "rise", "max_step": 0.35, "dip": 0.05, "why": "뒤로 갈수록 오르되 벽이 되지 않는다"}
{"metric": "stage.*.clear_time", "max_ratio": 2.0, "why": "스테이지 길이가 고르다"}
{"metric": "run.deaths", "strong": "expert", "weak": "careless", "min_gap": 2, "why": "실력이 결과를 바꾼다"}
```

| 키 | 뜻 |
|---|---|
| `metric` | 지표 이름. `*`는 한 마디를 대신한다(`stage.*.death_rate`는 모든 스테이지) |
| `profile` | 누구의 숫자인지. 없으면 `sim.focus`(보통 `typical`). `"*"`는 모든 프로필 |
| `min`, `max` | 허용 범위. `*`가 있으면 맞는 지표마다 따로 검사 |
| `shape` | `rise`/`fall`: 스테이지 순서대로 한 방향이어야 한다. `dip`만큼의 역행은 봐주고, `breathers`에 적은 스테이지는 쉬어 가는 곳으로 본다 |
| `max_step` | 이웃한 두 값의 차가 이보다 크면 벽 |
| `max_ratio` | 맞는 지표들의 최대/최소 비 |
| `strong`, `weak`, `min_gap`, `max_gap` | 두 프로필의 차. 너무 작으면 운이 지배하고, 너무 크면 초보가 못 넘는다 |
| `why` | 이 목표의 이유. 실패 메시지에 같이 나온다. 꼭 쓴다 |

지표 이름:

| 지표 | 뜻 | 재는 법 |
|---|---|---|
| `dps.<무기>`, `hits.<무기>.<적>`, `cost.<항목>` | 단일 대상 DPS, 치명타 없이 맞혀야 하는 횟수, 가격 합 | 정확 |
| `ttk.<무기>.<적>` | 적 하나에 쓰는 시간(초) = 기대 공격 수 × 공격 간격. 명중, 치명타, 방어 포함 | 정확 |
| `ttd.<적>` | 그 적 하나에게 기본 체력이 다 깎이는 시간 | 정확 |
| `stage.<id>.death_rate` | 첫 시도에서 죽는 비율 | 시뮬레이션 |
| `stage.<id>.clear_time`, `.hp_left`, `.attempts`, `.reach_rate`, `.stuck_rate` | 클리어 시간, 남은 체력 비율, 시도 수, 도달 비율, 포기 비율 | 시뮬레이션 |
| `run.clear_rate`, `run.deaths`, `run.time` | 끝까지 깬 비율, 총 사망, 총 플레이 시간(초) | 시뮬레이션 |
| `economy.owned.<항목>.stage`, `.rate` | 처음 산 스테이지(평균), 끝까지 산 비율 | 시뮬레이션 |
| `economy.unspent_share` | 마지막 상점에서 못 쓰고 남은 돈 / 그때까지 번 돈 | 시뮬레이션 |
| `economy.wallet.<id>`, `economy.income.<id>`, `level.<id>` | 스테이지에 들어갈 때 지갑과 레벨, 그 스테이지에서 번 돈 | 시뮬레이션 |
| `usage.<무기>` | 전체 시도 중 그 무기를 든 비율 | 시뮬레이션 |
| `matchup.<id>.<무기>.death_rate`, `.clear_time` | 같은 능력치, 같은 운에서 무기만 바꿨을 때 | 시뮬레이션 |

목표는 범위로 쓴다. 한 값에 딱 맞추려 하지 않는다. 사용자가 느낌으로 말하면("보스가 너무 쉽다") 먼저 지금 숫자를 보여 주고 원하는 범위를 정한다.

## check 읽기

```bash
python3 "$S/scripts/bal.py" check
```

| 보이는 것 | 뜻과 할 일 |
|---|---|
| `PASS` | 목표 안이다 |
| `FAIL` | 목표 밖이다. 종료 코드 1. 수치를 고치거나, 목표가 틀렸으면 사용자와 목표를 고친다 |
| `WARN`과 "표본 오차 안" | 목표 밖인데 95% 구간이 목표에 걸친다. `--runs 1000`으로 다시 잰다 |
| `측정값 없음` | 그 이름의 지표가 없거나 한 번도 일어나지 않았다(아무도 못 산 무기). 통과가 아니다 |
| 종료 코드 2 | 파일이 잘못됐다(없는 적, 0 이하 쿨다운). 메시지대로 고친다 |

목표와 상관없이 항상 하는 점검:

| 점검 | 잡아내는 것 |
|---|---|
| `no_targets` | 목표가 없다. 검사한 것이 없으니 통과가 아니다 |
| `unkillable` | 방어가 무기 피해 이상이라 사실상 못 잡는 적 |
| `one_shot` | 한 대에 기본 체력이 다 나가는 적 |
| `skill_sanity` | 더 잘하는 프로필이 더 많이 죽는다(수치나 모델이 이상함) |
| `no_tension`, `wall` | 아무도 안 죽는다 / 절반이 마지막 스테이지에 못 닿는다 |
| `no_sink`, `never_bought` | 다 사고도 돈이 남는다 / 아무도 못 사는 가격 |
| `dominant_weapon`, `dead_weapon` | 가장 싼데 어디서나 최선인 무기 / 돈을 내는데 어디서도 쓸모없는 무기 |
| `unused_enemy`, `capped` | 어디에도 안 나오는 적 / 600초 안에 안 끝나는 전투 |
| `anim_cooldown` | `art/art-bible.json`이 있을 때: 공격 모션보다 짧은 쿨다운 |

일부러 그런 것이면 파일의 `allow`에 이유와 함께 적는다. 말로만 넘기지 않는다.

## 고치기

```bash
python3 "$S/scripts/bal.py" whatif --set 'enemies.golem.hp=*1.2' --set weapons.bow.damage=18
python3 "$S/scripts/bal.py" solve --param enemies.golem.damage --metric stage.5.death_rate --target 0.4 --int
```

- `whatif`는 파일을 바꾸지 않는다. 같은 시드, 같은 운에서 전후를 나란히 보여 주고 무엇이 새로 깨지는지 알려 준다. `*1.2`는 곱하기, `+5`는 더하기다. `*`가 든 인자는 따옴표로 감싼다.
- `solve`는 한 숫자를 움직여 한 지표를 목표값에 맞춘다. 닿을 수 없으면 범위를 말해 준다. 나온 값을 넣은 뒤 반드시 `check`로 다른 목표를 본다.
- 한 번에 한 가지를 바꾼다. 문제 하나에 후보를 둘 이상 재 보고(숫자를 바꾸는 것, 구성을 바꾸는 것) 표로 비교한다. 당연해 보이는 수정이 듣지 않는 경우가 많다.
- 고친 값은 파일에 적는다. 왜 바꿨는지는 커밋 메시지나 `notes`에 한 줄 남긴다.
- 목표를 통과시키려고 목표를 느슨하게 고치지 않는다. 목표를 바꾸는 것은 사용자의 결정이다.

## 게임 코드의 규칙

1. **한 군데서 읽는다.** `src/balance.js`(또는 `balance.gd`) 하나가 파일을 읽고, 나머지 코드는 거기서 값을 받는다.

   ```js
   import balance from '../balance/balance.json';           // Vite, webpack
   const balance = await (await fetch('balance/balance.json')).json();   // 번들러 없는 웹
   this.load.json('balance', 'balance/balance.json');       // Phaser: this.cache.json.get('balance')
   ```
   ```gdscript
   var balance = JSON.parse_string(FileAccess.get_file_as_string("res://balance/balance.json"))
   ```
2. **코드에 수치를 적지 않는다.** `this.hp = 100`이 아니라 `this.hp = balance.player.hp`. 적과 무기는 id로 찾아 만든다.
3. **계산식을 모델과 같게 쓴다.** 피해는 `max(1, 피해 × (치명타면 crit_mult) − armor)`, 업그레이드 가격은 `floor(base_cost × cost_growth^단계)`. 전체 식은 `references/model.md`. 식을 다르게 쓰면 검사는 다른 게임을 잰 것이 된다.
4. **빌드에 파일을 넣는다.** `balance/balance.json`은 배포에 포함하고 `balance/report/`는 뺀다.
5. **확인한다.**

   ```bash
   python3 "$S/scripts/bal.py" guard --src src
   ```
   소스가 파일을 읽는지, 코드에 직접 적힌 수치로 보이는 줄(`damage = 12`, `maxHp: 120`)이 있는지, 마지막 `check`가 지금 파일로 한 것인지 본다. 밸런스와 무관한 줄은 끝에 `balance-ok` 주석을 단다.

## 실제 게임에서 재 보고 알게 된 것

횡스크롤 액션 게임 하나(`~/Documents/lampwick`)를 만들며 내장 모델과 게임 안 봇 측정을 나란히 놓았다.

- **피하는 동안 못 때리는 싸움은 내장 모델이 낙관적이다.** 예고 동작이 길고 범위 공격을 하는 보스에서, 모델은 첫 시도 사망 42%, 클리어 99%로 봤는데 게임 안에서는 사망 99%, 클리어 9%였다. 물러났다 다시 붙는 시간만큼 실제 공격 시간이 줄어든다. 보스가 있으면 플레이 가능한 빌드에서 반드시 잰다.
- **수치 후보는 게임 안에서 바꿔 가며 재고, 고른 값만 파일에 적는다.** 게임에 봇을 붙이는 법은 balance-qa의 "실행기 만들기"에 있다.
- **밸런스 파일은 캐시 없이 읽는다.** 브라우저가 예전 `balance.json`을 캐시해 새로 넣은 키가 비었고, `undefined`가 `NaN`이 되어 보스가 멈추고 체력이 깨졌다. 게임은 죽지 않아서 측정값만 조용히 틀렸다. `fetch(src, { cache: "no-store" })`로 읽고, 코드가 읽는 키가 숫자인지 로딩 때 검사해 없으면 멈춘다.
- **짧은 게임에는 사망 수의 차를 목표로 쓰지 않는다.** 1분짜리 게임은 평균 사망이 1 미만이라 "실력 차가 사망 1 이상"은 닿을 수 없다. 보스 첫 시도 사망률의 차 같은 것으로 쓴다.

## 내장 모델이 맞지 않는 게임

내장 시뮬레이터는 **한 캐릭터가 스테이지의 웨이브를 무기로 잡는 게임**(액션, 횡스크롤 전투, 탑다운 슈터, 뱀서류, 단순 RPG)을 잰다. 타워 디펜스, 퍼즐, 카드, 턴제, 방치형처럼 규칙이 다르면 내장 결과를 믿지 않는다. 그때는 게임 자신의 규칙 코드로 잰다.

1. 게임의 규칙 코드로 수백 판 돌리는 일은 **balance-qa**로 한다(헤드리스 실행기, 병렬, 묶음 단위 오차). 규칙을 다시 구현하지 않는다. 다시 구현한 시뮬레이터는 게임이 아니라 내 해석을 잰다.
2. balance-qa의 `run`이 `balance/qa/<이름>/measured.json`을 쓴다. 게임 안 봇이 직접 집계한다면 같은 형식(`references/model.md`의 `--measured`)으로 손수 쓴다.
3. `check --measured <그 파일>`로 같은 목표에 댄다. 같은 이름은 게임의 값이 내장 값을 대신하고, 파일의 `sim.builtin`을 `false`로 두면 내장 스테이지 시뮬레이션을 끈다.

내장 모델이 맞는 게임에서도, 플레이 가능한 빌드가 생기면 몇 스테이지를 실제로 재서 내장 값과 나란히 놓는다. 차이가 크면 `profiles`를 고친다.

## 그림, 이펙트와 맞추기

- 무기의 `cooldown`은 공격 모션 길이(`art-bible.json`의 `attack.frames ÷ fps`)보다 짧지 않게 한다. `check`가 바이블이 있으면 비교한다.
- 피해가 들어가는 순간은 모션의 `hit_frame`이고, pixelfx 이펙트의 `freeze`만큼 멈춘다. 멈춤이 길면 실제 공격 간격이 늘어나니 `cooldown`에 포함해 생각한다.
- 적의 `approach`와 공격 전 예고 모션의 길이를 맞춘다. 예고 없는 공격은 `dodge` 가정을 무너뜨린다.

## 보고할 때

숫자는 모델이 잰 것이다. 봇은 사람이 아니다.

- 플레이어는 명중, 회피, 공격 유지, 컨디션 편차 네 숫자뿐이다. 실제 플레이로 맞춘 적이 없으면 사망률의 절대값은 가정이라고 말한다. 믿을 만한 것은 **비교**다(스테이지 사이, 무기 사이, 수정 전후).
- 이동, 지형, 패턴 읽기, 조작감, 재미는 재지 않는다. 플레이해서 확인할 것으로 넘긴다.
- FAIL과 WARN은 사용자에게 그대로 전한다. 경고가 남았는데 "밸런스 완료"라고 말하지 않는다.
- 숫자를 인용할 때는 프로필, runs, seed를 함께 말한다. 보고서 첫 줄에 있다.

## 더 읽을 것

- `references/model.md`: 계산식, 봇의 행동, 난수 스트림, 지표 전체 목록, `--measured` 형식.
- `references/research.md`: 이 스킬이 빌린 오픈소스와, 더 깊은 감사가 필요할 때 쓸 것.
- `python3 "$S/scripts/bal.py" selftest`: 시뮬레이터를 정확값에 대어 보고, 일부러 깨뜨린 수치 9가지가 잡히는지 확인한다.
