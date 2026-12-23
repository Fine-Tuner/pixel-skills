#!/usr/bin/env python3
"""mk.py - 마케팅 캠페인 파일(campaign.json)을 만들고, 검사하고, 검토 화면을 띄우고,
ego lite에 올릴 준비물(stage.json)을 만든다. 표준 라이브러리만 쓴다.

  mk.py init --name "이름" --url https://... --kind service|game [--id launch]
  mk.py schema                      글 하나의 필드 예시
  mk.py channels                    등록된 채널과 한도
  mk.py check   [-c 캠페인폴더]      한도, 규칙, 근거, 재탕 문구 검사 (FAIL이면 종료 코드 1)
  mk.py review  [-c 캠페인폴더]      검토 화면(로컬 서버). 사용자가 "검토 끝내기"를 누르면 끝난다
  mk.py status  [-c 캠페인폴더]      글마다 상태
  mk.py stage   [-c 캠페인폴더]      승인된 글만 모아 stage.json과 탭 여는 스크립트를 만든다
  mk.py approve ID... | --all       사용자가 대화에서 승인한다고 말했을 때만
  mk.py mark ID 상태 [--url 주소]    staged / posted / skipped 등으로 표시
  mk.py card --out a.png --title "..." [--sub ...] [--image shot.png]   1080x1350 카드 한 장

캠페인 폴더를 주지 않으면 ./marketing/campaigns 아래에서 이름순 마지막 폴더를 쓴다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import html
import http.server
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHANNELS_FILE = HERE.parent / "data" / "channels.json"
PAGE_BUDGET = 8  # ego lite: 스페이스 하나에 탭 8개까지

STATUSES = ["draft", "approved", "revise", "skipped", "staged", "posted"]
STATUS_KO = {
    "draft": "검토 전",
    "approved": "승인",
    "revise": "수정 요청",
    "skipped": "제외",
    "staged": "탭에 준비됨",
    "posted": "올림",
}

# 근거 없이 쓰면 신뢰를 깎는 말. claims에 근거가 있으면 통과한다.
HYPE = [
    "최초", "유일", "1위", "최고의", "완벽", "100%", "무조건", "역대급", "혁신적", "혁신",
    "압도적", "끝판왕", "대박", "획기적",
    "revolutionary", "game-changer", "game changer", "best-in-class", "world's first",
    "the best", "#1", "ultimate", "cutting-edge", "seamless", "effortless",
]
# 광고·기계 번역 같은 인상을 주는 말투. 경고만 한다.
STIFF = [
    "소개합니다", "선보입니다", "여러분", "지금 바로", "놓치지 마세요", "만나보세요",
    "경험해 보세요", "경험해보세요", "단순한", "그 이상", "새로운 차원",
    "excited to announce", "thrilled to", "i'm excited", "we're excited", "introducing",
    "look no further", "say goodbye to", "take your", "to the next level", "unleash", "elevate",
]
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
TAG_RE = re.compile(r"(?<![\w&])#([\w가-힣]+)")
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\U0001F900-\U0001F9FF]"
)


# ---------------------------------------------------------------- 파일

def die(msg: str, code: int = 2):
    print(f"mk: {msg}", file=sys.stderr)
    sys.exit(code)


def load_channels() -> dict:
    try:
        data = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        die(f"채널 파일이 없다: {CHANNELS_FILE}")
    return data["channels"]


def find_campaign(arg: str | None) -> Path:
    if arg:
        p = Path(arg).expanduser().resolve()
        if p.is_file():
            p = p.parent
        if not (p / "campaign.json").exists():
            die(f"campaign.json이 없다: {p}")
        return p
    root = Path.cwd() / "marketing" / "campaigns"
    if not root.is_dir():
        die("marketing/campaigns 폴더가 없다. 제품 폴더에서 `mk.py init`을 먼저 실행하거나 -c로 폴더를 준다.")
    dirs = sorted(d for d in root.iterdir() if (d / "campaign.json").exists())
    if not dirs:
        die("캠페인이 없다. `mk.py init`을 먼저 실행한다.")
    return dirs[-1]


def load_campaign(cdir: Path) -> dict:
    try:
        return json.loads((cdir / "campaign.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"campaign.json을 읽을 수 없다: {e}")


_save_lock = threading.Lock()


def save_campaign(cdir: Path, data: dict):
    with _save_lock:
        tmp = cdir / "campaign.json.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(cdir / "campaign.json")


# ---------------------------------------------------------------- 글 조립과 세기

def x_len(s: str) -> int:
    """X의 가중치 글자 수. 한글, 한자, 이모지는 2, 주소는 길이와 상관없이 23."""
    s = URL_RE.sub("x" * 23, s)
    n = 0
    for ch in s:
        c = ord(ch)
        light = c <= 0x10FF or 0x2000 <= c <= 0x200D or 0x2010 <= c <= 0x201F or 0x2032 <= c <= 0x2037
        n += 1 if light else 2
    return n


def count(s: str, how: str) -> int:
    return x_len(s) if how == "x" else len(s)


def tracked_link(camp: dict, post: dict) -> str:
    base = post.get("link") or camp.get("product", {}).get("url", "")
    if not base:
        return ""
    mode = camp.get("campaign", {}).get("track", "ref")
    if mode == "none":
        return base
    src = re.sub(r"[^a-z0-9_-]+", "-", (post.get("ref") or post.get("channel", "")).lower()).strip("-")
    if mode == "utm":
        q = {"utm_source": src, "utm_medium": "social", "utm_campaign": camp.get("campaign", {}).get("id", "launch")}
    else:
        q = {"ref": src}
    parts = urllib.parse.urlsplit(base)
    old = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query = urllib.parse.urlencode(old + [(k, v) for k, v in q.items() if k not in dict(old)])
    return urllib.parse.urlunsplit(parts._replace(query=query))


def channel_of(post: dict, channels: dict) -> dict:
    base = dict(channels.get(post.get("channel", ""), {}))
    base.update(post.get("limits") or {})
    base.setdefault("name", post.get("channel", "?"))
    base.setdefault("count", "chars")
    return base


def tags_line(post: dict) -> str:
    tags = [t.lstrip("#").strip() for t in post.get("tags") or [] if t.strip()]
    return " ".join("#" + t.replace(" ", "") for t in tags)


def final_fields(camp: dict, post: dict, ch: dict) -> dict:
    """탭에 실제로 넣을 글. {link}는 추적 주소로 바뀌고, 태그는 채널에 따라 본문 끝에 붙는다."""
    link = tracked_link(camp, post)

    def sub(s):
        return (s or "").replace("{link}", link).strip()

    body = sub(post.get("body"))
    tl = tags_line(post)
    if tl and ch.get("tags_in_body", True):
        present = {t.lower() for t in TAG_RE.findall(body)}
        missing = [t for t in tl.split() if t[1:].lower() not in present]
        if missing:
            body = body + ("\n\n" if body else "") + " ".join(missing)
    return {
        "title": sub(post.get("title")),
        "body": body,
        "first_comment": sub(post.get("first_comment")),
        "tags": tl,
        "link": link,
    }


def content_hash(post: dict) -> str:
    blob = json.dumps(
        [post.get("title", ""), post.get("body", ""), post.get("first_comment", ""),
         post.get("tags") or [], post.get("media") or [], post.get("link", "")],
        ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 검사

def check_post(camp: dict, post: dict, channels: dict, cdir: Path) -> dict:
    ch = channel_of(post, channels)
    f = final_fields(camp, post, ch)
    fails, warns = [], []
    pid = post.get("id", "?")
    known = post.get("channel") in channels

    if not post.get("id"):
        fails.append("id가 없다")
    if post.get("status", "draft") not in STATUSES:
        fails.append(f"모르는 상태: {post.get('status')}")
    if not known and not post.get("limits"):
        warns.append("등록되지 않은 채널이다. 글자 수 한도를 확인해서 limits에 적는다")
    if not post.get("place"):
        fails.append("place(올릴 곳: 내 계정, 게시판 이름 등)가 없다")
    if not post.get("compose_url"):
        fails.append("compose_url(글쓰기 화면 주소)이 없다")
    if not (post.get("why") or "").strip():
        fails.append("why(이 채널을 고른 이유: 누가 거기 있는가)가 없다")

    # 길이
    body_max = ch.get("body_max") or 0
    blen = count(f["body"], ch["count"])
    if not f["body"] and not ch.get("body_optional"):
        fails.append("본문이 비었다")
    if body_max and blen > body_max:
        fails.append(f"본문 {blen}/{body_max} 초과")
    title_max = ch.get("title_max") or 0
    tlen = count(f["title"], ch["count"]) if f["title"] else 0
    if ch.get("title_required") and not f["title"]:
        fails.append("제목이 없다")
    if title_max and tlen > title_max:
        fails.append(f"제목 {tlen}/{title_max} 초과")
    if f["first_comment"] and body_max and count(f["first_comment"], ch["count"]) > body_max:
        fails.append("첫 댓글이 본문 한도를 넘는다")

    # 태그
    all_tags = {t.lower() for t in TAG_RE.findall(f["body"])} | {
        t.lstrip("#").lower() for t in post.get("tags") or [] if t.strip()}
    if ch.get("tags_max") is not None and len(all_tags) > ch["tags_max"]:
        fails.append(f"해시태그 {len(all_tags)}개, 이 채널 한도는 {ch['tags_max']}개")
    elif ch.get("tags_best") is not None and len(all_tags) > ch["tags_best"]:
        warns.append(f"해시태그 {len(all_tags)}개, 이 채널은 {ch['tags_best']}개 이하가 낫다")

    # 자산
    media = post.get("media") or []
    for m in media:
        if not (cdir / m).exists() and not Path(m).expanduser().exists():
            fails.append(f"파일이 없다: {m}")
    need = ch.get("media", "optional")
    if need == "required" and not media:
        fails.append("이 채널은 이미지나 영상 없이는 올릴 수 없다")
    elif need == "video" and not any(str(m).lower().endswith((".mp4", ".mov", ".webm")) for m in media):
        fails.append("이 채널은 영상 파일이 있어야 한다")
    elif need == "optional" and not media and ch.get("group") == "own":
        warns.append("그림이나 영상이 없다. 화면 캡처 한 장이라도 붙이면 반응이 달라진다")

    # 링크
    raw_urls = URL_RE.findall((post.get("body") or "") + " " + (post.get("title") or ""))
    prod = camp.get("product", {}).get("url", "")
    if prod and any(u.rstrip("/").startswith(prod.rstrip("/")) for u in raw_urls):
        warns.append("제품 주소를 직접 적었다. {link}로 적어야 어디서 왔는지 셀 수 있다")
    policy = ch.get("link", "ok")
    in_body = "{link}" in (post.get("body") or "")
    if policy == "profile" and in_body:
        warns.append("이 채널은 본문 링크가 눌리지 않는다. 프로필 링크로 안내하고 본문에서는 뺀다")
    if policy == "comment" and in_body:
        warns.append("이 채널은 본문에 링크가 있으면 덜 퍼지는 편이다. first_comment로 옮기는 것을 검토한다")
    if policy == "field" and in_body and ch.get("title_required"):
        warns.append("이 채널은 주소 칸이 따로 있다. 본문에 다시 넣을 필요가 있는지 본다")
    if not in_body and "{link}" not in (post.get("first_comment") or "") and policy in ("ok", "comment") \
            and not post.get("no_link"):
        warns.append("링크가 어디에도 없다. 일부러 뺐다면 no_link: true")

    # 커뮤니티 규칙
    if ch.get("rules") == "required" or (not known and post.get("group") != "own"):
        if not post.get("rules_url"):
            fails.append("rules_url(규칙을 확인한 주소)이 없다. 규칙을 읽지 않은 커뮤니티에는 올리지 않는다")
        if not (post.get("rules_note") or "").strip():
            fails.append("rules_note(홍보 글 규칙 요약과 이 글이 지키는 방식)가 없다")

    # 말
    text_all = " ".join([post.get("title") or "", post.get("body") or "", post.get("first_comment") or ""])
    low = text_all.lower()
    for w in camp.get("banned") or []:
        if w and w.lower() in low:
            fails.append(f"쓰지 않기로 한 말: {w}")
    proven = " ".join(c.get("text", "") for c in camp.get("claims") or [] if c.get("proof")).lower()
    hype = [w for w in HYPE if w.lower() in low and w.lower() not in proven]
    if hype:
        warns.append("근거 없는 큰소리: " + ", ".join(hype))
    stiff = [w for w in STIFF if w.lower() in low]
    if stiff:
        warns.append("광고 같은 말투: " + ", ".join(stiff))
    if re.search(r"\{(?!link\})[^{}\n]{0,40}\}|TODO|XXX|\[.*?(입력|여기|작성).*?\]", text_all):
        fails.append("채우지 않은 자리(TODO, {..}, [여기에..])가 남았다")
    emo = len(EMOJI_RE.findall(text_all))
    if emo > 3:
        warns.append(f"이모지 {emo}개. 많으면 광고로 읽힌다")
    if (post.get("lang") or "ko") != "ko" and not (post.get("gloss") or "").strip():
        warns.append("한국어가 아닌 글인데 gloss(한국어 뜻)가 없다. 검토하는 사람이 내용을 확인할 수 없다")
    if not (post.get("when") or "").strip():
        warns.append("when(올릴 때)이 없다")

    # 승인 뒤 변경
    if post.get("status") in ("approved", "staged") and post.get("approved_hash") \
            and post["approved_hash"] != content_hash(post):
        fails.append("승인된 뒤에 문구가 바뀌었다. 다시 검토를 받아야 한다")
    if post.get("status") in ("approved", "staged") and not post.get("approved_hash"):
        fails.append("검토 화면을 거치지 않고 승인으로 표시됐다")

    return {
        "id": pid, "channel": ch["name"], "fails": fails, "warns": warns,
        "body_len": blen, "body_max": body_max, "title_len": tlen, "title_max": title_max,
        "tags": len(all_tags), "tags_max": ch.get("tags_max"), "tags_best": ch.get("tags_best"),
        "final": f, "count": ch["count"],
    }


def check_all(camp: dict, channels: dict, cdir: Path) -> tuple[list, list, list]:
    posts = camp.get("posts") or []
    results = [check_post(camp, p, channels, cdir) for p in posts]
    gfails, gwarns = [], []
    prod = camp.get("product", {})
    for key, label in (("name", "제품 이름"), ("url", "제품 주소"), ("one_liner", "한 줄 설명"), ("audience", "누구를 위한 것인지")):
        if not (prod.get(key) or "").strip():
            gfails.append(f"product.{key}({label})가 비었다")
    ids = [p.get("id") for p in posts]
    for d in sorted({i for i in ids if ids.count(i) > 1 and i}):
        gfails.append(f"id가 겹친다: {d}")
    if not posts:
        gfails.append("글이 하나도 없다")
    # 재탕 문구
    live = [p for p in posts if p.get("status") != "skipped" and (p.get("body") or "").strip()]
    for i in range(len(live)):
        for j in range(i + 1, len(live)):
            a, b = live[i], live[j]
            if (a.get("lang") or "ko") != (b.get("lang") or "ko"):
                continue
            r = difflib.SequenceMatcher(None, a["body"], b["body"]).ratio()
            if r >= 0.8 and min(len(a["body"]), len(b["body"])) > 40:
                gwarns.append(f"{a.get('id')}와 {b.get('id')}의 본문이 {r:.0%} 같다. 채널마다 그 곳의 말로 다시 쓴다")
    for c in camp.get("claims") or []:
        if not (c.get("proof") or "").strip():
            gwarns.append(f"근거가 없는 주장: {c.get('text')}")
    active = [p for p in posts if p.get("status") != "skipped"]
    if len(active) > PAGE_BUDGET:
        gwarns.append(f"글이 {len(active)}개다. 탭은 한 번에 {PAGE_BUDGET}개까지라 나눠서 준비하게 된다. 반응을 챙길 수 있는 만큼만 남기는 편이 낫다")
    return results, gfails, gwarns


def cmd_check(args):
    cdir = find_campaign(args.campaign)
    camp, channels = load_campaign(cdir), load_channels()
    results, gfails, gwarns = check_all(camp, channels, cdir)
    nf = len(gfails) + sum(len(r["fails"]) for r in results)
    nw = len(gwarns) + sum(len(r["warns"]) for r in results)
    print(f"캠페인: {cdir}")
    for m in gfails:
        print(f"  FAIL  {m}")
    for m in gwarns:
        print(f"  WARN  {m}")
    for r, p in zip(results, camp.get("posts") or []):
        size = f"{r['body_len']}/{r['body_max']}" if r["body_max"] else f"{r['body_len']}자"
        if r["title_max"]:
            size += f", 제목 {r['title_len']}/{r['title_max']}"
        mark = "FAIL" if r["fails"] else ("WARN" if r["warns"] else "OK  ")
        print(f"\n{mark}  {r['id']}  [{r['channel']} / {p.get('place', '')}]  {size}  상태: {STATUS_KO.get(p.get('status', 'draft'), '?')}")
        for m in r["fails"]:
            print(f"      FAIL  {m}")
        for m in r["warns"]:
            print(f"      WARN  {m}")
    print(f"\n결과: FAIL {nf}, WARN {nw}, 글 {len(results)}개")
    if nf:
        print("FAIL이 남아 있으면 검토에 올리지 않는다.")
    sys.exit(1 if nf else 0)


# ---------------------------------------------------------------- init, schema, channels, status, mark

BRIEF = """# {name} 마케팅 브리프

