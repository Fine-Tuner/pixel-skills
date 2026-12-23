---
name: progression-pacing
description: 게임 진행 속도(페이싱)와 성장 설계의 QA 담당. 게임의 경제를 파일 하나(balance/pacing.json: 수입 식, 살 수 있는 것의 가격·선행 조건·효과·연구 시간)로 적고, 구매 정책(본전을 가장 빨리 뽑는 것부터, 가장 싼 것부터, 정한 순서)으로 한 판을 처음부터 끝까지 결정적으로 돌려, 다음 업그레이드까지 기다리는 공백(데드존), 공백이 커지는 속도, 이웃 단계 사이의 가격 점프, 사도 느껴지지 않는 업그레이드(수입·속도 변화가 몇 % 안 되고 화면에도 안 보이는 것), 수입이 갑자기 폭증해 가격 사다리가 무너지는 구간을 찾아 PASS/WARN/FAIL로 판정하고, 고칠 숫자(가격 재배치, 중간 목표, 성장률)를 내고 같은 파일로 전후를 잰다. 방치형·클리커·타이쿤·경영·농장·업그레이드 트리가 있는 게임에서 "중간에 지루하다", "다음 거 사려면 너무 오래 기다린다", "가격이 너무 뛴다", "업그레이드해도 티가 안 난다", "성장 곡선", "진행 속도", "레벨 디자인 리듬", "해금 간격"이라는 말이 나올 때, 가격표나 성장률을 정하거나 고칠 때 쓴다. Use for progression pacing and leveling QA: time to next upgrade over a whole playthrough, dead zones, price jumps between tiers, upgrades too small to notice, income spikes, idle/incremental/tycoon economies, unlock cadence, cost curves, and suggested re-spaced prices verified by re-simulation. 전투 수치(체력, 피해, TTK, 스테이지 사망률)는 game-balance, 게임 자신의 코드로 봇을 수백 판 돌려 승률을 재는 일은 balance-qa 가 맡는다.
---

# progression-pacing

진행 속도가 망가지는 이유는 둘이다. 가격과 효과가 표마다 따로 정해져서 **처음부터 끝까지 이어 놓고 본 사람이 없고**, "조금 지루한 것 같다"는 느낌으로는 **어디서 몇 분이 비는지** 말할 수 없다. 이 스킬은 세 가지로 고친다.

1. **경제는 파일 하나다.** 게임마다 `balance/pacing.json`. 수입이 어떻게 나오는지(식), 무엇을 살 수 있는지(가격, 선행 조건, 연구 시간), 무엇을 보면 체감되는지(`watch`, `visible`)를 적는다. 게임 코드의 식을 옮기고, 옮기며 단순화한 것은 `assumptions`에 적는다.
2. **한 판을 끝까지 돌린다.** 정해진 정책의 플레이어가 몇 초마다 화면을 보고 사는 것을 시간 순서로 기록한다. 난수가 없어 같은 파일은 같은 결과를 낸다.
3. **잰 뒤에 말한다.** 공백, 공백 증가, 가격 점프, 체감 안 되는 구매, 수입 폭증을 목표(`targets`)에 대어 판정하고, 고칠 숫자를 같은 시뮬레이션으로 다시 재서 보인다. "이 정도면 괜찮을 것"이라고 말하지 않는다.

`$S`는 이 스킬 폴더의 절대 경로다(`~/.claude/skills/progression-pacing`). 명령은 게임 프로젝트 루트에서 실행한다. Python 3.9+만 있으면 된다(추가 패키지 없음).

## 누가 무엇을 맡나

| 필요한 것 | 맡는 곳 |
|---|---|
| 한 판 전체의 진행 리듬: 다음 구매까지의 시간, 데드존, 가격 사다리의 비율, 업그레이드의 체감, 수입 곡선, 가격 재배치 | **이 스킬** (`balance/pacing.json`) |
| 전투 수치: 체력, 피해, 쿨다운, TTK, 스테이지 사망률, 무기 쓰임, 스테이지 단위의 돈 수급 | game-balance (`balance/balance.json`) |
| 돌아가는 게임을 게임 자신의 코드와 봇으로 수백 판 돌려 승률·판 길이를 구간과 함께 재기 | balance-qa (`balance/qa.json`) |
| 재미, 화면의 즐거움, 조작감 | 사람이 플레이해서 확인 |

