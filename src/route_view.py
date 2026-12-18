"""역에서 역까지 화면의 열차 카드(시안 A) 데이터 만들기.

문장·색·혼잡 단계는 여기서 정하고, src/route_cards.html은 그리기와 고르기만 한다.
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

from src.journey import congestion_level, peak_pct
from src.transit import fmt_time
from src.ui import BUSY, EASY, LINE_COLORS, MID, NAVY, PACKED

LEVEL_COLOR = {"여유": EASY, "보통": MID, "붐빔": BUSY, "매우 붐빔": PACKED}
NO_DATA = "#C9CDD3"
SEPARATE_FARE = {"신분당선"}  # 기본 운임 말고 별도 운임을 더 받는 노선
TEMPLATE = Path(__file__).with_name("route_cards.html")


def label(name: str) -> str:
    return "서울역" if name == "서울" else name


def _crowd(pct, prefix: str):
    lv = congestion_level(pct)
    if lv is None:
        return None
    long, short = lv
    return {"text": f"{prefix} {long} (혼잡도 {pct:.0f}%)", "color": LEVEL_COLOR[short]}


def _ride_peak(s) -> float | None:
    vals = [p for _, _, p in s["path"] if p is not None]
    return max(vals) if vals else None


SEAT_COLOR = {"높음": EASY, "보통": "#C9CDD3", "낮음": "#EEF0EB"}


def _seat(plan: dict | None, leg: dict) -> dict | None:
    """칸 띠 그리기용: 칸마다 단계, 추천 칸·문, 빨리 내리는 칸, 설명 문장."""
    if not plan:
        return None
    n = plan["cars"]
    out = {"n": n, "cells": [], "lines": [], "best": None, "exit": None}
    if plan["board_seat"]:
        out["lines"].append(f"탈 때 혼잡도가 {plan['board_pct']:.0f}%라 어느 칸이든 앉을 자리가 있을 가능성이 커요.")
    lv = plan.get("levels")
    if lv:
        out["cells"] = [{"lv": x, "color": SEAT_COLOR[x]} for x in lv]
    if plan.get("best") and not plan["board_seat"]:
        b = plan["best"]
        out["best"] = b["car"]
        door = f"{b['car']}-{b['door']}" if b.get("door") else f"{b['car']}번째 칸"
        why = "·".join(html.escape(label(x)) for x in plan["reason"])
        txt = f"<b>{b['car']}번째 칸({door})</b>에 서 있으면 앉을 기회가 가장 많아요."
        if why:
            txt += f" {why}에서 이 칸 앞으로 많이 내려요."
        if plan.get("stops_until"):
            txt += f" 보통 {plan['stops_until']}정거장 안에 자리가 나요."
        out["lines"].append(txt)
    elif plan.get("similar") and not plan["board_seat"]:
        out["lines"].append("이 구간은 칸마다 앉을 기회가 비슷해요.")
    elif not lv and not plan["board_seat"]:
        out["lines"].append("이 노선은 열차 혼잡도 자료가 없어서 칸 추천은 못 해요.")
    ex = plan.get("exit")
    if ex:
        out["exit"] = ex["car"]
        out["lines"].append(f"{html.escape(label(leg['to']))}에서 빨리 나가려면 <b>{ex['car']}-{ex['door']}</b> ({html.escape(ex['what'])}).")
    return out if (out["cells"] or out["lines"]) else None


def _legs(result: dict, seats=None) -> list[dict]:
    steps, out = result["legs"], []
    rides = [s for s in steps if s["kind"] == "ride"]
    for i, s in enumerate(steps):
        if s["kind"] == "ride":
            worst = s["worst"]
            show_worst = worst and s["pct_board"] is not None and worst[2] - s["pct_board"] >= 10
            out.append({
                "kind": "ride", "line": s["line"], "color": LINE_COLORS.get(s["line"], NAVY),
                "from": label(s["from"]), "to": label(s["to"]), "toward": label(s["toward"]),
                "board": fmt_time(s["board"]), "alight": fmt_time(s["alight"]),
                "nstops": s["stops"], "ride_min": round(s["alight"] - s["board"]),
                "crowd_board": _crowd(s["pct_board"], "탈 때"),
                "crowd_worst": _crowd(worst[2], f"{label(worst[0])}부터") if show_worst else None,
                "last": i == len(steps) - 1,
            })
            if seats is not None:
                j = rides.index(s)
                nxt = rides[j + 1]["line"] if j + 1 < len(rides) else None
                out[-1]["seat"] = _seat(seats.plan(s, nxt), s)
        else:
            what = (f"{label(s['from'])}에서 {s['to_line']}으로 갈아타기" if s["same_name"]
                    else f"{label(s['to'])}역({s['to_line']})까지 걷기")
            out.append({"kind": "walk", "what": what, "start": fmt_time(s["start"]) if s["start"] is not None else "",
                        "min": math.ceil(s["minutes"]), "m": int(s["meters"])})
    return out


def calmest(results: list[dict]) -> int | None:
    """가장 덜 붐비는 열차 (가장 붐빌 때 기준, 같으면 먼저 도착). 첫 열차보다 10%p 이상 낮을 때만."""
    peaks = [peak_pct(r) for r in results]
    if not results or peaks[0] is None:
        return None
    best = min(range(len(results)), key=lambda i: (peaks[i] if peaks[i] is not None else math.inf, i))
    return best if peaks[0] - peaks[best] >= 10 else None


def payload(results: list[dict], seats=None) -> dict:
    calm = calmest(results)
    trains = []
    for i, r in enumerate(results):
        pk = peak_pct(r)
        rides = [s for s in r["legs"] if s["kind"] == "ride"]
        bars = []
        for s in rides:
            lv = congestion_level(_ride_peak(s))
            bars.append(LEVEL_COLOR[lv[1]] if lv else NO_DATA)
        xfer = "갈아타지 않아요" if r["transfers"] == 0 else f"{r['transfers']}번 갈아타요"
        # 신분당선은 별도 운임이 붙는데 구간별 금액을 아직 넣지 않았다 → 금액을 지어내지 않고 그렇다고 쓴다
        extra = " + 신분당선 별도 운임" if any(s["line"] in SEPARATE_FARE for s in rides) else ""
        board, arrive = fmt_time(r["board"]), fmt_time(r["arrive"])
        if calm is None or pk is None:
            tip = ""
        elif i == calm:
            tip = f"이 열차가 가장 덜 붐벼요. 가장 붐빌 때 <b>{pk:.0f}%</b>예요."
        else:
            c = results[calm]
            late = round(c["arrive"] - r["arrive"])
            when = f"{late}분 늦게 도착하지만" if late > 0 else "더 일찍 도착하면서" if late < 0 else "같은 시각에 도착하면서"
            tip = (f"<b>{fmt_time(c['board'])}</b> 열차를 타면 {when}, "
                   f"가장 붐빌 때 {pk:.0f}% → <b>{peak_pct(c):.0f}%</b>로 덜 붐벼요.")
        trains.append({
            "board": board, "arrive": arrive, "bars": bars, "tip": tip, "legs": _legs(r, seats),
            "meta": f"{round(r['minutes'])}분 · {xfer} · {r['fare']:,}원{extra} (교통카드)",
            "aria": f"{board} 출발, {arrive} 도착" + (f", 가장 붐빌 때 {pk:.0f}%" if pk is not None else ""),
        })
    return {"trains": trains, "calm": calm}


def render(results: list[dict], seats=None) -> str:
    data = json.dumps(payload(results, seats), ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
