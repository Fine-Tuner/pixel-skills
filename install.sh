#!/usr/bin/env bash
# 이 저장소의 스킬과 에이전트를 ~/.claude 에 심볼릭 링크로 연결한다.
# 이미 다른 것이 있으면 덮어쓰지 않고 건너뛴다. 여러 번 실행해도 된다.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
base="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
skipped=0

link() {
  local src="$1" dst="$2"
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then
    echo "그대로  $dst"
  elif [ -e "$dst" ] || [ -L "$dst" ]; then
    echo "건너뜀  $dst (이미 다른 것이 있음)"
    skipped=1
  else
    ln -s "$src" "$dst"
    echo "연결    $dst"
  fi
}

mkdir -p "$base/skills" "$base/agents"
for f in "$root"/*/SKILL.md; do
  d="$(dirname "$f")"
  link "$d" "$base/skills/$(basename "$d")"
done
for f in "$root"/agents/*.md; do
  link "$f" "$base/agents/$(basename "$f")"
done

python3 -c 'import numpy, PIL' 2>/dev/null || echo "안내: numpy와 Pillow가 필요합니다. python3 -m pip install -r \"$root/requirements.txt\""
command -v ffmpeg >/dev/null || echo "안내: pixel-cutscene의 영상 출력에는 ffmpeg가 필요합니다."
if [ "$skipped" = 1 ]; then
  echo "건너뛴 항목은 직접 확인한 뒤 옮기고 다시 실행하세요."
fi