캠페인마다 다시 쓰지 않는다. 사실이 바뀌면 여기를 고친다. 비워 둔 칸은 추측으로 채우지 않는다.

- 주소: {url}
- 종류: {kind}
- 한 줄 설명(처음 듣는 사람이 이해하는 말로):
- 누구를 위한 것인가(나이, 상황, 어떤 순간에 필요한가):
- 그 사람이 지금 쓰는 대안과 그 불편:
- 이 제품이 그보다 나은 점 하나:
- 증거(화면, 영상, 숫자, 실제 사용 장면):
- 써 보는 데 드는 것(가입, 설치, 결제, 시간):
- 만든 사람과 만든 이유(커뮤니티 글에서 쓴다):
- 하면 안 되는 말(법, 신뢰, 사실이 아닌 것):
- 계정(어느 채널에 계정이 있고 얼마나 됐는가):
- 이번에 바라는 결과와 재는 방법:
"""

EXAMPLE_POST = {
    "id": "threads-1",
    "channel": "threads",
    "place": "내 계정",
    "compose_url": "https://www.threads.com/",
    "why": "택시를 자주 타는 20~30대 직장인이 출퇴근 불만을 올리는 곳",
    "when": "평일 저녁 8시쯤, 다른 글보다 먼저",
    "lang": "ko",
    "title": "",
    "body": "본문. 제품 주소는 {link}로 적는다.",
    "first_comment": "",
    "tags": [],
    "media": ["assets/home.png"],
    "gloss": "",
    "rules_url": "",
    "rules_note": "",
    "note": "",
    "status": "draft",
}


def cmd_init(args):
    root = Path.cwd() / "marketing"
    root.mkdir(exist_ok=True)
    brief = root / "brief.md"
    if not brief.exists():
        brief.write_text(BRIEF.format(name=args.name, url=args.url, kind=args.kind), encoding="utf-8")
        print(f"만듦: {brief}")
    cid = f"{dt.date.today().isoformat()}-{args.id}"
    cdir = root / "campaigns" / cid
    if (cdir / "campaign.json").exists():
        die(f"이미 있다: {cdir}")
    (cdir / "assets").mkdir(parents=True)
    camp = {
        "product": {"name": args.name, "url": args.url, "kind": args.kind, "one_liner": "", "audience": "",
                    "langs": ["ko"]},
        "campaign": {"id": cid, "goal": "", "track": "ref"},
        "claims": [],
        "banned": [],
        "passed": [],
        "posts": [],
    }
    save_campaign(cdir, camp)
    log = root / "log.md"
    if not log.exists():
        log.write_text("# 올린 글과 결과\n\n| 날짜 | 캠페인 | 채널 | 글 주소 | 24시간 뒤 | 배운 것 |\n|---|---|---|---|---|---|\n",
                       encoding="utf-8")
    print(f"만듦: {cdir / 'campaign.json'}")
    print("다음: brief.md를 채우고, 채널을 조사해 posts를 쓴다. 글 필드는 `mk.py schema`.")


def cmd_schema(_args):
    print(json.dumps(EXAMPLE_POST, ensure_ascii=False, indent=2))
    print("""
