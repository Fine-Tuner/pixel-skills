# 웹 이미지 경로: ego-browser로 ChatGPT, 안 되면 Gemini

API 키 없이, 사용자가 ego lite 브라우저에 로그인해 둔 ChatGPT와 Gemini에서 그림을 받아 온다. 한 번 생성에 스프라이트 여러 개를 한 장(시트)에 담아 횟수를 아낀다.

먼저 ego-browser 스킬을 읽는다(`ego-browser skill`). 브라우저 조작법은 거기 것이 기준이고, 이 문서는 무엇을 할지를 말한다.

## 지킬 것

- **사용자가 로그인해 둔 세션만 쓴다.** 로그인, 계정 만들기, 계정 전환, 비밀번호 입력, 사람 확인(CAPTCHA) 통과는 하지 않는다. 그런 화면이 나오면 `task.handOff()`로 넘기고 사용자에게 무엇을 해 달라고 말한 뒤 멈춘다.
- **한도는 우회하지 않는다.** 한도 안내가 나오면 적어 두고 다음 곳으로 간다. 두 곳 다 막히면 멈추고 풀리는 시각을 알린다. 작업은 대기열에 남아 있어서 그때 이어진다.
- **다른 계정으로 자동 순환하지 않는다.** 한도를 넘기려고 계정을 돌려 쓰는 것은 두 서비스 약관이 금지하는 한도 우회이고 계정 정지 사유다. 사용자가 이번 작업에 쓸 ego lite 프로필을 직접 이름으로 말했을 때만 그 프로필에서 연다(`help("profiles")`).
- **한 번에 한 요청, 사람 속도로.** 탭 여러 개로 동시에 보내지 않는다. 같은 작업을 다시 보내는 것은 한 번까지.
- **사용자의 대화 목록을 건드리지 않는다.** 지우지도 이름을 바꾸지도 않는다. 내려받는 것은 방금 요청한 그림뿐이다.
- 이 방식은 사용자 본인 계정을 사용자 대신 화면으로 쓰는 것이다. 서비스가 자동 사용을 막는 신호(경고, 사람 확인의 반복)를 보이면 멈추고 사용자에게 알린다.

## 한 장에 무엇을 담나

| 시트 | 격자 | 담는 것 |
|---|---|---|
| 첫 시트 | 2x2 | 주인공 후보 3~4명. 앵커가 아직 없을 때. 사용자가 하나를 고르면 그게 앵커 |
| 출연진 | 3x2 | 1번 칸에 앵커, 나머지 5칸에 새 캐릭터·몹·동물 |
| 모션 | 3x2 | 1번 칸에 앵커, 나머지에 같은 캐릭터의 포즈 5개(걷기 4장 + 여분, 또는 공격 5장) |
| 소품 | 4x3 | 1번 칸에 앵커, 나머지 최대 11칸에 아이템·도구 |

칸이 작아지면 스프라이트가 흐려진다. 키 48px 캐릭터는 3x2까지, 한 장에 12개를 넘기지 않는다. 한 장 안의 스프라이트는 한 번에 그려져서 서로 스타일이 가장 잘 맞는다: 같이 등장할 것들은 같은 시트에 넣는다.

## 흐름

### 0. 작업 만들기

작은 JSON을 쓰고 `plan`을 돌린다. 프롬프트는 영어로 쓴다(모델이 더 잘 따른다).

```json
{"job": "cast1", "grid": "3x2", "anchor": "hero/knight",
 "cells": [
  {"id": "archer", "class": "hero", "prompt": "an archer with a green hood, a longbow and a quiver"},
  {"id": "slime", "class": "mob_small", "prompt": "a round blue slime monster with a happy face"},
  {"id": "knight", "class": "hero", "action": "walk", "frame": 0, "prompt": "walking, right foot forward touching the ground"}
 ]}
```

```bash
python3 "$S/scripts/gen.py" plan --spec art/gen/cast1.spec.json
```

