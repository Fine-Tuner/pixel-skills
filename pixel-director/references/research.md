# 조사: 일관된 픽셀 에셋과 모션을 다루는 오픈소스 (2026-12-18 기준)

별 수와 갱신일은 조사일에 GitHub에서 읽은 값이다. "읽음"은 코드와 문서를 직접 읽었다는 뜻이고, 실행해 본 것은 없다(샘플 이미지는 열어 봤다).

## 왜 AI 픽셀 아트는 매번 다른가

Agent Sprite Forge가 측정으로 정리한 내용이 가장 정확하다.

- 이미지 모델은 픽셀을 격자에 놓지 못한다. "픽셀 아트"를 시키면 칸 크기가 제각각이고 한 칸에 여러 색이 들어간다(같은 그림에서 칸의 38%가 두 색 이상).
- 크기를 말로 시키면 지켜지지 않는다. 80줄을 요청했을 때 107, 150, 210줄이 왔다.
- 큰 그림을 그냥 줄이면 가장자리가 흐려지고 색이 수천 개가 되고 눈이 사라진다.
- 해법은 세 가지의 조합이다: 승인된 한 장에서 전부 파생시키기, 크기는 기준 그림(ruler)으로 전하기, 결과는 결정적인 코드로 격자와 팔레트에 맞춰 다시 읽기.

## 계열별 정리

### A. 이미지 모델 + 결정적 후처리 (품질 최고, 이미지 경로 필요)