필드:
  channel       data/channels.json의 키. 없는 곳이면 아무 이름이나 쓰고 limits에 한도를 적는다
                예: "limits": {"body_max": 2000, "title_max": 100, "title_required": true, "rules": "required"}
  place         올릴 곳. "내 계정", "r/indiegames", "디스콰이엇 프로덕트"
  compose_url   글쓰기 화면 주소
  why           그 채널을 고른 이유. 누가 거기 있는지
  when          올릴 때와 순서
  body          본문. {link}는 어디서 왔는지 셀 수 있는 주소로 바뀐다
  first_comment 올린 뒤 바로 다는 첫 댓글(링크를 본문에서 빼는 채널)
  tags          해시태그. 채널에 따라 본문 끝에 붙거나 따로 넣는다
  media         캠페인 폴더 기준 파일 경로
  gloss         한국어가 아닌 글의 한국어 뜻(검토용, 올라가지 않는다)
  rules_url, rules_note   커뮤니티 규칙을 확인한 주소와 요약
  note          사용자가 검토 화면에서 남기는 메모
  status        draft, approved, revise, skipped, staged, posted (승인은 검토 화면에서만)
  link, ref, no_link, limits   기본값을 바꿀 때만""")


def cmd_channels(_args):
    ch = load_channels()
    for k, v in ch.items():
        size = f"본문 {v.get('body_max') or '-'}" + (f", 제목 {v['title_max']}" if v.get("title_max") else "")
        tag = f", 태그 {v['tags_max']}개까지" if v.get("tags_max") is not None else ""
        print(f"{k:16} {v.get('name', ''):14} {v.get('group', ''):10} {size}{tag}  자산:{v.get('media', 'optional')} 링크:{v.get('link', 'ok')}"
              + ("  규칙확인필수" if v.get("rules") == "required" else ""))


def cmd_status(args):
    cdir = find_campaign(args.campaign)
    camp = load_campaign(cdir)
    print(f"캠페인: {cdir}")
    for p in camp.get("posts") or []:
        line = f"  {STATUS_KO.get(p.get('status', 'draft'), '?'):8} {p.get('id', '?'):20} {p.get('place', '')}"
        if p.get("note"):
            line += f"   메모: {p['note']}"
        if p.get("posted_url"):
            line += f"   {p['posted_url']}"
        print(line)


def cmd_mark(args):
    cdir = find_campaign(args.campaign)
    camp = load_campaign(cdir)
    if args.status == "approved":
        die("승인은 사용자가 검토 화면에서 한다. 사용자가 대화에서 승인했다면 `mk.py approve ID`.")
    if args.status not in STATUSES:
        die(f"상태는 {', '.join(STATUSES)} 중 하나")
    for p in camp.get("posts") or []:
        if p.get("id") == args.id:
            if args.status in ("staged", "posted") and (
                    not p.get("approved_hash") or p["approved_hash"] != content_hash(p)):
                die("승인된 문구와 다르다. 다시 검토를 받는다.")
            p["status"] = args.status
            if args.url:
                p["posted_url"] = args.url
            if args.status == "posted":
                p["posted_at"] = dt.datetime.now().isoformat(timespec="minutes")
            save_campaign(cdir, camp)
            print(f"{args.id}: {STATUS_KO[args.status]}")
            return
    die(f"그런 id가 없다: {args.id}")


def cmd_approve(args):
    """사용자가 대화에서 승인한다고 말했을 때만 쓴다. 검토 화면의 승인과 같은 표시를 남긴다."""
    cdir = find_campaign(args.campaign)
    camp, channels = load_campaign(cdir), load_channels()
    ids = set(args.ids)
    done = 0
    for p in camp.get("posts") or []:
        if p.get("id") not in ids and not args.all:
            continue
        if p.get("status") in ("skipped", "staged", "posted"):
            continue
        before = p.get("status", "draft")
        p["status"] = "draft"
        p.pop("approved_hash", None)
        chk = check_post(camp, p, channels, cdir)
        if chk["fails"]:
            p["status"] = "draft" if before == "approved" else before
            print(f"승인 안 됨(FAIL): {p.get('id')}: {'; '.join(chk['fails'])}")
            continue
        p["status"] = "approved"
        p["approved_hash"] = content_hash(p)
        p["approved_at"] = dt.datetime.now().isoformat(timespec="minutes")
        p["approved_via"] = "chat"
        done += 1
        print(f"승인: {p.get('id')}")
    save_campaign(cdir, camp)
    if not done:
        sys.exit(1)


# ---------------------------------------------------------------- stage

OPEN_JS = r"""// mk.py stage가 만든 파일. 실행: ego-browser nodejs < 이 파일
// 탭을 열고 글쓰기 화면으로 이동만 한다. 글을 넣는 일과 올리는 일은 하지 않는다.
const fs = await import("node:fs/promises");
const PLAN = __PLAN__;
const STATE = __STATE__;
const BATCH = __BATCH__;
const plan = JSON.parse(await fs.readFile(PLAN, "utf8"));
const ids = plan.batches[BATCH];
const task = await taskSpace(plan.space_name + (BATCH ? " " + (BATCH + 1) : ""));
const existing = await task.pages();
const pages = [];
for (let i = 0; i < ids.length; i++) {
  const post = plan.posts[ids[i]];
  const page = i < existing.length ? existing[i] : await task.newPage();
  let error = null;
  try {
    await page.goto(post.compose_url, { timeout: 30000 });
  } catch (e) {
    error = String(e.message || e).slice(0, 200);
  }
  pages.push({ id: post.id, tab: page.label, want: post.compose_url, url: await page.url(), title: await page.title(), error });
}
const state = { spaceId: task.spaceId, batch: BATCH, pages };
await fs.writeFile(STATE, JSON.stringify(state, null, 2));
console.log(JSON.stringify(state, null, 2));
"""


def cmd_stage(args):
    cdir = find_campaign(args.campaign)
    camp, channels = load_campaign(cdir), load_channels()
    results, gfails, _ = check_all(camp, channels, cdir)
    posts = camp.get("posts") or []
    ready, blocked = [], []
    for p, r in zip(posts, results):
        if p.get("status") != "approved":
            continue
        (blocked if r["fails"] else ready).append((p, r))
    if gfails:
        die("캠페인에 FAIL이 있다. `mk.py check`를 먼저 통과시킨다.", 1)
    for p, r in blocked:
        print(f"제외(FAIL): {p['id']}: {'; '.join(r['fails'])}")
    if not ready:
        die("승인된 글이 없다. `mk.py review`로 검토를 받는다.", 1)
    plan_posts = {}
    for p, r in ready:
        f = r["final"]
        media = []
        for m in p.get("media") or []:
            mp = (cdir / m) if (cdir / m).exists() else Path(m).expanduser()
            media.append(str(mp.resolve()))
        ch = channel_of(p, channels)
        plan_posts[p["id"]] = {
            "id": p["id"], "channel": p.get("channel"), "channel_name": ch["name"], "place": p.get("place"),
            "compose_url": p.get("compose_url"), "title": f["title"], "text": f["body"],
            "first_comment": f["first_comment"], "tags": f["tags"],
            "tags_in_body": ch.get("tags_in_body", True), "link": f["link"], "media": media,
            "rules_note": p.get("rules_note", ""), "when": p.get("when", ""),
        }
    ids = list(plan_posts)
    batches = [ids[i:i + PAGE_BUDGET] for i in range(0, len(ids), PAGE_BUDGET)]
    prod = camp.get("product", {}).get("name", "제품")
    plan = {"space_name": f"마케팅: {prod} {camp.get('campaign', {}).get('id', '')}".strip(),
            "batches": batches, "posts": plan_posts}
    plan_path = cdir / "stage.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"만듦: {plan_path}  (승인된 글 {len(ids)}개, 묶음 {len(batches)}개)")
    for i, _b in enumerate(batches):
        js = (OPEN_JS.replace("__PLAN__", json.dumps(str(plan_path)))
              .replace("__STATE__", json.dumps(str(cdir / f"stage-state-{i + 1}.json")))
              .replace("__BATCH__", str(i)))
        jp = cdir / f"stage-open-{i + 1}.js"
        jp.write_text(js, encoding="utf-8")
        print(f"탭 열기 {i + 1}: ego-browser nodejs < {json.dumps(str(jp))}")
    if len(batches) > 1:
        print(f"탭은 한 스페이스에 {PAGE_BUDGET}개까지다. 첫 묶음을 사용자가 올린 뒤 다음 묶음을 연다.")
    print("문구는 stage.json에서 읽어 넣는다. 다시 타이핑하지 않는다. 게시 버튼은 누르지 않는다.")


# ---------------------------------------------------------------- card

CARD_HTML = """<!doctype html><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0}}
body{{width:{w}px;height:{h}px;background:{bg};color:{fg};font-family:Pretendard,"Apple SD Gothic Neo",system-ui,sans-serif;
display:flex;flex-direction:column;padding:96px 84px;overflow:hidden}}
h1{{font-size:{size}px;line-height:1.22;font-weight:800;letter-spacing:-0.02em;word-break:keep-all;white-space:pre-line}}
p{{margin-top:28px;font-size:40px;line-height:1.45;font-weight:500;opacity:.72;word-break:keep-all;white-space:pre-line}}
.shot{{margin-top:auto;border-radius:36px;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,.18);max-height:62%;display:flex}}
.shot img{{width:100%;object-fit:cover;object-position:top}}
.foot{{margin-top:auto;font-size:32px;font-weight:600;opacity:.6}}
.shot+.foot{{margin-top:40px}}
</style><body><h1>{title}</h1>{sub}{shot}{foot}</body>"""


def find_chrome() -> str | None:
    for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(c).exists():
            return c
    return shutil.which("google-chrome") or shutil.which("chromium")


def cmd_card(args):
    out = Path(args.out).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    w, h = (int(x) for x in args.size.lower().split("x"))
    shot = ""
    if args.image:
        ip = Path(args.image).expanduser().resolve()
        if not ip.exists():
            die(f"그림이 없다: {ip}")
        shot = f'<div class="shot"><img src="{ip.as_uri()}"></div>'
    n = len(args.title.replace("\\n", ""))
    size = 108 if n <= 16 else (88 if n <= 30 else 70)
    page = CARD_HTML.format(
        w=w, h=h, bg=args.bg, fg=args.fg, size=size,
        title=html.escape(args.title.replace("\\n", "\n")),
        sub=f"<p>{html.escape(args.sub.replace(chr(92) + 'n', chr(10)))}</p>" if args.sub else "",
        shot=shot, foot=f'<div class="foot">{html.escape(args.foot)}</div>' if args.foot else "")
    hp = out.with_suffix(".html")
    hp.write_text(page, encoding="utf-8")
    chrome = find_chrome()
    if not chrome:
        print(f"Chrome을 찾지 못했다. HTML만 만들었다: {hp}\n브라우저에서 {w}x{h}로 캡처한다.")
        sys.exit(1)
    cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w},{h}",
           "--force-device-scale-factor=1", f"--screenshot={out}", hp.as_uri()]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if not out.exists():
        die(f"캡처 실패: {r.stderr[-300:]}", 1)
    print(f"만듦: {out}  ({w}x{h})  원본: {hp}")


# ---------------------------------------------------------------- review

REVIEW_HTML = r"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>문구 검토</title>
<style>
:root{--bg:#F6F5F0;--card:#fff;--ink:#191919;--sub:#6B6B66;--line:#E4E2DA;--ok:#0A7A45;--bad:#C92A2A;--warn:#9A6700;--soft:#F1EFE8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Pretendard,"Apple SD Gothic Neo",system-ui,sans-serif;padding-bottom:110px}
header{max-width:860px;margin:0 auto;padding:36px 20px 8px}
h1{font-size:26px;margin:0 0 6px;letter-spacing:-.02em}
.lead{color:var(--sub);margin:0}
.global{max-width:860px;margin:14px auto 0;padding:0 20px}
.global div{background:#FFF4D6;border-radius:12px;padding:10px 14px;margin-top:8px;font-size:14px}
.global div.f{background:#FFE3E3}
main{max-width:860px;margin:0 auto;padding:8px 20px}
.post{background:var(--card);border-radius:20px;padding:22px;margin-top:18px;border:2px solid transparent}
.post.approved{border-color:var(--ok)} .post.skipped{opacity:.55} .post.revise{border-color:var(--warn)}
.top{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.ch{font-weight:800;font-size:19px} .place{color:var(--sub)} .state{margin-left:auto;font-size:13px;font-weight:700;padding:3px 10px;border-radius:99px;background:var(--soft)}
.approved .state{background:#DDF3E6;color:var(--ok)} .revise .state{background:#FFF0C7;color:var(--warn)}
.meta{font-size:14px;color:var(--sub);margin:8px 0 14px}
.meta b{color:var(--ink);font-weight:600}
.meta a{color:inherit}
label{display:block;font-size:13px;font-weight:700;color:var(--sub);margin:14px 0 6px}
label span{font-weight:500;float:right}
label span.over{color:var(--bad);font-weight:800}
textarea,input[type=text]{width:100%;border:1.5px solid var(--line);border-radius:14px;padding:13px 14px;font:inherit;background:#fff;color:inherit;resize:vertical}
textarea:focus,input:focus{outline:none;border-color:var(--ink)}
.gloss{background:var(--soft);border-radius:14px;padding:12px 14px;font-size:14px;white-space:pre-wrap;margin-top:8px}
.final{background:var(--soft);border-radius:14px;padding:12px 14px;font-size:14px;white-space:pre-wrap;word-break:break-all;margin-top:8px}
details summary{cursor:pointer;font-size:13px;color:var(--sub);margin-top:12px}
.media{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}
.media img,.media video{height:150px;border-radius:12px;border:1px solid var(--line)}
.media .file{font-size:13px;padding:8px 12px;background:var(--soft);border-radius:10px}
.issues{margin:12px 0 0;padding:0;list-style:none;font-size:14px}
.issues li{padding:3px 0} .issues .f{color:var(--bad);font-weight:700} .issues .w{color:var(--warn)}
.btns{display:flex;gap:8px;margin-top:16px}
button{font:inherit;font-weight:700;border:0;border-radius:14px;height:48px;padding:0 20px;cursor:pointer;background:var(--soft);color:var(--ink)}
button.on{background:var(--ink);color:#fff}
button:disabled{opacity:.4;cursor:not-allowed}
.bar{position:fixed;left:0;right:0;bottom:0;background:rgba(246,245,240,.94);backdrop-filter:blur(8px);border-top:1px solid var(--line)}
.bar div{max-width:860px;margin:0 auto;padding:14px 20px;display:flex;align-items:center;gap:14px}
.bar p{margin:0;flex:1;font-size:15px}
.bar button{height:56px;background:var(--ink);color:#fff;padding:0 28px;border-radius:16px}
.saved{font-size:12px;color:var(--sub);margin-left:8px}
.end{max-width:860px;margin:80px auto;padding:0 20px;text-align:center}
</style>
<body>
<header><h1 id="h">문구 검토</h1><p class="lead" id="lead"></p></header>
<div class="global" id="global"></div>
<main id="main"></main>
<main id="passed"></main>
<div class="bar"><div><p id="sum"></p><button id="done">검토 끝내기</button></div></div>
<script>
const T = new URLSearchParams(location.search).get("t");
const KO = {draft:"검토 전",approved:"승인",revise:"수정 요청",skipped:"제외",staged:"탭에 준비됨",posted:"올림"};
let D = null; const timers = {};
const esc = s => (s||"").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
async function api(path, body){
  const r = await fetch(path + "?t=" + T, body ? {method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(body)} : {});
  if(!r.ok) throw new Error(await r.text());
  return r.json();
}
function counter(el, n, max){ el.textContent = max ? n + " / " + max : n + "자"; el.classList.toggle("over", !!max && n > max); }
function paintChecks(card, c, p){
  counter(card.querySelector(".cb"), c.body_len, c.body_max);
  const ct = card.querySelector(".ct"); if(ct) counter(ct, c.title_len, c.title_max);
  card.querySelector(".issues").innerHTML = c.fails.map(m=>`<li class="f">고쳐야 함: ${esc(m)}</li>`).join("") + c.warns.map(m=>`<li class="w">${esc(m)}</li>`).join("");
  card.querySelector(".final").textContent = (c.final.title ? "[제목] " + c.final.title + "\n\n" : "") + c.final.body + (c.final.first_comment ? "\n\n[첫 댓글] " + c.final.first_comment : "") + (c.final.tags && !c.tags_in_body ? "\n\n[태그] " + c.final.tags : "");
  card.className = "post " + p.status;
  card.querySelector(".state").textContent = KO[p.status] || p.status;
  card.querySelectorAll(".btns button").forEach(b => b.classList.toggle("on", b.dataset.s === p.status));
  card.querySelector('[data-s="approved"]').disabled = c.fails.length > 0;
}
function summary(){
  const n = s => D.posts.filter(p => p.status === s).length;
  document.getElementById("sum").innerHTML = `승인 <b>${n("approved")}</b> · 수정 요청 <b>${n("revise")}</b> · 제외 <b>${n("skipped")}</b> · 검토 전 <b>${n("draft")}</b>`;
}
function send(card, p, extra){
  clearTimeout(timers[p.id]);
  const run = async () => {
    const q = s => card.querySelector(s);
    const fields = {body:q(".body").value, note:q(".note").value, tags:q(".tags").value.split(/[\s,]+/).filter(Boolean)};
    if(q(".title")) fields.title = q(".title").value;
    if(q(".fc")) fields.first_comment = q(".fc").value;
    Object.assign(fields, extra||{});
    const r = await api("/save", {id:p.id, fields});
    Object.assign(p, r.post); paintChecks(card, r.check, p); summary();
    q(".saved").textContent = "저장됨";
  };
  if(extra) run(); else { card.querySelector(".saved").textContent = "저장 중"; timers[p.id] = setTimeout(run, 350); }
}
function render(){
  document.getElementById("h").textContent = D.product.name + " 문구 검토";
  document.getElementById("lead").textContent = "고치면 바로 저장됩니다. 글마다 승인, 수정 요청, 제외 중 하나를 고르고 맨 아래 \"검토 끝내기\"를 누르세요. 승인한 글만 브라우저 탭에 준비됩니다.";
  document.getElementById("global").innerHTML = D.gfails.map(m=>`<div class="f">${esc(m)}</div>`).join("") + D.gwarns.map(m=>`<div>${esc(m)}</div>`).join("");
  const main = document.getElementById("main"); main.innerHTML = "";
  D.posts.forEach((p, i) => {
    const c = D.checks[i], ch = D.chinfo[i];
    const card = document.createElement("section");
    const locked = p.status === "staged" || p.status === "posted";
    card.innerHTML = `
      <div class="top"><span class="ch">${esc(ch.name)}</span><span class="place">${esc(p.place)}</span><span class="state"></span></div>
      <div class="meta">
        <div><b>왜 여기</b> ${esc(p.why)}</div>
        ${p.when ? `<div><b>언제</b> ${esc(p.when)}</div>` : ""}
        ${p.rules_note ? `<div><b>이곳 규칙</b> ${esc(p.rules_note)} ${p.rules_url ? `<a href="${esc(p.rules_url)}" target="_blank" rel="noopener">규칙 보기</a>` : ""}</div>` : ""}
        ${ch.notes ? `<div><b>참고</b> ${esc(ch.notes)}</div>` : ""}
      </div>
      ${ch.title_max || p.title ? `<label>제목 <span class="ct"></span></label><input type="text" class="title" value="${esc(p.title)}">` : ""}
      <label>본문 <span class="cb"></span></label>
      <textarea class="body" rows="${Math.min(18, Math.max(4, (p.body||"").split("\n").length + 2))}">${esc(p.body)}</textarea>
      ${p.gloss ? `<div class="gloss">${esc(p.gloss)}</div>` : ""}
      ${p.first_comment || ch.link === "comment" ? `<label>첫 댓글 (올린 뒤 바로 다는 댓글)</label><textarea class="fc" rows="2">${esc(p.first_comment)}</textarea>` : ""}
      <label>해시태그 (띄어쓰기로 구분)</label><input type="text" class="tags" value="${esc((p.tags||[]).join(" "))}">
      ${(p.media||[]).length ? `<div class="media">${p.media.map(m => /\.(png|jpe?g|gif|webp)$/i.test(m) ? `<img src="/media/${encodeURIComponent(p.id)}/${encodeURIComponent(m)}?t=${T}">` : /\.(mp4|mov|webm)$/i.test(m) ? `<video controls src="/media/${encodeURIComponent(p.id)}/${encodeURIComponent(m)}?t=${T}"></video>` : `<span class="file">${esc(m)}</span>`).join("")}</div>` : ""}
      <details><summary>실제로 들어갈 글 보기 (링크와 태그 포함)</summary><div class="final"></div></details>
      <ul class="issues"></ul>
      <label>메모 (수정 요청 내용: "더 짧게", "반말로" 등)</label><input type="text" class="note" value="${esc(p.note)}">
      <div class="btns"><button data-s="approved">승인</button><button data-s="revise">수정 요청</button><button data-s="skipped">제외</button><span class="saved"></span></div>`;
    main.appendChild(card);
    paintChecks(card, c, p);
    card.querySelectorAll("textarea,input").forEach(el => { el.disabled = locked; el.addEventListener("input", () => send(card, p)); });
    card.querySelectorAll(".btns button").forEach(b => { if(locked) b.disabled = true; b.addEventListener("click", () => send(card, p, {status: p.status === b.dataset.s ? "draft" : b.dataset.s})); });
  });
  document.getElementById("passed").innerHTML = D.passed.length ? `<div class="post"><div class="ch">가지 않기로 한 곳</div><div class="meta">${D.passed.map(x => `<div><b>${esc(x.place)}</b> ${esc(x.why)}</div>`).join("")}</div></div>` : "";
  summary();
}
document.getElementById("done").addEventListener("click", async () => {
  const left = D.posts.filter(p => p.status === "draft").length;
  if(left && !confirm("검토 전인 글이 " + left + "개 있습니다. 이대로 끝낼까요? (남은 글은 준비되지 않습니다)")) return;
  await new Promise(r => setTimeout(r, 500));
  await api("/done", {});
  document.body.innerHTML = '<div class="end"><h1>검토가 저장됐습니다</h1><p>이 탭은 닫아도 됩니다. Claude가 이어서 진행합니다.</p></div>';
});
api("/data").then(d => { D = d; render(); }).catch(e => { document.getElementById("main").textContent = "불러오지 못했습니다: " + e.message; });
</script></body></html>
"""