`art/gen/cast1/`에 `template.png`(격자와 1번 칸의 앵커), `prompt.txt`, `job.json`이 생긴다. 템플릿을 열어 확인한다.

### 1. 어디로 보낼지

```bash
python3 "$S/scripts/gen.py" next
```

`{"provider": "chatgpt", "url": ...}`이면 그곳으로. `provider`가 null이고 종료 코드 3이면 두 곳 다 한도 소진이다: `wait_until` 시각을 사용자에게 알리고 멈춘다.

### 2. 열고 로그인 확인

TaskSpace 하나(`"pixel sheet <job>"`)를 만들고 그 주소로 간다. snapshot으로 로그인 상태를 본다. 로그인 버튼이 보이면 넘기고 멈춘다: "ego lite에서 ChatGPT에 로그인해 주세요. 끝나면 말씀해 주세요."

### 3. 첨부, 프롬프트, 전송

새 대화에서:

1. `template.png`를 첨부한다. 파일 입력이 이미 있으면 `page.setInputFiles`, 버튼을 눌러야 생기면 `page.waitForFileChooser`를 먼저 건다. 올라간 미리보기가 보일 때까지 기다린다.
2. 입력창에 `prompt.txt` 내용을 넣는다. 여러 줄이라 `page.keyboard.paste()`가 안전하다(`fill`이나 Enter가 섞인 입력은 중간에 전송될 수 있다).
3. ChatGPT는 그대로 전송한다. Gemini는 입력창 옆 도구에서 이미지 만들기를 켤 수 있으면 켠다.
4. 전송 직후 대화 주소가 바뀌면 적어 둔다. 세션이 끊겨도 이 주소로 돌아와 결과를 받는다.

```bash
python3 "$S/scripts/gen.py" mark --job cast1 --status sent --provider chatgpt --url "<대화 주소>"
```

2026-12-18에 이 기기에서 본 구조(바뀔 수 있으니 매번 snapshot으로 확인한다):

| | ChatGPT | Gemini |
|---|---|---|
| 입력창 | `textarea` (로그인 전 화면에서 `#mobile-composer-prompt`) | `div.ql-editor[contenteditable]`, 이름 "Gemini 프롬프트 입력" |
| 첨부 | `input[type=file][accept="image/*"]` | "업로드 및 도구" 버튼 → "파일 업로드" |

### 4. 그림이 나올 때까지 기다린다

생성에는 30초에서 몇 분이 걸린다. 한 번의 스크립트는 4분까지만 기다리고, 안 나왔으면 한 번 더 기다린다. 기다리는 조건은 "마지막 답변 안에 큰 그림이 있고, 생성 중 표시가 없다"이다.

```js
// 마지막 답변에서 큰 이미지를 찾는다. 템플릿 미리보기(내가 올린 것)는 사용자 말풍선에 있으니 제외한다.
const ready = await page.waitForFunction(() => {
  const imgs = [...document.querySelectorAll("img")].filter((i) => i.naturalWidth >= 700 && i.complete);
  const busy = document.querySelector('[aria-label*="Stop"], [aria-label*="중지"], [data-testid*="stop"]');
  return imgs.length > 0 && !busy;
}, undefined, { timeout: 240000 }).catch(() => false);
console.log({ ready }, await page.snapshot());
```

snapshot을 읽고 아래 중 무엇인지 판단한다. 문구는 바뀌므로 뜻으로 읽는다.

| 화면 | 할 일 |
|---|---|
| 답변에 그림이 있다 | 5번으로 |
| 한도 안내("한도에 도달", "limit", "나중에 다시", 풀리는 시각) | `gen.py mark --provider <곳> --exhausted-until <시각>` (시각이 없으면 `--hours 3`), 작업은 `--status pending`으로 되돌리고 1번부터 다시 |
| 그림 없이 글만 답했다 | 같은 대화에 "Generate the image now, following the template."을 한 번 보낸다. 그래도 없으면 실패로 적고 다음 곳 |
| 정책 거절 | 다시 보내지 않는다. 프롬프트를 사용자에게 보이고 묻는다 |
| 로그인·사람 확인·결제 화면 | 넘기고 멈춘다 |
| 8분이 지나도 아무것도 없다 | 대화 주소는 적혀 있다. 사용자에게 알리고 나중에 그 주소로 돌아온다 |

