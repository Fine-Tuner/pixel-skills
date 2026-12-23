# pixel-skills

직접 만든 Claude Code 스킬 모음입니다. 2D 픽셀 게임을 만들고, 밸런스를 맞추고, 알리는 일을 맡습니다.

| 스킬 | 하는 일 |
|---|---|
| `pixel-director` | 픽셀 에셋의 규격(크기, 팔레트, 외곽선, 모션)과 검수 |
| `pixel-cutscene` | 도트 컷신 연출과 출력 (프레임, MP4, GIF) |
| `game-balance` | 밸런스 수치 파일 설계와 시뮬레이션 |
| `balance-qa` | 실제 게임을 봇으로 병렬 실행해 밸런스 판정 |
| `progression-pacing` | 진행 속도와 업그레이드 간격 검사 |
| `marketing` | 홍보 채널 조사, 문구 작성, 게시 준비 |

`agents/pixel-qa-reviewer.md`는 `pixel-director`가 제3자 검수에 쓰는 에이전트입니다.

## 설치 (macOS, Linux)

```bash
git clone https://github.com/Fine-Tuner/pixel-skills.git ~/Documents/pixel-skills
~/Documents/pixel-skills/install.sh
python3 -m pip install -r ~/Documents/pixel-skills/requirements.txt
```

`install.sh`는 `~/.claude/skills`와 `~/.claude/agents`에 심볼릭 링크를 만들고, 이미 있는 다른 파일은 덮어쓰지 않습니다. 설치한 뒤 Claude Code 세션을 새로 엽니다.

Windows에서는 스킬 폴더 여섯 개를 `%USERPROFILE%\.claude\skills`에, 에이전트 파일을 `%USERPROFILE%\.claude\agents`에 복사합니다. Windows에서는 시험하지 않았습니다.

## 업데이트

```bash
git -C ~/Documents/pixel-skills pull
```

스킬을 새로 추가했다면 `install.sh`를 다시 실행합니다.

## 함께 필요한 것

- Python 3, `numpy`, `Pillow`: `pixel-director`, `pixel-cutscene`
- `ffmpeg`: `pixel-cutscene`의 영상 출력
- `ego-browser` 스킬과 ego lite 앱(별도 설치): `marketing`의 게시 준비, `pixel-director`의 웹 이미지 생성

문서에 나오는 `~/Documents/lampwick`, `~/Documents/cat-cafe` 같은 경로는 적용 사례이며, 이 저장소에는 들어 있지 않습니다.

## 라이선스

[MIT](LICENSE). 저작권 표시와 라이선스 문구를 남기면 누구나 쓰고, 고치고, 다시 배포할 수 있습니다.