game-balance의 `economy`는 "스테이지를 깰 때마다 상점에 들르는" 전투 게임의 돈이다. 시간에 따라 수입이 흐르고 수십~수백 개의 구매가 이어지는 게임(방치형, 경영, 업그레이드 트리)의 리듬은 이 스킬로 잰다. 둘 다 있는 게임(전투 + 성장)은 전투는 game-balance, 성장 리듬은 이 스킬로 나눈다.

## 순서

1. **파일.** `balance/pacing.json`이 있으면 그대로 쓴다. 없으면 `init`으로 예시를 만들거나, 게임의 데이터에서 만든다(`references/format.md`의 "실제 게임에서 만들기"). 가격과 상수는 **게임의 데이터 파일에서 스크립트로 읽어** 옮긴다(손으로 베끼면 어긋난다). 냥카페의 `balance/make_pacing.py`가 그 예다.
2. **가정 적기.** 식을 옮기며 뺀 것(확률을 기대값으로, 공간 제한, 오프라인 수입, 이벤트)을 `assumptions`에 적는다. 보고서 첫머리에 나온다.
3. **목표.** 사용자의 말을 `targets`로 옮긴다. 정해지지 않은 것만 묻는다: 한 번에 얼마나 오래 켜 두는 게임인지, 얼마나 자주 들여다보는지(정책의 `check_every`), 첫 1시간에 몇 번 "뭔가 생겼다"를 느끼게 할지. 나머지는 기본값을 제안하고 `targets.why`에 "제안값"이라고 적는다.
4. **검사.** `check`를 돌리고 `balance/pacing/report.md`를 읽는다.
5. **원인 찾기.** FAIL과 WARN마다 "그동안 무엇을 모았나", 수입 곡선, `income_spike`가 가리키는 값을 본다. 가격 문제인지, 식(구조) 문제인지 가른다.
6. **고치기.** 후보를 `--set`으로 넣어 `whatif`로 전후를 잰다. 고른 묶음은 `balance/proposal.sets`처럼 파일로 남긴다. 게임 코드를 고치는 것은 사용자가 고르고 난 뒤다.
7. **보고.** 판정, 원인, 제안과 그 전후 숫자, 가정, 재지 못한 것을 그대로 전한다.

```bash
python3 "$S/scripts/pace.py" init --game "<이름>"                    # balance/pacing.json 예시
python3 "$S/scripts/pace.py" check                                   # 판정 + balance/pacing/report.md. FAIL 이면 종료 코드 1
python3 "$S/scripts/pace.py" check --verify                          # + 기계적으로 낸 가격 제안을 한꺼번에 넣고 다시 잰 결과
python3 "$S/scripts/pace.py" whatif --set items.fox.cost=25000 --set 'items.expand.cost=[1000,4000,15000]'
python3 "$S/scripts/pace.py" whatif --sets-file balance/proposal.sets  # 저장해 둔 제안 묶음의 전후
python3 "$S/scripts/pace.py" check --sets-file balance/proposal.sets --out balance/pacing/proposal
python3 "$S/scripts/pace.py" selftest                                # 정확값 대조, 심어 둔 문제 검출, 식 샌드박스
```

## 파일 한눈에

```json
{
  "game": "...", "horizon_min": 480,
  "assumptions": ["확률은 기대값으로 바꿨다", "..."],
  "vars":   {"SPAWN_BASE": 13},
  "item_stats": {"appeal": "clamp(level - need + 1.6, 0.25, 4)**2"},
  "stats":  {"bill": "wavg('drink', 'price', 'appeal')", "income": "bill / spawn_interval"},
  "accumulate": {"served": "sold"},
  "watch":  ["income", "spawn_interval"],
  "queues": {"research": "1 + lv('lab2')"},
  "templates": {"menu": {"max": 5, "queue": "research", "cost": "...", "time": "..."}},
  "start":  {"money": 0, "levels": {"americano": 1}},
  "items":  [{"id": "rabbit", "name": "토끼", "tags": ["guest"], "cost": 500, "visible": true, "fields": {"mult": 1.4}}],
  "ladders": {"손님 영입": ["rabbit", "chicken"], "카페 확장": "expand"},
  "policies": {"active": {"type": "best_payoff", "check_every": 20}},
  "targets": {"gap_phases": [{"until_min": 30, "max_gap_min": 2}], "max_cost_ratio": 4, "min_effect_pct": 3}
}
```

