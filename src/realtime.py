"""실시간 열차 위치 + 시각표로 '지금 어디쯤, 우리 역에 몇 시'를 계산한다.

실시간: 서울 열린데이터광장 '서울시 지하철 실시간 열차 위치정보'(OA-12601)
    http://swopenapi.seoul.go.kr/api/subway/{KEY}/json/realtimePosition/{시작}/{끝}/{호선명}
    열차번호(trainNo)가 서울교통공사 시각표의 열차코드와 같아서, 실시간 위치로 '얼마나 늦었는지'를 구한 뒤
    시각표의 우리 역 시각에 더하면 도착 예정 시각이 나온다.
    키는 열린데이터광장 '실시간 지하철' 인증키 (.streamlit/secrets.toml 의 SEOUL_SUBWAY_KEY).
    키가 없으면 공개 체험 키 'sample'을 쓰는데, 노선마다 열차 5대까지만 나온다.

trainSttus: 0 진입, 1 도착, 2 출발, 3 전역출발.
문이 열렸는지·닫혔는지는 공공데이터에 없다. '도착'은 역에 서서 아직 떠나지 않은 상태다.

실시간 응답이 없으면(키 없음, 네트워크 막힘, 운행 종료) 시각표만으로 위치를 추정하고 화면에 그렇다고 쓴다.
"""
from __future__ import annotations

import json
import math
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from src.transit import Network, fmt_time

API = "http://swopenapi.seoul.go.kr/api/subway/{key}/json/realtimePosition/0/{n}/{line}"
STATUS = {"0": "진입", "1": "도착", "2": "출발", "3": "전역출발"}
# updnLine: 0 = 상행·내선, 1 = 하행·외선 → 시각표 trip_id 끝의 방향 코드
DIR_CODE = {("2호선", "0"): "IN", ("2호선", "1"): "OUT"}


def dir_code(line: str, updn: str) -> str:
    return DIR_CODE.get((line, str(updn)), "UP" if str(updn) == "0" else "DOWN")


def api_key() -> tuple[str, bool]:
    """(키, 체험 키인지). secrets.toml → 환경변수 → 'sample'."""
    key = os.environ.get("SEOUL_SUBWAY_KEY", "").strip()
    if not key:
        try:
            import streamlit as st
            key = str(st.secrets.get("SEOUL_SUBWAY_KEY", "")).strip()
        except Exception:  # noqa: BLE001 — secrets.toml이 없을 때
            key = ""
    return (key, False) if key else ("sample", True)


def fetch_positions(line: str, key: str, opener=None, timeout: float = 6) -> list[dict]:
    """노선의 실시간 열차 위치 목록. 실패하면 빈 목록 (화면은 시각표 추정으로 넘어간다)."""
    url = API.format(key=urllib.parse.quote(key), n=5 if key == "sample" else 200, line=urllib.parse.quote(line))
    opener = opener or (lambda u: urllib.request.urlopen(u, timeout=timeout).read())
    try:
        data = json.loads(opener(url))
    except Exception:  # noqa: BLE001 — 네트워크·형식 오류는 '실시간 없음'으로
        return []
    return parse_positions(data, line)


def parse_positions(data: dict, line: str) -> list[dict]:
    rows = data.get("realtimePositionList") or []
    out = []
    for r in rows:
        try:
            t = datetime.strptime(r["recptnDt"], "%Y-%m-%d %H:%M:%S")
        except (KeyError, ValueError):
            continue
        out.append({
            "train_no": str(r.get("trainNo", "")).strip(),
            "station": normalize(r.get("statnNm", "")),
            "status": STATUS.get(str(r.get("trainSttus")), "운행"),
            "dir": dir_code(line, r.get("updnLine")),
            "terminus": normalize(r.get("statnTnm", "")),
            "express": str(r.get("directAt")) == "1",
            "last_train": str(r.get("lstcarAt")) == "1",
            "received": t,
        })
    return out


def normalize(name: str) -> str:
    from src.preprocess import normalize_station
    return normalize_station(str(name)) if name else ""


def minute_of(dt: datetime) -> float:
    """시각표와 같은 '분' 단위 (새벽 4시 전은 1440 이상)."""
    m = dt.hour * 60 + dt.minute + dt.second / 60
    return m + 1440 if m < 240 else m


# ------------------------------------------------------------------ 역 기준 다음 열차
@dataclass
class Approach:
    trip: str
    train_no: str
    terminus: str
    eta: float              # 우리 역 도착 예정 (분)
    scheduled: float        # 시각표 시각 (분)
    delay: float            # 늦은 분 (실시간이 없으면 0)
    where: str              # 지금 위치 설명
    stops_away: int         # 몇 정거장 전
    live: bool              # 실시간 위치인지
    age_s: float | None     # 실시간 정보가 몇 초 전 것인지
    last_train: bool
    path: list              # (역, 시각표 시각) — 우리 역까지 남은 구간 (지도용)
    pos_index: int          # path 안에서 지금 위치 (역에 있으면 그 역, 역 사이면 앞 역 + 0.5)


