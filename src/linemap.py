"""노선도처럼 생긴 역 고르기 (뱀 모양: 한 줄에 3개 역, 줄 끝에서 꺾여 내려감).

글자·링크만 쓰는 HTML/CSS라 스크립트가 없다. 역을 누르면 ./live?line=..&station=.. 로 이동한다.
"""
from __future__ import annotations

import html
import urllib.parse

from src.ui import LINE_COLORS, NAVY

PER_ROW = 3
ROW_H = 76          # px, 한 줄 높이
DOT_Y = 18          # 줄 안에서 선로(점) 높이
BAR = 8             # 선로 두께

CSS = f"""
<style>
.lmap {{ position: relative; margin: 8px 0 4px; max-width: 560px; }}
.lmap .seg-title {{ font-size: 13px; color: #4A5468; margin: 18px 0 2px; }}
.lmap .row {{ position: relative; height: {ROW_H}px; }}
.lmap .bar {{ position: absolute; top: {DOT_Y - BAR // 2}px; height: {BAR}px; background: var(--c); border-radius: {BAR // 2}px; }}
.lmap .turn {{ position: absolute; top: {DOT_Y - BAR // 2}px; height: {ROW_H}px; width: 9%;
              border: {BAR}px solid var(--c); box-sizing: content-box; }}
.lmap .turn.r {{ border-left: 0; border-radius: 0 {ROW_H // 2}px {ROW_H // 2}px 0; }}
.lmap .turn.l {{ border-right: 0; border-radius: {ROW_H // 2}px 0 0 {ROW_H // 2}px; }}
.lmap a.stn {{ position: absolute; top: 0; width: 33.33%; height: {ROW_H}px; margin-left: -16.66%;
              text-align: center; text-decoration: none; color: {NAVY}; border-radius: 10px;
              -webkit-tap-highlight-color: transparent; }}
.lmap a.stn:hover, .lmap a.stn:focus-visible {{ background: rgba(31,42,68,.05); }}
.lmap .dot {{ position: absolute; top: {DOT_Y - 8}px; left: 50%; width: 16px; height: 16px; margin-left: -8px;
             border-radius: 50%; background: #fff; border: 4px solid var(--c); box-sizing: border-box; }}
.lmap .stn.xfer .dot {{ width: 20px; height: 20px; margin-left: -10px; top: {DOT_Y - 10}px; border: 3px solid {NAVY}; }}
.lmap .stn.me .dot {{ background: var(--c); }}
.lmap .nm {{ display: block; padding-top: {DOT_Y + 14}px; font-size: 13px; line-height: 1.25; font-weight: 500;
            word-break: keep-all; overflow-wrap: anywhere; padding-left: 2px; padding-right: 2px; }}
.lmap .stn.me .nm {{ font-weight: 700; }}
.lmap .x {{ display: inline-flex; gap: 2px; margin-top: 2px; }}
.lmap .x i {{ font-style: normal; font-size: 10px; font-weight: 700; color: #fff; min-width: 15px; height: 15px;
             line-height: 15px; border-radius: 8px; padding: 0 3px; box-sizing: border-box; }}
.lmap .loop {{ font-size: 12px; color: #4A5468; margin: 0 0 4px; }}
</style>
"""


def _x(i: int) -> float:
    """한 줄 안 i번째(0~2) 칸 가운데의 가로 위치(%)."""
    return (i + 0.5) / PER_ROW * 100


def _short(line: str) -> str:
    digits = "".join(ch for ch in line if ch.isdigit())
    return digits or line[:1]


def _segment(names: list[str], color: str, transfers: dict, href, me: str | None) -> str:
    rows = [names[i:i + PER_ROW] for i in range(0, len(names), PER_ROW)]
    out = []
    for r, row in enumerate(rows):
        rtl = r % 2 == 1                              # 홀수 줄은 오른쪽에서 왼쪽으로
        cols = [PER_ROW - 1 - i if rtl else i for i in range(len(row))]
        parts = []
        lo, hi = _x(min(cols)), _x(max(cols))
        if len(row) > 1:
            parts.append(f'<div class="bar" style="left:{lo:.2f}%;width:{hi - lo:.2f}%"></div>')
        if r < len(rows) - 1:                          # 다음 줄로 꺾이는 곳
            if rtl:
                parts.append(f'<div class="turn l" style="left:{_x(0) - 9 - BAR / 5:.2f}%"></div>')
            else:
                parts.append(f'<div class="turn r" style="left:{_x(PER_ROW - 1):.2f}%"></div>')
        for nm, c in zip(row, cols):
            xs = transfers.get(nm, [])
            badges = "".join(f'<i style="background:{LINE_COLORS.get(l, NAVY)}" title="{html.escape(l)}">{html.escape(_short(l))}</i>'
                             for l in xs)
            cls = "stn" + (" xfer" if xs else "") + (" me" if nm == me else "")
            aria = nm + (f", 갈아타기 {', '.join(xs)}" if xs else "")
            parts.append(f'<a class="{cls}" href="{href(nm)}" target="_self" style="left:{_x(c):.2f}%" '
                         f'aria-label="{html.escape(aria)}"><span class="dot"></span>'
                         f'<span class="nm">{html.escape(nm)}</span>'
                         + (f'<span class="x" aria-hidden="true">{badges}</span>' if badges else "") + '</a>')
        out.append(f'<div class="row">{"".join(parts)}</div>')
    return "".join(out)


