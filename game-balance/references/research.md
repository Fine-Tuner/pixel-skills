# 조사: 게임 밸런스를 코드로 다루는 오픈소스 (2026-12-18 기준)

별 수, 라이선스, 갱신일은 조사일에 GitHub에서 읽은 값이다. "읽음"은 코드와 문서를 직접 읽었다는 뜻이고, 실행해 본 것은 없다. 설치한 것도 없다.

## 요약

- 밸런스를 **감이 아니라 시뮬레이션으로** 다루는 에이전트 스킬이 2026년 하반기에 여럿 나왔다. 가장 엄밀한 것은 `chugligames/game-balance-audit`다. 다만 대부분은 **이미 있는 게임을 감사**하거나 **계산기를 따로 돌리는** 방식이고, "수치를 파일 하나에 고정하고 게임 코드가 그 파일을 읽게 한 뒤 목표 지표로 관문을 세우는" 방식은 찾지 못했다. 이 스킬은 그 빈자리를 맡는다.
- 공통으로 반복되는 교훈: 시드를 고정한다, 구간마다 난수를 따로 준다, 정확히 계산할 수 있으면 계산한다, 표본 오차 안의 차이를 발견으로 보고하지 않는다, 봇은 사람이 아니다, 목표가 없으면 문제도 없다.

## 계열별 정리

### A. 에이전트용 밸런스 스킬