def _trip_parts(trip: str):
    # '7-DAY-7417-DOWN' / '신분당선-DAY-B344-UP'
    parts = trip.rsplit("-", 3)
    return parts[-2], parts[-1]


def _sched_index(stops, t):
    """시각표만 볼 때 지금 위치: (앞 역 index, 역에 서 있음?)"""
    for k in range(len(stops) - 1):
        if stops[k][1] <= t < stops[k + 1][1]:
            at_stop = t - stops[k][1] < 0.5
            return k, at_stop
    return (len(stops) - 1, True) if stops and t >= stops[-1][1] else (0, False)


def station_board(net: Network, line: str, station: str, now: float, live: list[dict],
                  horizon: float = 40, per_dir: int = 3, received_now: datetime | None = None) -> dict:
    """우리 역(line, station)으로 오는 열차를 방면별로. 반환: {다음 역(방면): [Approach...]}"""
    node = (line, station)
    live_by_no = {p["train_no"]: p for p in live}
    boards: dict = {}
    for trip, stops in net.trip_stops.items():
        if not trip.startswith(line.replace("호선", "") + "-") and not trip.startswith(line + "-"):
            continue
        idx = next((i for i, (n, _) in enumerate(stops) if n == node), None)
        if idx is None or idx == len(stops) - 1:     # 우리 역을 안 지나거나 여기서 끝나는 열차
            continue
        sched = stops[idx][1]
        if not (now - 5 <= sched <= now + horizon):
            continue
        train_no, _ = _trip_parts(trip)
        names = [net.names[n] for n, _ in stops]
        lv = live_by_no.get(train_no)
        delay, where, pos, is_live, age = 0.0, "", None, False, None
        if lv and lv["station"] in names:
            k = names.index(lv["station"])
            # 같은 역 이름이 두 번 나오는 순환선은 우리 역보다 앞의 것
            if k > idx and lv["station"] in names[:idx + 1]:
                k = names[:idx + 1].index(lv["station"])
            got = minute_of(lv["received"])
            if lv["status"] == "전역출발" and k > 0:
                delay = got - stops[k - 1][1]
                pos = k - 0.5
                where = f"{names[k - 1]} 출발, {names[k]}로 가는 중"
            elif lv["status"] == "출발":
                delay = got - stops[k][1]
                pos = k + 0.5 if k < len(names) - 1 else k
                where = f"{names[k]} 출발" + (f", {names[k + 1]}로 가는 중" if k + 1 < len(names) else "")
            elif lv["status"] == "진입":
                delay = got - (stops[k][1] - 0.5)
                pos = k - 0.25
                where = f"{names[k]}에 들어오는 중"
            else:  # 도착
                delay = got - (stops[k][1] - 0.5)
                pos = k
                where = f"{names[k]}에 서 있어요"
            delay = max(-3.0, min(30.0, delay))
            is_live = True
            if received_now is not None:
                age = (received_now - lv["received"]).total_seconds()
        else:
            k, at = _sched_index(stops, now)
            pos = k if at else k + 0.5
            if now < stops[0][1]:
                where, pos = f"{names[0]}에서 출발 전 ({fmt_time(stops[0][1])} 출발)", 0
            elif at:
                where = f"{names[k]}에 있을 시각"
            else:
                where = f"{names[k]}–{names[min(k + 1, len(names) - 1)]} 사이일 시각"
        if pos is not None and pos > idx:              # 이미 우리 역을 지나감
            continue
        eta = sched + delay
        if eta < now - 0.5:
            continue
        start = max(0, idx - 5)
        toward = names[idx + 1]   # 방면 = 우리 역 다음 역
        boards.setdefault(toward, []).append(Approach(
            trip=trip, train_no=train_no, terminus=names[-1], eta=eta, scheduled=sched, delay=delay,
            where=where, stops_away=max(0, idx - math.ceil(pos)), live=is_live, age_s=age,
            last_train=bool(lv and lv["last_train"]),
            path=[(names[i], stops[i][1]) for i in range(start, idx + 1)], pos_index=pos - start))
    for term in boards:
        boards[term] = sorted(boards[term], key=lambda a: a.eta)[:per_dir]
    return dict(sorted(boards.items(), key=lambda kv: kv[1][0].eta))


def line_order(net: Network, line: str) -> list[str]:
    """노선의 역 순서: 가장 많은 역을 지나는 열차의 순서 + 그 열차가 안 지나는 역(지선)은 뒤에."""
    best: list = []
    for trip, stops in net.trip_stops.items():
        if stops and stops[0][0][0] == line and len(stops) > len(best):
            best = stops
    order = []
    for n, _ in best:
        nm = net.names[n]
        if nm not in order:
            order.append(nm)
    rest = sorted(net.names[n] for n in net.coords if n[0] == line and net.names[n] not in order)
    return order + rest