| 구역 | 내용 |
|---|---|
| `vars` | 상수. 게임 데이터의 값을 그대로 옮긴다 |
| `stats` | 이름 붙인 식. 위에서 아래로 계산하고, 앞의 이름을 쓸 수 있다. **`income`(초당 수입)이 꼭 있어야 한다** |
| `item_stats` | 상품마다 계산하는 식(맛, 기대, 주문 가중치). `wavg` 같은 태그 함수 안에서 쓴다 |
| `accumulate` | 시간에 따라 쌓이는 상태(누적 손님, 평판, 리본). 값은 초당 증가량의 식 |
| `items` | 살 수 있는 모든 것. `cost`(숫자, 단계별 목록, 또는 `level`을 쓴 식), `max`, `req`, `excl`, `time`과 `queue`(연구), `visible`, `tags`, `fields`, `use`(템플릿) |
| `watch` | 구매의 체감을 잴 값. 이 중 하나라도 `min_effect_pct` 이상 바뀌거나 `visible`이면 체감된다 |
| `ladders` | 가격 점프를 볼 사다리. 상품 목록(각각 첫 단계) 또는 상품 하나(그 상품의 단계들) |
| `policies` | 누가 플레이하는지(아래) |
| `targets` | 판정 기준(아래) |

식은 숫자, 사칙연산, `**`, 비교, `a if 조건 else b`, 그리고 정해진 함수만 쓴다: `min max clamp floor ceil round log log2 log10 sqrt exp abs pow`, 상품 `lv('id')`, `has('id')`, 태그 `count(tag)`, `levels(tag)`, `total(tag, 식)`, `avg(tag, 식)`, `wavg(tag, 값식, 가중치식)`, `top(tag, 정렬식, 값식)`, 시간 `t`. 속성, 첨자, import 같은 것은 막혀 있다. 전체 형식과 함수의 뜻은 `references/format.md`.

## 정책: 누가 플레이하나

| 키 | 뜻 |
|---|---|
| `type` | `best_payoff`: (모을 시간 + 연구 시간 + 가격 ÷ 수입 증가)가 가장 작은 것을 고르고, 그것을 살 돈이 될 때까지 모은다. `cheapest`: 가장 싼 것부터. `order`: `order` 목록대로, 끝나면 `best_payoff` |
| `check_every` | 몇 초마다 화면을 보는지. 구매는 볼 때만 한다. 연구는 안 볼 때도 끝난다 |
| `cosmetic_share` | 모으는 동안, 수입 효과가 없고 화면에 보이는 것(꾸미기)을 지갑의 이 비율 안쪽이면 산다 |
| `always` | 살 수 있게 되면 바로 사는 것(수입 효과는 없지만 누구나 사는 연구 속도 같은 것) |
| `never`, `horizon_min`, `targets` | 이 정책이 사지 않을 것, 이 정책만의 시뮬레이션 길이, 이 정책만의 목표(덮어쓰기) |

정책은 둘 이상 둔다. 자주 보는 사람(`check_every` 15~30)과 가끔 보는 사람(300)은 같은 게임에서 전혀 다른 공백을 겪는다. `cheapest`는 효율을 따지지 않는 사람의 상한 확인용이다. `best_payoff`는 수입 효과가 0 이하인 것(값싼 메뉴의 맛 연구처럼 주문을 싼 쪽으로 옮기는 것)은 사지 않는다. 그런 것이 "못 산 것"에 남으면 그 상품이 이 모델에서 하는 일이 없다는 뜻이니 확인한다.

## 목표와 판정