| 저장소 | 별 | 라이선스 | 갱신 | 요점 |
|---|---|---|---|---|
| [chugligames/game-balance-audit](https://github.com/chugligames/game-balance-audit) | 3 | MIT | 2026-10-27 | 이미 있는 게임(코드, 스프레드시트, 규칙서)을 감사하는 스킬. 게임의 규칙 코드를 불러 시드 고정으로 수백 판 돌리고, 서툰/보통/잘하는 봇으로 재고, 설계자의 목표(`audit.json`)에 대어 본다. 구간별 난수(`rand.child`), 공통 난수, 95% 구간, "경계선" 판정, 정확값과 시뮬레이션의 대조, 곡선 모양 검사(평탄, 역행, 급등), 문제마다 대안 셋을 실제로 재서 비교. 별은 적지만 조사한 것 중 방법이 가장 엄밀하다. SKILL.md, 참조 문서, `sim_kit.py` 읽음 |
| [rhino-ty/game-architect](https://github.com/rhino-ty/game-architect) | 7 | MIT | 2026-12-18 | 1인 개발자용 기획 스킬. "밸런스 산수를 머리로 하지 말고 스크립트를 돌려라": `ttk.py`(레벨별 TTK, 목표 TTK에 맞는 성장률 역산), `gacha.py`, `enhance.py`, `retention.py`. 한국어 참조 문서. `ttk.py`, SKILL.md 읽음 |
| [Donchitos/Claude-Code-Game-Studios](https://github.com/Donchitos/Claude-Code-Game-Studios) | 43,570 | MIT | 2026-11-09 | 에이전트 49개, 스킬 75개의 스튜디오 구성. `balance-check` 스킬은 데이터 파일과 기획서의 목표 범위를 **읽어서** 비교한다(시뮬레이션 없음). 배울 점은 "입력이 없으면 통과가 아니라 미검사"라는 규칙. `balance-check/SKILL.md` 읽음 |
| [gamedev-skills/awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | 16,262 | Apache-2.0 | 2026-12-18 | 게임 개발 스킬 82개 모음. 밸런스 전용 스킬은 없고, 타워 디펜스 밸런싱 문서(HP는 웨이브마다 1.1~1.2배, 수입은 선형), Roblox 시뮬레이터 경제(등비 가격, 환생 간격 공식과 검증 스크립트), 플레이테스트 지침("봇의 성공률은 그 봇에 대한 증거다")이 있다. 세 문서 읽음 |
| [Xyloforge/claude-game-skills](https://github.com/Xyloforge/claude-game-skills) | 11 | MIT | 2026-12-17 | 웹 게임 스킬. `balance-bots.md`: 게임의 실제 규칙 파일을 Node `vm`에 불러 약한/보통/좋은 봇으로 하루치를 돌리고 범위를 단언한다("숙련 봇은 2~5분에 깬다, 마구 누르는 봇은 10번 중 8번 이하로 깬다"). 측정한 숫자마다 출처를 주석으로. 읽음 |
| [bunhine0452/ai-game-designer](https://github.com/bunhine0452/ai-game-designer) | 3 | MIT | 2026-11-02 | `balance-economy` 스킬: 성장 곡선 표, 경제·가챠 몬테카를로(INFLATION, NO_SINK, STARVATION 표시), 비용 곡선 회귀로 과소/과대 가격 찾기. SKILL.md 읽음 |
| [dungnotnull/game-balancing-difficulty-optimizer](https://github.com/dungnotnull/game-balancing-difficulty-optimizer) | 5 | MIT | 2026-06-29 | 난이도 곡선을 몰입 구간(도전/실력 0.9~1.15)에 대어 벽, 급등, 지루함을 표시. 경제는 수입과 지출의 합만 비교. 기준 상수(0.9~1.15, 벽 1.4)의 근거가 코드에 없어 그대로 쓰지는 않았다. `difficulty_curve.py`, `economy.py` 읽음 |

### B. 전투 수치 시뮬레이션

| 저장소 | 별 | 라이선스 | 갱신 | 요점 |
|---|---|---|---|---|
| [DevBawky/Kalivra](https://github.com/DevBawky/Kalivra) | 178 | 자체(상업적 재판매 금지 조항) | 2026-08-26 | 턴제 밸런스용 데스크톱 앱(Electron). 수식 편집, 몬테카를로 1만 판, TTK 분포, 프리셋 비교, 목표값 역산(이분법 `solver.js`). 라이선스가 MIT가 아니라 코드는 참고만 했다. README, `solver.js` 읽음 |
| [simulationcraft/simc](https://github.com/simulationcraft/simc) | 1,619 | GPL-3.0 | 2026-12-18 | WoW 전투 시뮬레이터의 표준. 특정 게임 전용이고 GPL이라 메타데이터만 확인 |
| [wowsims/wotlk](https://github.com/wowsims/wotlk) | 186 | MIT | 2026-07-24 | 같은 계열의 MIT 구현. 특정 게임 전용. 메타데이터만 확인 |
| [Adonis-galaxy/RuleSmith](https://github.com/Adonis-galaxy/RuleSmith) | 10 | MIT | 2026-10-17 | 논문 구현: LLM 에이전트끼리 대전시켜 규칙을 자동 조정. 연구용. 메타데이터만 확인 |
| [nianticlabs/metagame-balance](https://github.com/nianticlabs/metagame-balance) | 8 | 자체 | 2023-06-09 | 논문 구현: 메타가 한 전략으로 쏠리지 않게 하는 엔트로피 기반 조정. 메타데이터만 확인 |

### C. 경제·자원 흐름 (Machinations 계열)

| 저장소 | 별 | 라이선스 | 갱신 | 요점 |
|---|---|---|---|---|
| [Yalton/mechflow](https://github.com/Yalton/mechflow) | 10 | MIT | 2026-12-14 | YAML로 쓴 경제 그래프(풀, 소스, 드레인, 컨버터, 게이트)를 시드 고정으로 돌리고 인플레이션(시작의 N배이고 마지막 1/4에도 늘어남), 고갈, 눈덩이(보유량과 증가량의 상관), 지배 조합을 찾는다. MCP 서버 포함. Micro-Machinations의 의미론을 문서로 명시. README, 의미론 문서, 검사 코드 3개 읽음 |
| [vrozen/MM-Lib](https://github.com/vrozen/MM-Lib) | 33 | 없음 | 2014-12-05 | Micro-Machinations 원저자의 라이브러리. 오래됐다. 메타데이터만 확인 |
| [kakoeimon/GodotMation](https://github.com/kakoeimon/GodotMation) | 8 | MIT | 2019-03-22 | Godot용 Machinations 구현. 오래됐다 |

배경 문헌: Dormans의 Machinations(소스, 드레인, 컨버터, 풀과 되먹임 고리)는 Adams와 Dormans의 *Game Mechanics: Advanced Game Design*(2012)에 정리돼 있다. 방치형 게임의 등비 가격(`가격 = 기본가 × 성장률^보유 수`, AdVenture Capitalist의 레모네이드 가판대는 1.07)은 Anthony Pecorella의 "The Math of Idle Games"(Game Developer, Kongregate 블로그)에 있다.

### D. 자동 플레이 테스트

| 저장소 | 별 | 라이선스 | 갱신 | 요점 |
|---|---|---|---|---|
| [satelliteoflove/godot-mcp](https://github.com/satelliteoflove/godot-mcp) | 204 | MIT | 2026-12-04 | Godot 에디터를 에이전트가 조작하는 MCP. 입력 주입과 결정적 플레이테스트. 메타데이터만 확인 |
| awesome-gamedev-agent-skills의 `web-game-playtest` | | Apache-2.0 | | 브라우저에서 키 입력으로 실제 게임을 돌려 점수 변화와 화면을 대조하는 실행기. 같은 모음의 플레이테스트 지침에서 설명만 읽음 |

실제 빌드를 조작하는 방식은 느리고 표본이 작다. 밸런스 수치를 재는 데는 규칙 코드를 직접 부르는 시뮬레이션이 맞고, 실제 빌드 플레이는 시뮬레이터가 게임과 같은지 대조하는 데 쓴다.

## 이 스킬이 빌린 것

| 기법 | 출처 |
|---|---|
| 구간마다 고정된 난수 스트림, 모든 비교에 같은 운(공통 난수) | game-balance-audit (`rand.child`, `simulate`) |
| 정확히 계산할 수 있는 것은 계산하고, 시뮬레이션의 구간이 그 값을 포함하는지 확인 | game-balance-audit |
| 모든 측정값에 95% 구간과 판 수. 구간 안의 어긋남은 "경계선"이지 발견이 아님 | game-balance-audit |
| 설계자의 의도를 검사 가능한 목표 파일로 쓰기 | game-balance-audit (`audit.json`) |
| 곡선 모양 검사(역행, 급등, 쉬어 가는 구간 허용) | game-balance-audit, difficulty-optimizer |
| 실력이 다른 봇 셋, 잘하는 봇이 못하는 봇을 이기는지 확인 | game-balance-audit, claude-game-skills |
| 무기를 해 보고 고르는 봇, 같은 운에서 선택지만 바꿔 비교(지배 전략 찾기) | game-balance-audit(전략 비교), mechflow(지배 조합) |
| 목표값에 맞는 수치 역산(이분법) | Kalivra (`solver.js`), game-architect (`ttk.py --goal`) |
| 돈 쓸 곳이 없는 경제, 아무도 못 사는 가격 | mechflow(인플레이션, 고갈), ai-game-designer(NO_SINK) |
| 목표나 입력이 없으면 통과가 아니라 미검사 | Claude-Code-Game-Studios (`balance-check`) |
| 게임의 규칙 코드로 재는 것이 우선, 다시 구현한 시뮬레이터는 해석을 잰다 | game-balance-audit, claude-game-skills |
| 등비 업그레이드 가격 `floor(기본가 × 성장률^단계)` | Pecorella, awesome-gamedev-agent-skills(roblox-simulator-economy) |

코드는 전부 새로 썼다(복사한 코드 없음).

## 이 스킬이 하지 않는 것, 그때 쓸 것

- **이미 만든 게임의 정밀 감사, 내장 모델과 규칙이 다른 게임.** `chugligames/game-balance-audit`가 가장 적합하다. 게임의 규칙 코드를 불러 감사하고 문제마다 대안 셋을 재서 비교한다. 설치: `claude plugin marketplace add chugligames/game-balance-audit` → `claude plugin install game-balance-audit@chugligames`. 표준 라이브러리만 쓰고 네트워크 호출이 없다고 적혀 있다(직접 실행해 확인하지는 않았다). 한 번에 에이전트 시간 30~90분이 든다고 한다. 그 결과를 이 스킬의 `--measured`로 넣어 같은 목표에 댈 수 있다.
- **가챠, 강화 확률, 리텐션, LTV.** `rhino-ty/game-architect`의 `gacha.py`, `enhance.py`, `retention.py`(한국어 문서).
- **복잡한 경제 그래프**(여러 자원이 서로 변환되고 되먹임 고리가 있는 것). `Yalton/mechflow`. Node 22와 pnpm이 필요하고 MCP 서버로 붙인다.
- **실제 빌드를 조작하는 플레이테스트.** 웹은 `web-game-playtest`, Godot은 `satelliteoflove/godot-mcp`.