def cmd_review(args):
    cdir = find_campaign(args.campaign)
    channels = load_channels()
    token = secrets.token_urlsafe(12)
    state = {"done": False, "last": time.time()}
    only = set(args.only.split(",")) if args.only else None

    def payload():
        camp = load_campaign(cdir)
        results, gfails, gwarns = check_all(camp, channels, cdir)
        posts, checks, chinfo = [], [], []
        for p, r in zip(camp.get("posts") or [], results):
            if only and p.get("status") not in only and p.get("id") not in only:
                continue
            p.setdefault("status", "draft")
            for k in ("title", "body", "first_comment", "note", "gloss", "why", "when", "place", "rules_note", "rules_url"):
                p.setdefault(k, "")
            posts.append(p)
            checks.append(r)
            ch = channel_of(p, channels)
            r["tags_in_body"] = ch.get("tags_in_body", True)
            chinfo.append({"name": ch["name"], "title_max": ch.get("title_max") or 0, "link": ch.get("link", "ok"),
                           "notes": ch.get("notes", "")})
        return {"product": camp.get("product", {}), "campaign": camp.get("campaign", {}), "posts": posts,
                "checks": checks, "chinfo": chinfo, "gfails": gfails, "gwarns": gwarns,
                "passed": camp.get("passed") or []}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            elif isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _ok(self):
            u = urllib.parse.urlsplit(self.path)
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):
                return None
            if urllib.parse.parse_qs(u.query).get("t", [""])[0] != token:
                return None
            state["last"] = time.time()
            return u

        def do_GET(self):
            u = self._ok()
            if not u:
                return self._send(403, "forbidden", "text/plain")
            if u.path == "/":
                return self._send(200, REVIEW_HTML, "text/html; charset=utf-8")
            if u.path == "/data":
                return self._send(200, payload())
            if u.path.startswith("/media/"):
                parts = [urllib.parse.unquote(x) for x in u.path.split("/")[2:]]
                if len(parts) == 2:
                    camp = load_campaign(cdir)
                    post = next((p for p in camp.get("posts") or [] if p.get("id") == parts[0]), None)
                    if post and parts[1] in (post.get("media") or []):
                        mp = (cdir / parts[1]) if (cdir / parts[1]).exists() else Path(parts[1]).expanduser()
                        if mp.is_file():
                            return self._send(200, mp.read_bytes(), mimetypes.guess_type(str(mp))[0] or "application/octet-stream")
                return self._send(404, "not found", "text/plain")
            return self._send(404, "not found", "text/plain")

        def do_POST(self):
            u = self._ok()
            if not u:
                return self._send(403, "forbidden", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, "bad json", "text/plain")
            if u.path == "/done":
                state["done"] = True
                return self._send(200, {"ok": True})
            if u.path == "/save":
                camp = load_campaign(cdir)
                post = next((p for p in camp.get("posts") or [] if p.get("id") == body.get("id")), None)
                if not post:
                    return self._send(404, "no such post", "text/plain")
                if post.get("status") in ("staged", "posted"):
                    return self._send(409, "이미 준비되거나 올린 글이다", "text/plain")
                f = body.get("fields") or {}
                for k in ("title", "body", "first_comment", "note"):
                    if k in f and isinstance(f[k], str):
                        post[k] = f[k]
                if isinstance(f.get("tags"), list):
                    post["tags"] = [str(t).lstrip("#") for t in f["tags"] if str(t).strip("# ")]
                if f.get("status") in ("draft", "approved", "revise", "skipped"):
                    post["status"] = f["status"]
                want = post.get("status") or "draft"
                post.pop("approved_hash", None)
                post["status"] = "draft"
                chk = check_post(camp, post, channels, cdir)
                post["status"] = want
                if want == "approved":
                    if chk["fails"]:
                        post["status"] = "draft"  # 고쳐야 할 것이 남은 글은 승인되지 않는다
                    else:
                        post["approved_hash"] = content_hash(post)
                        post["approved_at"] = dt.datetime.now().isoformat(timespec="minutes")
                save_campaign(cdir, camp)
                chk = check_post(camp, post, channels, cdir)
                chk["tags_in_body"] = channel_of(post, channels).get("tags_in_body", True)
                return self._send(200, {"post": post, "check": chk})
            return self._send(404, "not found", "text/plain")

    sock = socket.socket()
    sock.bind(("127.0.0.1", args.port))
    port = sock.getsockname()[1]
    sock.close()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"검토 화면: {url}", flush=True)
    print("사용자가 \"검토 끝내기\"를 누르면 이 명령이 끝난다.", flush=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not args.no_open:
        subprocess.run(["open", url] if sys.platform == "darwin" else ["xdg-open", url], check=False)
    limit = args.hours * 3600
    try:
        while not state["done"]:
            time.sleep(0.4)
            if time.time() - state["last"] > limit:
                print(f"\n{args.hours}시간 동안 움직임이 없어 닫는다. 검토는 끝나지 않았다.")
                break
    except KeyboardInterrupt:
        print("\n중단됨. 저장된 내용은 남아 있다.")
    time.sleep(0.3)
    srv.shutdown()
    camp = load_campaign(cdir)
    posts = camp.get("posts") or []
    print("\n검토 결과" + ("" if state["done"] else " (끝내기를 누르지 않음)"))
    for s in ("approved", "revise", "skipped", "draft"):
        group = [p for p in posts if p.get("status", "draft") == s]
        if not group:
            continue
        print(f"  {STATUS_KO[s]} {len(group)}개")
        for p in group:
            print(f"    {p.get('id')}" + (f"  메모: {p['note']}" if p.get("note") else ""))
    if any(p.get("status") == "revise" for p in posts):
        print("다음: 수정 요청 글을 메모대로 고치고 status를 draft로 되돌린 뒤 `mk.py review --only draft`.")
    elif any(p.get("status") == "approved" for p in posts):
        print("다음: `mk.py stage`.")
    sys.exit(0 if state["done"] else 3)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(prog="mk.py", description="마케팅 캠페인 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def camp_arg(p):
        p.add_argument("-c", "--campaign", help="캠페인 폴더")

    p = sub.add_parser("init")
    p.add_argument("--name", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--kind", choices=["service", "game"], required=True)
    p.add_argument("--id", default="launch")
    p.set_defaults(fn=cmd_init)
    sub.add_parser("schema").set_defaults(fn=cmd_schema)
    sub.add_parser("channels").set_defaults(fn=cmd_channels)
    p = sub.add_parser("check"); camp_arg(p); p.set_defaults(fn=cmd_check)
    p = sub.add_parser("status"); camp_arg(p); p.set_defaults(fn=cmd_status)
    p = sub.add_parser("stage"); camp_arg(p); p.set_defaults(fn=cmd_stage)
    p = sub.add_parser("review"); camp_arg(p)
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--only", help="이 상태나 id만 보여 준다. 예: draft,revise")
    p.add_argument("--hours", type=float, default=6)
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("approve", help="사용자가 대화에서 승인했을 때만"); camp_arg(p)
    p.add_argument("ids", nargs="*"); p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_approve)
    p = sub.add_parser("mark"); camp_arg(p)
    p.add_argument("id"); p.add_argument("status"); p.add_argument("--url")
    p.set_defaults(fn=cmd_mark)
    p = sub.add_parser("card")
    p.add_argument("--out", required=True); p.add_argument("--title", required=True)
    p.add_argument("--sub", default=""); p.add_argument("--foot", default=""); p.add_argument("--image")
    p.add_argument("--bg", default="#F6F5F0"); p.add_argument("--fg", default="#191919")
    p.add_argument("--size", default="1080x1350")
    p.set_defaults(fn=cmd_card)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