| 키 | 기본 | 검사 |
|---|---|---|
| `gap_phases` | 없음 | `[{"until_min": 30, "max_gap_min": 2}, ...]`. 그 시각에 시작한 공백(체감되는 변화 사이의 시간)이 한도를 넘으면 WARN, `fail_factor`(2)배를 넘으면 FAIL (`dead_zone`) |
| `first_felt_max_min` | 1 | 첫 체감 변화까지의 시간 (`first_felt`) |
| `max_gap_growth` | 2.5 | 길이가 두 배씩인 구간(15분, 30분, 1시간...)의 공백 중앙값이 이 배수보다 빨리 커지면 WARN (`gap_growth`) |
| `max_income_growth` | 10 | 같은 구간에서 수입이 이 배수 넘게 늘면 WARN, 크게 변한 값을 같이 보인다 (`income_spike`) |
| `max_cost_ratio` | 4 | 사다리의 이웃 단계 가격비. 넘으면 WARN, 두 배 넘으면 FAIL (`price_jump`) |
| `min_effect_pct` | 5 | `watch` 값이 이만큼도 안 바뀌고 보이지도 않는 구매 (`unfelt`). 보이기만 하고 수치는 작은 것은 INFO (`visible_only`) |
| `max_unfelt_share` | 0.25 | 체감 안 되는 구매의 비율 (`unfelt_share`, FAIL) |
| `min_felt_first_hour` | 없음 | 첫 1시간의 체감 변화 수 (`first_hour`) |
| 항상 | | 수입이 0이고 살 것이 없으면 FAIL (`stuck`) |

같은 순간(1초 안)에 생긴 여러 변화는 한 번으로 센다. 목표는 사용자의 말이나 게임 문서에서 가져오고 출처를 `targets.why`에 적는다. 없으면 지금 숫자를 먼저 보여 주고 범위를 묻는다. 통과시키려고 목표를 느슨하게 고치지 않는다.

## 보고서 읽기 (`balance/pacing/report.md`)

| 보이는 것 | 뜻과 할 일 |
|---|---|
| 정책별 요약 | 구매 수, 체감 수, 첫 1시간 체감, 가장 긴 공백과 그 시각, 못 산 것 |
| 판정 | FAIL, WARN, INFO 순. `dead_zone`에는 **그동안 모은 것**(플레이어가 기다린 대상)이 붙는다. 공백을 끝낸 것과 다를 수 있다 |
| 구간별 리듬 | 15분, 30분, 1시간... 구간마다 체감 수와 공백 중앙값 |
| 수입 곡선 | 구간 경계의 수입과 `watch` 값. 수입이 한 구간에 수십 배 뛰면 그 뒤의 가격표는 전부 싸진다 |
| 가격 사다리 | 단계마다 가격, 앞 단계 대비 배수, 산 시각, 수입 효과, 회수 시간(가격 ÷ 수입 증가), "직전 단계 때 수입으로 몇 분" |
| 구매 기록 | 모든 구매와 연구의 시각, 가격, `watch` 값의 변화, 체감 여부, 앞 체감 이후 시간 |
| 제안 | 공백마다 중간 목표의 값(그때 수입의 한도 절반치), 모은 것의 가격을 몇 배로, 사다리의 재배치(비율 상한), 체감 안 되는 상품의 효과 배수 또는 단계 합치기, 그리고 그대로 붙여 쓸 `whatif` 명령 |

`report.json`에는 판정 줄과 모든 사건이 있다.

## 고치기

- **가격 문제와 구조 문제를 가른다.** 사다리 하나가 가파르면 가격을 고친다. 수입이 한 구간에 수십 배 뛰는 `income_spike`가 있으면 가격을 아무리 고쳐도 다음 구간에서 다시 깨진다. 그때는 `income_spike`가 가리키는 값(냥카페에서는 상한 없는 팁)의 **식**을 `--set stats.<이름>=<새 식>`으로 바꿔 잰다.
- `check --verify`의 기계적 가격 제안은 출발점이다. 냥카페에서는 기계 제안만으로 FAIL이 남았고, 팁 식에 상한을 둔 뒤에야 FAIL이 0이 됐다. 제안을 그대로 게임에 넣지 않는다.
- 한 번에 하나를 바꿔 효과를 보고, 고른 것을 묶어 다시 잰다. 한 곳을 고치면 다른 곳의 공백이 생기는 일이 흔하다(`whatif`가 "새로 생긴 FAIL"과 "구매 시각이 크게 바뀐 것"을 보인다).
- 고른 묶음은 `balance/proposal.sets`(한 줄에 `--set` 하나, `#` 주석)로 남기고, 줄마다 게임 코드의 어디를 고칠지 주석을 단다.
- 경로: `items.<id>.cost`, `items.<id>.fields.base`, `items.<id>.max`, `vars.<이름>`, `stats.<이름>`, `item_stats.<이름>`, `targets.<키>`, `policies.<이름>.<키>`. 값은 JSON이면 JSON, 아니면 식 문자열. `*0.8`은 곱하기, `+5`는 더하기(목록이면 항목마다).
- 가격 제안이 식 가격에 닿으려면 식이 `fields.base`를 쓰게 적는다(`"cost": "floor(base*1.3**level)"`).