### 5. 내려받기

그림의 주소를 페이지에서 꺼내 페이지의 쿠키로 받는다. 막히면 그림의 내려받기 버튼을 누르고 `download` 이벤트로 받는다.

```js
const src = await page.evaluate(() => {
  const imgs = [...document.querySelectorAll("img")].filter((i) => i.naturalWidth >= 700);
  return imgs.at(-1)?.currentSrc ?? null;
});
await page.fetch(src, { saveAs: "/절대/경로/art/gen/cast1/raw-chatgpt.png" });
```

받은 파일을 직접 열어 본다. 격자대로 채워졌는지, 1번 칸의 앵커가 그대로인지.

```bash
python3 "$S/scripts/gen.py" mark --job cast1 --status downloaded --provider chatgpt --image art/gen/cast1/raw-chatgpt.png
```

### 6. 자르고 맞추고 검수한다

```bash
python3 "$S/scripts/gen.py" slice --job cast1 --image art/gen/cast1/raw-chatgpt.png --fit
python3 "$S/scripts/px.py" audit
python3 "$S/scripts/px.py" qa
```

`slice`는 배경을 지우고 덩어리마다 중심이 놓인 칸으로 나눈다. 돌아온 그림 속 앵커의 키를 재서 아트 픽셀 한 칸의 크기(`cell_px`)를 구하고, 그 값으로 모든 칸을 `fit`한다. `art/gen/<job>/slices.png`을 열어 잘못 잘린 것이 없는지 본다.

| slice 결과 | 할 일 |
|---|---|
| `missing`에 이름이 있다 | 그 칸이 비어 왔다. 빠진 것만 다음 시트에 다시 넣는다 |
| "앵커가 돌아온 그림에 없음" | 모델이 템플릿을 무시하고 새로 그렸다. 칸 크기는 자동으로 찾지만 스타일이 어긋났을 수 있다. QA에서 앵커와 견준다 |
| "앵커가 다시 그려졌거나 크기가 바뀜" | 측정된 칸 크기로 읽는다. 결과의 키가 계획과 다르면 `fit`이 경고한다 |
| fit의 "너무 세밀함" 경고 | 그 칸은 다음 시트에 "larger, simpler shapes, no small details"를 붙여 다시 |

QA까지 통과한 것만 게임에 넣는다. 통과하지 못한 칸은 모아서 다음 시트 하나로 다시 보낸다. 칸 하나 때문에 시트 전체를 다시 뽑지 않는다.

### 7. 끝내기

브라우저 일은 `task.finish({ keep: [] })`로 닫는다. 사용자에게 넘기고 멈춘 경우에는 닫지 않는다.

## 이어서 하기

세션이 바뀌어도 `python3 "$S/scripts/gen.py" status`가 모든 작업의 상태와 대화 주소, 두 곳의 한도 상태를 보여 준다.

- `sent`: 대화 주소로 돌아가 4번부터.
- `downloaded`: 6번부터.
- `pending`: 1번부터.

## 확인된 것과 아닌 것 (2026-12-18)

**Gemini는 실제로 한 장을 끝까지 돌렸다.** 3x2 템플릿(1번 칸에 기사 앵커, 새 스프라이트 5개)을 보내 받은 결과:

- 템플릿을 지켰다. 격자, 마젠타 배경, 1번 칸의 앵커가 그대로 돌아왔다. 돌아온 그림은 1248x832였고 앵커에서 잰 칸 크기는 4.898px(템플릿대로면 4.875px).
- 새 캐릭터 셋의 키가 46~47줄로 앵커(49줄)와 거의 같았다. 5칸 모두 잘렸고 `audit`은 전부 통과했다.
- **크기를 말로 시킨 것은 지켜지지 않았다.** "49% 키"로 시킨 슬라임이 61%로, "69%"로 시킨 늑대가 92%로 왔다. 크기가 중요한 것은 같은 크기의 것끼리 한 시트에 넣거나, 받은 뒤 라인업을 보고 다시 요청한다.
- **새 스프라이트의 픽셀이 앵커보다 잘게 그려졌다**(칸 일치 0.64 안팎, 앵커는 0.88). 그 탓에 궁수의 눈이 흐려졌다. 그 뒤 프롬프트에 "눈은 아트 픽셀 1~2개", "1번 칸보다 잘게 그리지 말 것"을 넣었는데, 이 문장의 효과는 아직 재지 못했다.
- 오른쪽 아래에 Gemini 워터마크(반짝이)가 찍힌다. 이번에는 자르기에서 떨어져 나갔다. 스프라이트와 겹치면 남을 수 있으니 마지막 칸은 `slices.png`에서 확인한다.

**Gemini는 스크립트 하나로 돈다.** 첨부부터 저장까지 한 번에 하고, 입력 상태가 기대와 다르면 아무것도 보내지 않고 멈춘다. 출력의 마지막 줄이 `saved`면 그림은 `<작업 폴더>/raw-gemini.png`에 있다. `stopped`면 이유와 화면의 글을 읽고 판단한다(한도, 거절, 로그아웃). 끝나면 출력에 나온 `taskSpaceId`의 space를 별도 스크립트에서 `finish`한다.

```bash
sed "s#__JOB_DIR__#$PWD/art/gen/<job>#g" "$S/scripts/web_gemini.mjs" | ego-browser nodejs
```

스크립트가 하는 조작(화면은 바뀔 수 있다. 실패하면 snapshot을 찍어 스크립트를 고친다):

| 단계 | 통한 방법 |
|---|---|
| 이미지 모드 | "업로드 및 도구" 버튼 → 메뉴의 "이미지 만들기" 체크. 켜졌는지는 주소가 `/image`인지로 본다(칩 이름은 매번 다르게 보였다) |
| 첨부 | `page.setInputFiles('input[type=file][accept^="image/"]', [template])`. 미리보기 `img`가 뜬다 |
| 프롬프트 | 입력창(`role:textbox[name="Gemini 프롬프트 입력"]`)을 누르고 `page.keyboard.paste(prompt)` |
| 전송 | `button[aria-label="메시지 보내기"]`. 전송 후 주소가 `/app/<id>`로 바뀐다: 이 주소를 적는다 |
| 완료 판단 | `generated-image img`가 생기고 중지 버튼이 없다. 3분 안에 나왔다 |
| 저장 | 그림 주소가 `blob:`이라 `page.fetch`는 실패한다. 페이지 안에서 캔버스에 그려 `toDataURL`로 꺼내 Node에서 파일로 쓴다. 그림의 "옵션 더보기" 메뉴에 "다운로드"도 있다(써 보지 않음) |

```js
const data = await page.evaluate(() => {
  const img = document.querySelector("generated-image img");
  const c = document.createElement("canvas");
  c.width = img.naturalWidth; c.height = img.naturalHeight;
  c.getContext("2d").drawImage(img, 0, 0);
  return c.toDataURL("image/png");
});
await (await import("node:fs/promises")).writeFile("/절대/경로/raw-gemini.png", Buffer.from(data.split(",")[1], "base64"));
```

**모션 시트도 한 장 돌렸다.** 같은 기사의 걷기 4프레임(접지, 교차, 접지, 교차)을 3x2 템플릿으로 요청한 결과:

- 40초 만에 나왔다. 4칸 모두 같은 기사로 그려졌고(투구, 방패, 칼 유지) 키는 49~50줄, 교차 프레임에서 몸이 1픽셀 올라갔다. `audit` 통과(캔버스와 발 높이 일치).
- **두 다리가 번갈아 나오지 않았다.** 0번과 2번, 1번과 3번의 실루엣이 97% 이상 겹쳐서 `qa`가 `half_cycle` 경고를 냈다. 사실상 2포즈 걸음이 두 번 반복된다. 앵커가 정면에 가까운 SD 체형이라 "왼발 앞"과 "오른발 앞"이 그림으로 구분되지 않는다. 옆모습 앵커로 다시 재 봐야 한다.
- **프레임마다 속이 조금씩 다시 그려진다.** 실루엣이 같은 0번과 2번도 픽셀은 61%만 같다. 재생하면 무늬가 미세하게 일렁인다. 같아야 할 프레임은 한 장만 받아 복사해 쓰는 편이 낫다(걷기는 접지 1장과 교차 1장을 받아 0,1,0,1로 쓰거나, 접지 2장만 따로 요청).
- 캐릭터 시트보다 픽셀이 앵커에 가깝게 나왔다(칸 일치 0.72~0.82).

**옆모습으로 한 번 더 돌렸다(생성 두 번).** 먼저 기사를 앵커로 "같은 기사의 옆모습"을 두 장 받아 하나를 골랐고, 그것을 앵커로 걷기 4프레임을 받았다.

- 옆모습 변환은 됐다. 같은 기사로 알아볼 수 있고 키도 49줄 그대로다. 다만 "완전한 옆모습"을 시켰는데 반쯤 돌아선 모습으로 왔다.
- 걷기는 정면 때보다 나아졌다. 접지 프레임은 다리를 벌리고 망토가 날리고, 교차 프레임은 다리를 모으고 몸이 2픽셀 올라간다. 걷는 것으로 읽힌다.
- **가까운 다리와 먼 다리의 교대는 여전히 구분되지 않는다.** 48px의 SD 체형은 다리가 3~4픽셀이라 그릴 자리가 없다. 0번과 2번은 사실상 같은 포즈다. 그리고 옆모습에서는 다리가 바뀌어도 실루엣이 같으므로 `half_cycle` 검사로는 교대를 증명할 수 없다. 확대해서 눈으로 본다.
- **"칼은 1번 칸 그대로"는 지켜지지 않았다.** 앵커는 칼을 세워 들었는데 걷기 4프레임은 모두 비스듬히 들었다(4프레임끼리는 같다). 정지 그림에서 걷기로 넘어갈 때 칼이 튄다. 걷기의 첫 프레임을 정지 그림으로 삼거나, 앵커를 걷기 자세에 맞춰 고르는 편이 낫다.
- 이 시험에서 프레임 정렬 문제를 찾아 고쳤다. 발 중심으로 맞추면 보폭이 넓은 프레임과 좁은 프레임 사이에 머리가 6px 흔들렸다. 이제 idle, walk, run 프레임은 머리 기준으로 맞추고(`fit --lock`), `qa`가 `head_sway`로 이 흔들림을 잡는다.

**ChatGPT도 한 장을 끝까지 돌렸다(2026-12-19).** Gemini 때와 같은 출연진 5종을 같은 템플릿으로 보냈다. 다만 프롬프트에는 그 사이 추가한 두 문장("눈은 아트 픽셀 1~2개", "1번 칸보다 잘게 그리지 말 것")이 들어 있어서, 아래 차이가 모델 때문인지 문장 때문인지는 가를 수 없다.