def line_map_html(line: str, main: list[str], branches: list[list[str]], transfers: dict,
                  me: str | None = None, page: str = "live", circular: bool = False,
                  label=lambda s: s) -> str:
    color = LINE_COLORS.get(line, NAVY)

    def href(nm):
        return f"./{page}?" + urllib.parse.urlencode({"line": line, "station": nm})

    lab = {n: label(n) for seg in [main, *branches] for n in seg}
    tr = {lab[k]: [x for x in v if x != line] for k, v in transfers.items() if k in lab}

    def seg(names):
        return _segment([lab[n] for n in names], color, tr, lambda shown: href(next(k for k in names if lab[k] == shown)),
                        lab.get(me))
    body = []
    if circular:
        body.append(f'<p class="loop">순환선이에요. 맨 끝 {html.escape(lab[main[-1]])} 다음은 처음 {html.escape(lab[main[0]])}으로 이어져요</p>')
    body.append(seg(main))
    for b in branches:
        body.append(f'<p class="seg-title">지선 · {html.escape(lab[b[0]])} ~ {html.escape(lab[b[-1]])}</p>' + seg(b))
    return f'{CSS}<nav class="lmap" style="--c:{color}" aria-label="{html.escape(line)} 노선도">{"".join(body)}</nav>'


def main_line(net, line: str) -> list[str]:
    """가장 많은 역을 지나는 열차의 역 순서 (본선)."""
    best: list = []
    for stops in net.trip_stops.values():
        if stops and stops[0][0][0] == line and len(stops) > len(best):
            best = stops
    out: list[str] = []
    for n, _ in best:
        if net.names[n] not in out:
            out.append(net.names[n])
    return out


def branches_of(net, line: str, main: list[str]) -> list[list[str]]:
    """본선에 없는 역들을 시각표 열차 순서대로 이어 붙여 지선으로 묶는다 (갈라지는 역 포함)."""
    rest = {net.names[n] for n in net.coords if n[0] == line} - set(main)
    segs: list[list[str]] = []
    while rest:
        best: list[str] = []
        for trip, stops in net.trip_stops.items():
            if not stops or stops[0][0][0] != line:
                continue
            names = [net.names[n] for n, _ in stops]
            if not any(n in rest for n in names):
                continue
            # 이 열차에서 rest 역이 이어진 구간 + 본선과 만나는 역 하나
            idx = [i for i, n in enumerate(names) if n in rest]
            lo, hi = min(idx), max(idx)
            lo = lo - 1 if lo > 0 else lo
            hi = hi + 1 if hi < len(names) - 1 and names[hi + 1] not in rest and names[hi + 1] in main else hi
            seg = []
            for n in names[lo:hi + 1]:
                if n not in seg:
                    seg.append(n)
            if len([n for n in seg if n in rest]) > len([n for n in best if n in rest]):
                best = seg
        if not best:
            segs.append(sorted(rest))
            break
        # 끝 역이 본선과 바로 이어지면 그 갈림 역을 붙인다 (예: 신도림-도림천)
        adj = _adjacency(net, line)
        for end, put in ((best[0], 0), (best[-1], len(best))):
            if end not in main:
                j = next((m for m in adj.get(end, ()) if m in main and m not in best), None)
                if j:
                    best.insert(put, j) if put == 0 else best.append(j)
        # 본선 쪽 역이 앞에 오도록
        if best[-1] in main and best[0] not in main:
            best = best[::-1]
        segs.append(best)
        rest -= set(best)
    return segs


def _adjacency(net, line: str) -> dict:
    adj: dict = {}
    for stops in net.trip_stops.values():
        if not stops or stops[0][0][0] != line:
            continue
        for (a, _), (b, _) in zip(stops, stops[1:]):
            na, nb = net.names[a], net.names[b]
            adj.setdefault(na, set()).add(nb)
            adj.setdefault(nb, set()).add(na)
    return adj


def transfers_of(net) -> dict:
    """역 이름 → 그 역에서 갈아탈 수 있는 다른 노선들 (같은 이름 역 기준)."""
    by: dict = {}
    for (l, _), nm in net.names.items():
        by.setdefault(nm, set()).add(l)
    order = ["1호선", "2호선", "3호선", "4호선", "5호선", "6호선", "7호선", "8호선", "신분당선"]
    return {nm: sorted(ls, key=lambda x: order.index(x) if x in order else 99) for nm, ls in by.items() if len(ls) > 1}