## 실제 게임에서 재 보고 알게 된 것

냥카페(`~/Documents/cat-cafe`, Godot 방치형)의 데이터와 식으로 처음 재 봤다(2026-12-20, 게임 파일은 읽기만 했다). 자세한 것은 그 프로젝트의 `balance/PACING_FINDINGS.md`.

- **가격표보다 식이 먼저 깨진다.** 팁 비율이 선호도에 비례해 상한 없이 커져, 4시간 뒤 손님 한 명의 팁 기대값이 계산서의 50배가 됐다. 수입이 30분→1시간에 37배로 뛰고, 그 뒤로 7.5배씩 오르는 가격 사다리가 전부 싸져 3시간쯤에 살 만한 것이 바닥났다. 가격만 고친 제안은 이것을 못 고쳤다. `income_spike` 검사는 이 일 때문에 넣었다.
- **"보인다"와 "느껴진다"는 다르다.** 새 메뉴는 화면에 생기지만, 맛 레벨 1에서 비싼 값의 기대 맛을 못 넘어 거의 주문되지 않는다(수입 +0~5%). 가구 72번 구매의 수입 효과 중앙값은 1.4%였다. 그래서 `visible`을 체감으로 치되, 수치가 작은 것은 `visible_only`로 따로 보인다.
- **상한(바닥값)에 닿는 순간을 찾는다.** 손님 간격이 30분쯤 최솟값(3.5초)에 닿으면, 그 뒤의 선호도는 손님 수를 늘리지 못하고 바리스타 2는 효과가 0이 된다. 수입 곡선 표의 `watch` 값에서 보인다.
- **기다린 대상을 보인다.** 공백을 끝낸 것은 대개 지갑의 작은 일부로 산 꾸미기였고, 실제로 기다린 것은 다른 상품이었다. 그래서 공백마다 "그동안 모은 것"을 기록한다.
- **확률이 섞인 상태는 누적값으로 둔다.** 블루리본을 "지금 맛으로 몇 개"로 계산했더니 새 메뉴를 사는 순간 리본이 사라져 수입이 −18%로 나왔다. 게임에서 리본은 쌓이고 잃지 않는다. 이런 것은 `accumulate`로 쌓는다.

## 보고할 때

숫자는 **옮긴 식**이 잰 것이다. 게임 자체가 아니다.

- 가정(`assumptions`)을 같이 전한다. 확률을 기대값으로 바꾼 것, 공간 제한, 오프라인 수입, 이벤트처럼 뺀 것은 실제 리듬을 바꾼다. 믿을 만한 것은 **비교**(정책 사이, 사다리의 단계 사이, 수정 전후)다.
- 정책의 플레이어는 지루해하지 않고, 잊지 않고, 정확히 계산한다. 사람의 리듬은 이보다 느슨하다.
- 판정과 함께 정책, `check_every`, 시뮬레이션 길이, 파일의 sha를 말한다. 보고서 첫 줄에 있다.
- FAIL과 WARN을 그대로 전한다. WARN이 남았는데 "페이싱 완료"라고 말하지 않는다.
- 식이 게임과 같은지는 이 스킬이 증명하지 못한다. 플레이 가능한 빌드가 있으면 몇 지점(10분, 1시간의 수입)을 실제로 재서 나란히 놓는다. 게임 안 봇으로 많이 재는 일은 balance-qa로 한다.

## 더 읽을 것

- `references/format.md`: 파일 형식 전체, 함수의 뜻, 실제 게임에서 파일을 만드는 순서(냥카페의 예).
- `references/method.md`: 시뮬레이션의 진행, 정책의 결정 규칙, 체감의 정의, 검사와 제안의 계산, 한계.
- `examples/pacing.example.json`: `init`이 쓰는 작은 예시. `examples/report.example.md`: 그 보고서.
- 실제 게임의 예: `~/Documents/cat-cafe/balance/make_pacing.py`(데이터에서 파일 만들기), `balance/pacing.json`, `balance/proposal.sets`.
