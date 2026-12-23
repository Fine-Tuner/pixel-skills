"""pxcut QA 자체 시험. 실제로 지적받았던 팔 네 가지를 다시 그려, 검사가 그것을 잡는지 확인한다.

    python3 selftest.py

QA 규칙(pxcut.limb_issues)을 고친 뒤에는 반드시 돌린다. 예전에 잡던 결함을 놓치게 되면 실패한다.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pxcut import Canvas, _flesh, capsule, ell, lerp, limb_issues  # noqa: E402

SH, CHEST = (29, 12), (0, 24)


def canvas():
    c = Canvas(384, 216, bg="#000000")
    c.camera(40, -40, 1.5)
    return c


def codes(c):
    _flesh(c)
    return sorted({k for e in c.rig for k, _ in limb_issues(e)})


def case_inward():
    """1차 지적: 팔꿈치가 머리 쪽으로 꺾여 팔이 휘어 보였다."""
    c = canvas()
    c.limb2("팔", SH, (60, -30), 29, 27, bend=-1, body=CHEST)
    return codes(c)


def case_flesh():
    """2차 지적: 뼈대는 맞지만 소매가 팔꿈치를 덮고, 주먹이 손목의 두 배이고, 검이 아래팔과 39도였다."""
    c = canvas()
    el, hand = c.limb2("팔", SH, (60, -30), 27, 33, bend=1, body=CHEST)
    cuff, w0 = lerp(SH, el, 0.66), lerp(el, hand, 0.76)
    with c.part("팔.upper"):
        c.fill(capsule(cuff, el, 7.4, 6.8), "#e6a674")
        c.fill([ell(SH[0], SH[1], 11.5, 11), capsule(SH, cuff, 10.5, 8.8), ell(cuff[0], cuff[1], 9.2, 9.2)], "#ead8b2")
    with c.part("팔.fore"):
        c.fill(capsule(el, w0, 6.8, 5.6), "#e6a674")
        c.fill(capsule(w0, hand, 7.6, 6.6), "#83463a")
    c.hold("팔", -41)
    with c.part("팔.hand"):
        with c.xf(hand[0], hand[1], rot=-41):
            c.fill(ell(-2, 1.5, 13.5, 11), "#83463a")  # 실제 그림의 주먹 크기(손가락 네 개 + 손등)
    return codes(c)


def case_stub():
    """3차 지적(제3자 검수): 꺾임과 연결은 맞지만 마디가 굵기에 비해 짧아 어깨에 붙은 토막 팔로 보였다."""
    c = canvas()
    sh = (30.5, 6)
    el, hand = c.limb2("팔", sh, (43, -35), 27, 33, bend=1, body=CHEST)
    wrist, g0 = lerp(el, hand, 0.78), lerp(el, hand, 0.58)
    with c.part("팔.upper"):
        c.fill(capsule(lerp(sh, el, 0.3), el, 8.6, 7.8), "#e6a674")
        c.fill([ell(sh[0], sh[1], 11.5, 11), capsule(sh, lerp(sh, el, 0.46), 10.8, 9.6)], "#ead8b2")
    with c.part("팔.fore"):
        c.fill([ell(el[0], el[1], 7.8, 7.8), capsule(el, wrist, 7.8, 5.9)], "#e6a674")
        c.fill([capsule(g0, wrist, 8.4, 6.8), capsule(wrist, hand, 6.8, 7.4)], "#83463a")
    ang = math.degrees(math.atan2(hand[1] - el[1], hand[0] - el[0])) + 72
    c.hold("팔", ang)
    with c.part("팔.hand"):
        with c.xf(hand[0], hand[1], rot=ang):
            c.fill(ell(-2, 1, 11, 8), "#83463a")
    return codes(c)


def case_puff():
    """4차 지적(제3자 검수): 소매 끝이 둥글어 위팔을 대부분 덮었다. 아래팔이 어깨에서 바로 솟아 보였다."""
    c = canvas()
    sh = (30.5, 6)
    el, hand = c.limb2("팔", sh, (52.5, -42), 34, 38, bend=1, body=CHEST)
    wrist, g0 = lerp(el, hand, 0.8), lerp(el, hand, 0.64)
    with c.part("팔.upper"):
        c.fill(capsule(lerp(sh, el, 0.3), el, 7.2, 6.6), "#e6a674")
        pass
    with c.part("팔.sleeve"):
        c.fill([ell(sh[0], sh[1], 10.5, 10), capsule(sh, lerp(sh, el, 0.46), 9.6, 8.4),
                capsule(lerp(sh, el, 0.45), lerp(sh, el, 0.52), 8.8, 8.8)], "#ead8b2")
    with c.part("팔.fore"):
        c.fill([ell(el[0], el[1], 6.6, 6.6), capsule(el, wrist, 6.6, 4.9)], "#e6a674")
        c.fill([capsule(g0, wrist, 7.2, 5.8), capsule(wrist, hand, 5.8, 6.6)], "#83463a")
    ang = math.degrees(math.atan2(hand[1] - el[1], hand[0] - el[0])) + 72
    c.hold("팔", ang)
    with c.part("팔.hand"):
        with c.xf(hand[0], hand[1], rot=ang):
            c.fill(ell(-1.5, 1, 10, 7.4), "#83463a")
    return codes(c)


def case_good():
    """고친 팔: 길이가 굵기의 2배가 넘는 마디, 위팔 절반 못 미쳐 평평하게 끝나는 소매, 맨 팔꿈치, 장갑 깃, 72도로 쥔 검."""
    c = canvas()
    sh = (30.5, 6)
    el, hand = c.limb2("팔", sh, (52.5, -42), 34, 38, bend=1, body=CHEST)
    wrist, g0 = lerp(el, hand, 0.84), lerp(el, hand, 0.68)
    dx, dy = el[0] - sh[0], el[1] - sh[1]
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    e0 = lerp(sh, el, 0.47)
    with c.part("팔.upper"):
        c.fill(capsule(lerp(sh, el, 0.3), el, 7.2, 6.6), "#e6a674")
    with c.part("팔.sleeve"):
        c.fill([ell(sh[0], sh[1], 9.0, 8.8),
                [(sh[0] + nx * 8.8, sh[1] + ny * 8.8), (e0[0] + nx * 8.4, e0[1] + ny * 8.4),
                 (e0[0] - nx * 8.4, e0[1] - ny * 8.4), (sh[0] - nx * 8.8, sh[1] - ny * 8.8)]], "#ead8b2")
    with c.part("팔.fore"):
        c.fill([ell(el[0], el[1], 6.6, 6.6), capsule(el, wrist, 6.6, 4.9)], "#e6a674")
        c.fill([capsule(g0, wrist, 7.2, 5.8), capsule(wrist, hand, 5.8, 6.6)], "#83463a")
    ang = math.degrees(math.atan2(hand[1] - el[1], hand[0] - el[0])) + 72
    c.hold("팔", ang)
    with c.part("팔.hand"):
        with c.xf(hand[0], hand[1], rot=ang):
            c.fill(ell(-1.5, 1, 9.4, 7.2), "#83463a")
    return codes(c)


if __name__ == "__main__":
    ok = True
    for name, got, must, clean in (
        ("1차 지적(팔꿈치 안쪽)", case_inward(), {"inward"}, False),
        # 큰 주먹은 ball(손목 대비)이나 bigfist(팔 길이 대비) 중 하나로 잡히면 된다. 이 경우는 bigfist 가 잡는다
        ("2차 지적(살)", case_flesh(), {"step", "bigfist", "grip", "L"}, False),
        ("3차 지적(토막 팔)", case_stub(), {"stub"}, False),
        ("4차 지적(소매 공)", case_puff(), {"covered"}, False),
        ("고친 팔", case_good(), set(), True),
    ):
        good = (not got) if clean else must <= set(got)
        ok &= good
        print(("통과" if good else "실패"), name, "->", got or "경고 없음", "" if good else f"(기대: {sorted(must) or '경고 없음'})")
    sys.exit(0 if ok else 1)
