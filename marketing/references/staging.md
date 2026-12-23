# ego lite에 탭으로 준비하기

승인된 글을 ego lite의 새 스페이스에 탭마다 채워 넣고, 사용자가 읽어 보고 게시만 누르면 되는 상태로 남긴다. 먼저 `ego-browser skill`을 실행해 지금 설치된 버전의 사용법을 읽는다. 아래 코드는 그 사용법의 API만 쓴다(Playwright가 아니다).

확인된 사실(ego lite 0.6.4, 2026-12-19):
- 스페이스 하나에 탭은 8개까지다. 넘으면 `Page budget reached` 오류가 난다.
- `task.finish({ keep: [...] })`로 남긴 탭은 입력한 내용이 그대로 남는다.
- 스크립트는 셸의 작업 폴더와 환경 변수를 물려받지 않는다. 파일은 절대 경로로 읽는다.

## 순서

### 1. 탭 열기

```bash
python3 "$S/scripts/mk.py" stage
ego-browser nodejs < /절대/경로/marketing/campaigns/<id>/stage-open-1.js
```

출력과 `stage-state-1.json`에 `spaceId`와 글마다의 탭(`p1`, `p2`...)과 지금 주소가 나온다. `want`와 `url`이 다르면 대개 로그인 화면으로 넘어간 것이다.

### 2. 로그인 확인

로그인이 필요한 탭을 전부 모은다. 하나라도 있으면 그 탭들은 건드리지 않고, 로그인된 탭부터 3단계를 끝낸 뒤 한 번에 넘긴다.

```js
const task = await taskSpace(SPACE_ID);
await task.handOff();
```

사용자에게 어느 탭(사이트 이름은 주소의 호스트로 말한다)에 로그인하면 되는지 알리고 이번 답을 끝낸다. 비밀번호를 입력하거나, 계정을 만들거나, 본인 인증을 대신하지 않는다. 사용자가 끝났다고 하면 `takeOverTaskSpace(SPACE_ID)`로 이어서 하고, 그 탭을 `compose_url`로 다시 이동한다. 계정이 아예 없는 곳은 준비하지 않고 사용자 할 일로 넘긴다.

### 3. 탭마다 글 넣기

한 탭씩 한다. 먼저 스냅샷으로 입력칸을 찾고, 다음 실행에서 넣는다.

```js
// 보기
const task = await taskSpace(SPACE_ID);
const page = task.page("p2");
console.log(await page.snapshot());
```

```js
// 넣기: 문구는 stage.json에서 읽는다. 다시 타이핑하지 않는다
const fs = await import("node:fs/promises");
const plan = JSON.parse(await fs.readFile("/절대/경로/stage.json", "utf8"));
const post = plan.posts["threads-1"];
const task = await taskSpace(SPACE_ID);
const page = task.page("p2");

// (가) 일반 입력칸(input, textarea)
await page.fill("@제목칸", post.title);
// (나) 서식 편집기(contenteditable): 눌러서 커서를 두고 넣는다
await page.click("@본문칸", { label: "본문 칸 선택" });
await page.keyboard.insertText(post.text);     // 줄바꿈이 깨지면 keyboard.paste(post.text)

// 그림이나 영상
if (post.media.length) await page.setInputFiles("input[type=file]", post.media);

// 확인: 입력칸을 다시 읽어 승인된 글과 같은지 본다
const got = await page.evaluate(() => {
  const el = document.querySelector('[contenteditable="true"], textarea');
  return el ? (el.value ?? el.innerText) : null;
});
const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
console.log({ same: norm(got) === norm(post.text), got });
console.log(await page.snapshot());
```