| 저장소 | 별 | 라이선스 | 요점 |
|---|---|---|---|
| [0x0funky/agent-sprite-forge](https://github.com/0x0funky/agent-sprite-forge) | 6,879 | MIT | Claude Code 플러그인. 마스터 한 장 승인 → 동작마다 영상 클립 → 키잉, 정렬, 루프 선택, 팔레트 고정, 엔진 내보내기. v0.7의 "pixel look"은 계획한 키의 진짜 1x 스프라이트를 만든다. pixelfx 연동이 이미 들어 있다. 읽음. 이미지/영상 API 키나 Codex·Grok CLI가 필요 |
| [aldegad/sprite-gen](https://github.com/aldegad/sprite-gen) | 4,740 | Apache-2.0 | Codex/Claude 스킬. 상태별 행 생성, 알파 정리, 프레임 추출, 루프 보정(RIFE 보간). Codex CLI 의존이 큼. 문서만 읽음 |
| [gykim80/perfectpixel-studio](https://github.com/gykim80/perfectpixel-studio) | 670 | MIT | 데스크톱 앱(Go+React). 텍스트 한 줄에서 8방향, 100여 동작. 스킬이 아니라 앱 |
| [chongdashu/ai-game-spritesheets](https://github.com/chongdashu/ai-game-spritesheets) | 203 | MIT | 앵커 이미지 → 영상 모델로 걷기 → 배경 제거. 프롬프트와 절차 문서 |
| [ianlintner/ai-pixel-art-image-generation](https://github.com/ianlintner/ai-pixel-art-image-generation) | 28 | MIT | 생성 후 축소와 이름 있는 팔레트로 양자화. 단순 |

### B. AI 픽셀 아트 후처리 도구 (격자 맞추기)

| 저장소 | 별 | 라이선스 | 요점 |
|---|---|---|---|
| [Hugo-Dz/spritefusion-pixel-snapper](https://github.com/Hugo-Dz/spritefusion-pixel-snapper) | 3,712 | MIT | Rust CLI(`brew install Hugo-Dz/tap/spritefusion-pixel-snapper`). 가장자리 프로파일로 칸 크기를 추정하고 탄력적으로 격자를 따라가며 읽는다. `--palette`로 색 고정. pixelfx 방식의 원저자가 만든 도구 |
| [jenissimo/unfake.js](https://github.com/jenissimo/unfake.js) | 1,015 | MIT | 브라우저용. 격자 검출과 팔레트 정리 |
| [HappyOnigiri/PixelRefiner](https://github.com/HappyOnigiri/PixelRefiner) | 304 | MIT | 브라우저용. 격자 후보를 여러 개 보여 주고 고르게 한다. 테스트용 실제 AI 그림이 들어 있어 이 스킬의 `fit`을 그것으로 시험했다 |

### C. 이미지 모델 없이 (코드나 절차로, 구성상 일관됨)

| 저장소 | 별 | 라이선스 | 요점 |
|---|---|---|---|
| [LucasJRamos/spritekiln](https://github.com/LucasJRamos/spritekiln) | 219 | MIT | 캐릭터를 YAML(뼈대, 3D 도형, 재질, 애니메이션)로 쓰면 픽셀 아트로 렌더한다. 카메라, 조명, 팔레트가 하나라 모든 방향과 프레임이 일관되고, 모션이 뼈대에서 나온다. 순수 Python, MCP 서버 포함. 샘플 품질이 코드 계열 중 가장 좋았다. 생김새는 3D 렌더 느낌 |
| [xikhar/pixelcore](https://github.com/xikhar/pixelcore) | 3,180 | MIT | 자체 WebGL2 엔진 위에서 장면, 조명, 캐릭터를 전부 절차적으로. 스프라이트 시트를 쓰지 않는 다른 철학이라 기존 엔진과 섞기 어렵다 |
| [mankidev/codixel](https://github.com/mankidev/codixel) | 507 | MIT | "상상으로 그리지 말고 참조 이미지에서 시작하라." 픽셀화, 뼈대 붙이기(픽셀을 뼈에 귀속), 프레임 시트로 검토 |
| [skulitom/Pixelbolt](https://github.com/skulitom/Pixelbolt) | 191 | MIT | JSON 레시피 → 스프라이트, 타일, 이펙트. PNG 안에 레시피를 넣어 다시 편집 가능 |
| [with-pebbly/aseprite-ai-artist](https://github.com/with-pebbly/aseprite-ai-artist) | 888 | MIT | 열려 있는 Aseprite 창에 에이전트가 그린다(MCP). Aseprite가 있어야 함 |
| [willibrandon/pixel-plugin](https://github.com/willibrandon/pixel-plugin) | 452 | MIT | Aseprite 기반 Claude Code 플러그인. 2025-10 이후 갱신 없음 |
| agent-sprite-forge의 `codeart2d` | | MIT | 텍스트 스펙(PixelSpec)으로 그리는 최후 수단. 저자 스스로 48px 이하, 평면 명암의 한계를 명시. 샘플을 보면 "프로그래머 아트" 수준 |

## 이 스킬이 빌린 것

| 기법 | 출처 |
|---|---|
| 가장자리 프로파일의 주기로 칸 크기 찾기 | pixel-snapper, agent-sprite-forge (`forge_pixelgrid.py`) |
| 칸의 평균이 아니라 가장 많은 색으로 읽기(눈이 회색 점이 되지 않게) | codixel, agent-sprite-forge |
| 크기는 말이 아니라 기준 그림으로 | agent-sprite-forge (`pixel_look.py ask-redraw`) |
| 출연진 전체에 외곽선 한 색, 한 지면에 세워 보기(lineup) | agent-sprite-forge |
| OKLab에서 팔레트 고정 | agent-sprite-forge |
| 숫자 검사는 증상만 잡는다, 경고를 숨기지 않는다 | agent-sprite-forge, pixelfx |
| 시트 JSON을 Aseprite 형식으로, 메타에 피벗과 타이밍 | pixelfx |

코드는 전부 새로 썼다(복사한 코드 없음). 팔레트 값은 lospec.com에서 확인했다.

## 이 스킬이 하지 않는 것, 그때 쓸 것

- **그림 생성 자체.** 이미지 경로가 필요하다. 본격적으로 캐릭터를 많이 만들 거면 Agent Sprite Forge 플러그인이 가장 완성도가 높다:
  `claude plugin marketplace add 0x0funky/agent-sprite-forge --sparse .claude-plugin skills` → `claude plugin install agent-sprite-forge@agent-sprite-forge`. 키는 OpenAI, Gemini, xAI, fal.ai 중 하나.
- **팔다리가 움직이는 모션을 무에서 만들기.** 프리셋은 픽셀을 통째로 옮길 뿐이다. 걷기는 프레임을 새로 그려야 하고(이미지 모델), 영상 모델 경로는 Agent Sprite Forge의 `video2dsprite`가 가장 잘 다듬어져 있다. 이미지 모델 없이 뼈대 모션이 필요하면 SpriteKiln.
- **타일과 맵.** Agent Sprite Forge의 `generate2dmap`, Pixelbolt의 오토타일.