- 템플릿과 1번 칸 앵커를 지켰다. 돌아온 그림은 1535x1024로 템플릿과 거의 같은 크기였고(Gemini는 1248x832), 칸 크기는 5.939px(템플릿 6px).
- 전송 후 30초 안에 완성됐다. 처음 15초쯤에 미리보기가 뜨고 그림이 계속 바뀌므로, 같은 그림이 세 번 연속 보일 때까지 기다린다.
- 캐릭터 키 46~49줄. 눈이 또렷했다. 워터마크가 없다.
- 슬라임은 시킨 크기(49%)에 가까운 45%로 왔다. 늑대는 69%로 시켰는데 88%로 왔고, 왼쪽을 보고 있었다(방향 지시는 칸마다 따로 적는 편이 낫다).
- 5칸 모두 `audit`과 `qa`를 통과했다.

ChatGPT에서 통한 조작(스크립트 `scripts/web_chatgpt.mjs`는 이 단계들을 이은 것이고, 한 덩어리로는 아직 돌려 보지 않았다):

| 단계 | 통한 방법 |
|---|---|
| 로그인 확인 | 로그인 버튼이 보이면 로그아웃 상태. `task.handOff()`로 넘기고, 사용자가 끝냈다고 하면 `takeOverTaskSpace(id)`로 이어받는다 |
| 첨부 | `page.setInputFiles('css=input[type=file][accept="image/*"] >> nth=0', [template])`. "template.png 제거" 버튼이 생긴다 |
| 프롬프트 | `div[contenteditable="true"]`를 누르고 `page.keyboard.paste(prompt)` |
| 전송 | `button[aria-label="보내기"]`. 주소가 `/c/<id>`로 바뀐다 |
| 완료 판단 | `alt`가 "생성된 이미지"인 `img`의 주소가 세 번 연속 같고 중지 버튼이 없다 |
| 저장 | Gemini와 같다: 캔버스에 그려 `toDataURL` |

```bash
sed "s#__JOB_DIR__#$PWD/art/gen/<job>#g" "$S/scripts/web_chatgpt.mjs" | ego-browser nodejs
```

**게임 하나를 통째로 만들며 ChatGPT로 6장을 연달아 받았다(2026-12-19, `~/Documents/lampwick`).**

- 출연진, 주인공 모션, 적 모션, 보스, 소품, 배경. 한 장에 25~30초, 6장 모두 한 번에 쓸 수 있는 결과였고 다시 뽑은 것은 없다. 에셋 36개가 `audit`을 통과했다.
- `web_chatgpt.mjs`가 한 덩어리로 돌았다. 처음 두 번은 첨부 확인에서 멈췄다: 첨부가 `template.webp`, `template(1).png`로 표시돼서였고, 지금은 이름에 매이지 않게 본다. 멈췄을 때는 아무것도 보내지 않은 상태라 그 자리에서 이어 보내면 된다.
- 앵커 없는 첫 시트에서 시트 전체로 칸 크기를 찾으면 틀린다(55px로 나왔고 실제는 11px). 스프라이트마다 찾아 중앙값을 쓴다.
- 모션은 포즈 차이가 큰 것이 잘 나왔다: 칼을 뒤로 든 준비, 깊게 내디딘 찌르기, 무릎을 접은 점프, 창을 뒤로 뺀 준비와 내지른 찌르기, 주먹을 든 골렘과 내려찍은 골렘. "모음 포즈는 1픽셀 높게"는 그림에 반영되지 않아 `--dy -1`로 넣었다.
- 배경은 템플릿 없이 글만 보낸다(작업 폴더에 `prompt.txt`만 두면 스크립트가 첨부를 건너뛴다).

아직 확인하지 못한 것:

- 같은 프롬프트로 두 곳을 견주는 것.
- 한도 안내 화면을 실제로 만나지 못했다(한도 판별은 문구를 읽고 판단).
- 공격처럼 포즈 차이가 큰 모션. 다리가 긴(등신이 높은) 캐릭터의 걷기.
- 도구 자체는 가짜 응답으로도 시험했다: 크기를 바꾸고 흐리게 하고 JPEG로 저장한 시트를 왕복시켜 원본 픽셀과 99.2% 일치.