- `same`이 `false`면 무엇이 다른지 보고 고친다(줄바꿈이 사라짐, 태그가 자동 완성 목록에 걸림, 글자 수 초과로 잘림). 고칠 수 없으면 준비됐다고 하지 않는다.
- 파일 입력이 버튼을 눌러야 생기면 `page.waitForFileChooser()`를 먼저 걸고 누른다.
- 입력칸을 끝내 찾지 못하면, 스레드와 X는 글을 미리 채워 여는 주소가 있다(`threads.com/intent/post?text=`, `x.com/intent/tweet?text=`, 본문을 `encodeURIComponent`로 넣는다). 그림은 따로 붙여야 한다.
- 주소 미리보기 카드가 붙는 곳은 붙을 때까지 기다린 뒤 스냅샷으로 확인한다.
- 태그를 따로 넣는 곳(`tags_in_body: false`)은 `post.tags`를 태그 칸에 넣는다.
- 제목 칸, 게시판 선택, 말머리나 플레어처럼 글 말고도 골라야 하는 것이 있으면 `rules_note`대로 고른다. 모르겠으면 비워 두고 보고한다.
- 넣은 뒤 `python3 "$S/scripts/mk.py" mark <id> staged`.

### 4. 누르지 않는 것

게시, 등록, 올리기, 공유, Post, Publish, Submit, 약관 동의, 결제. 이 버튼들은 사용자가 직접 보고 누른다. 공개되지 않는 임시 저장(네이버 블로그의 저장, 유튜브 스튜디오의 초안)은 써도 된다. 임시 저장인지 게시인지 확실하지 않으면 누르지 않는다.

`first_comment`는 글이 올라간 뒤에야 달 수 있으므로 미리 넣지 못한다. 넘길 때 문구를 그대로 알려 준다.

### 5. 남기고 끝내기

```js
const task = await taskSpace(SPACE_ID);
await task.finish({ keep: ["p1", "p2", "p3"] });   // 준비된 탭 전부
```

로그인을 기다리며 `handOff()`로 넘긴 답에서는 `finish()`를 부르지 않는다. 글이 8개를 넘으면 `stage-open-2.js`는 첫 묶음을 사용자가 올린 뒤에 실행한다.

## 사이트별 주의

사이트 화면은 자주 바뀐다. 아래는 출발점이고, 실제 입력칸은 그때의 스냅샷으로 찾는다. 새로 알게 된 것은 여기에 적는다.

| 곳 | 주의 |
|---|---|
| 스레드 | 첫 화면의 작성 칸을 눌러야 편집기가 뜬다. 편집기는 contenteditable. 주제 태그는 `#`를 치면 목록이 뜨니 넣은 뒤 본문을 다시 읽어 확인한다 |
| X | `x.com/compose/post`가 작성 창이다. contenteditable. 글자 수를 넘기면 넘친 부분이 색으로 표시될 뿐 막지 않으니 `check`의 수를 믿는다 |
| 인스타그램 | 웹에는 임시 저장이 없어 탭을 닫으면 사라진다. 웹에서는 만들기 → 파일 선택이 먼저고, 캡션 칸은 그 다음 화면에 나온다. 파일을 올리고 자르기와 필터 화면을 "다음"으로 넘어가야 한다("공유하기"는 누르지 않는다) |
| 유튜브 스튜디오 | 만들기 → 동영상 업로드 → 파일. 제목과 설명을 넣고, 시청자층(아동용 여부)과 공개 범위는 사용자가 고르게 둔다. 올리는 중에는 초안으로 저장된다 |
| 네이버 블로그 | 편집기가 iframe 안에 있다. 스냅샷에서 iframe의 ref로 `scope: "subtree"` 스냅샷을 뜨고, 제목과 본문을 각각 눌러 넣는다. 긴 글은 `keyboard.paste()`가 낫다. "저장"은 임시 저장, "발행"은 게시다 |
| 네이버 카페 | 게시판과 말머리를 먼저 골라야 한다. 등급이 모자라면 글쓰기가 막힌다. 막히면 그대로 보고한다 |
| Reddit | `reddit.com/r/<이름>/submit`. 글 종류(글, 그림과 영상, 링크) 탭을 먼저 고른다. 플레어가 필수인 곳이 많다 |
| Hacker News, 긱뉴스 | 제목, 주소, 본문 칸이 있는 단순한 폼이라 `fill()`로 된다 |
| Product Hunt, itch.io | 여러 단계 폼이다. 칸마다 채우고 초안 저장까지만 한다 |

## 보고

끝나면 표로 알린다: 탭, 채널과 올릴 곳, 상태(준비됨, 로그인 필요, 못 넣음과 이유), 사용자가 할 일. 준비됐다고 말하는 탭은 입력칸을 다시 읽어 확인한 것만이다.
