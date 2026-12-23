# pxcut 엔진 함수

`scripts/pxcut.py`. 의존성은 numpy, Pillow, 그리고 내보내기용 ffmpeg.

## 필름

| 함수 | 하는 일 |
| --- | --- |
| `Film(w=384, h=216, fps=24, ss=4, bars=0, palette_lock=0)` | 컷신 한 편. `bars` 는 레터박스 두께, `palette_lock=N` 은 전 프레임을 공통 N색으로 고정 |
| `@film.shot(이름, 프레임수, 메모)` | 숏 등록. 함수는 `(c, f, u)` 를 받는다 |
| `film.render(out, scale=5, gif_scale=2, mp4=True, gif=True, webm=False, sheet_every=6, only=None)` | `frames/`, `cutscene.mp4`, `cutscene.gif`, `sheet.png`, `timeline.json`, 그리고 QA용 `rig.json`, `bones.png`, `review/` |
| `film.still(이름, f, scale=3, path=)` | 한 장 |
| `film.strip(이름, [프레임...], path, scale=2, cols=4)` | 여러 프레임을 나란히 |
| `python3 pxcut.py qa <out>` | 인체(관절) 검사와 화면 검사(숏별 길이, 색 수, 움직임, 정지, 번쩍임)의 표와 경고 |

## 시간

| 함수 | 하는 일 |
| --- | --- |
| `key(t, [(시각, 값[, 이징])...])` | 키프레임 보간. 값은 숫자, 튜플, 딕셔너리. 이징은 그 키에 도착하는 구간에 적용 |
| 이징 | `lin`, `in`, `out`, `io`, `snap`(빠르게 도착), `back`(지나쳤다 돌아옴), `antic`(반대로 당겼다 출발), `hold`(끝에서 점프) |
| `on(f, n=2)` | n프레임 단위로 끊기 |
| `shake(f, f0, amp, dur, seed)` | 줄어드는 정수 픽셀 흔들림 `(dx, dy)` |
| `rnd(*seed)` | 결정적 난수 0..1 |
| `burst(seed, n, age, speed, gravity, drag, life, ang, origin)` | 폭발 입자 `[(x, y, 수명비율, 번호)]` |

## 경로(다각형)

`ell(cx, cy, rx, ry, rot)`, `rect(x, y, w, h)`, `quad(점...)`, `blob(점들, seg)`(점을 지나는 부드러운 곡선), `capsule(p0, p1, r0, r1)`(가늘어지는 막대), `limb(점들, 반지름들)`, `wedge(cx, cy, a0, a1, r0, r1)`(부채꼴 띠), `ik2(어깨, 손, l1, l2, bend)`(팔꿈치 위치).

## 캔버스

| 함수 | 하는 일 |
| --- | --- |
| `c.camera(cx, cy, zoom, rot)` | 월드의 (cx, cy) 를 화면 중앙에 |
| `with c.xf(tx, ty, rot, sx, sy, pivot):` | 파츠 변환(중첩 가능) |
| `c.limb2(이름, 어깨, 손, l1, l2, bend, kind="arm", body=)` | 2관절 IK. `(팔꿈치, 실제 손 위치)` 를 돌려주고 관절을 QA용으로 기록한다. 닿지 않으면 닿는 데까지만 |
| `c.limb_mark(이름, 어깨, 팔꿈치, 손)` | IK 없이 자리를 정한 팔다리의 관절 기록. QA 대상이 된다 |
| `with c.part("이름.upper"):` | 이 안에서 그린 픽셀에 부위 태그를 붙인다(`.upper` 맨 위팔, `.sleeve` 위팔을 덮는 옷, `.fore`, `.hand`). QA 가 가려진 뒤 보이는 길이와 굵기를 잰다 |
| `c.hold(이름, 각도)` | 그 팔이 쥔 물건의 축 방향 기록(아래팔과의 각도 검사) |
| `c.head_mark(꼭대기, 턱)` | 머리 높이 기록(팔 길이 비례 검사) |
| `c.fill(경로나 마스크, 색, clip=, alpha=, mode="normal"/"add")` | 칠하고 마스크를 돌려준다 |
| `c.mask(경로)` | 칠하지 않고 마스크만 |
| `c.shade(m, dx, dy, 색, clip=, alpha=, mode=)` | 마스크의 (dx, dy) 쪽 가장자리 띠를 칠한다 |
| `c.edge(m, dx, dy)`, `c.shift(m, dx, dy)`, `c.grow(m, r)`, `c.outline(m, 색)` | 마스크 연산 |
| `c.line(점들, 색, width, clip)` | 1x 격자에 바로 긋는 선. 줌이 크면 굵어진다 |
| `c.dot(x, y, 색, size)` | 점(입자) |
| `c.stamp(이미지, x, y, anchor, flip, k)` | 이미 픽셀로 된 그림 얹기(정수 위치, 정수 배율) |
| `c.layer()` / `c.comp(lay, alpha, dx, dy, mode, outline=, flat=)` | 레이어와 합성. `flat` 은 단색 실루엣, `outline` 은 1px 테두리 |
| `c.radial(cx, cy, rx, ry, screen=)`, `c.linear(x0, y0, x1, y1)` | 0..1 필드 |
| `c.ramp(필드, [색...], dither, clip)` | 필드를 색 계단으로 |
| `c.light(필드, 색, strength, steps, dither)` | 가산 조명 |
| `c.dark(필드, 색, strength)` | 어둠(비네트) |
| `c.glow(m, 색, r, strength)` | 마스크 주변 광채 |
| `c.flash(색, alpha)`, `c.tint(색, alpha)`, `c.impact(어두운색, 밝은색, thr)`, `c.iris(cx, cy, r, 색)` | 화면 효과 |
| `c.speedlines(cx, cy, n, seed, c, r0, r1, width)`, `c.rays(cx, cy, n, phase, c, r0, r1, duty)` | 집중선, 빛줄기 |
| `c.text(글, x, y, size, c, font, anchor, outline, shadow, scale)` | 1비트 글자(화면 좌표) |
| `c.shake = (dx, dy)`, `c.bars = n` | 후처리: 화면 이동, 레터박스 |

글꼴은 `font=` 에 경로를 주거나, 없으면 기기에 있는 한글 글꼴을 찾아 쓴다. 픽셀 글꼴(Galmuri 등)이 있으면 그 경로를 넘긴다.
