"""역 → 역 길찾기: 실제 열차 시각표로 탈 열차·환승 시점·열차 혼잡도를 계산한다.

- 경로: transit.Network.earliest_arrivals (Connection Scan). 같은 시각에 도착하는 방법이 여럿이면
  출발역에서 가장 늦게 떠나는 열차를 고른다 (괜히 일찍 나가 환승역에서 기다리지 않도록).
- 혼잡도: 서울교통공사_지하철혼잡도정보 (data.go.kr 15071311). 역·방향·30분 단위로
  '열차 한 칸 정원 대비 탄 사람' 비율(%)이다. 34%면 좌석이 모두 찬 정도, 100%면 정원만큼 탄 상태.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from src.taxi import haversine_km, subway_fare
from src.transit import TRANSIT_DIR, Network, fmt_time

DIR_KO = {"UP": "상선", "DOWN": "하선", "IN": "내선", "OUT": "외선"}

# 혼잡도(%) 단계 — 서울교통공사 기준 34%는 좌석이 다 찬 정도, 100%는 정원
LEVELS = [(34, "앉을 수 있어요", "여유"), (80, "서서 가요", "보통"), (130, "붐벼요", "붐빔"),
          (math.inf, "매우 붐벼요", "매우 붐빔")]


def congestion_level(pct: float | None) -> tuple[str, str] | None:
    """(문장, 짧은 단계) — 혼잡도 정보가 없으면 None."""
    if pct is None or (isinstance(pct, float) and math.isnan(pct)):
        return None
    return next((long, short) for lim, long, short in LEVELS if pct <= lim)


def load_congestion() -> pd.DataFrame | None:
    p = TRANSIT_DIR / "congestion.csv"
    return pd.read_csv(p) if p.exists() else None


@dataclass
class Congestion:
    table: pd.DataFrame | None

    def __post_init__(self):
        self._map = {}
        if self.table is not None:
            t = self.table
            self._map = dict(zip(zip(t["day"], t["line"], t["code"], t["direction"], t["slot"]), t["pct"]))

    def __bool__(self):
        return bool(self._map)

    def at(self, day: str, line: str, code: int | None, direction: str | None, minute: float) -> float | None:
        """그 역을 그 방향으로 떠나는 열차의 혼잡도(%). minute는 1440 이상일 수 있다(자정 이후)."""
        if code is None or direction is None:
            return None
        slot = int(minute // 30 * 30)
        return self._map.get((day, line, code, direction, slot))


def trip_direction(trip_id: str) -> str | None:
    """'7-DAY-7168-UP' -> '상선'"""
    return DIR_KO.get(str(trip_id).rsplit("-", 1)[-1])


def _transfer_meters() -> dict:
    p = TRANSIT_DIR / "transfer_times.csv"
    if not p.exists():
        return {}
    x = pd.read_csv(p)
    out = {(r.line, r.station, r.to_line): int(r.meters) for r in x.itertuples() if pd.notna(r.meters)}
    for (a, n, b), m in list(out.items()):  # 반대 방향은 같은 거리로
        out.setdefault((b, n, a), m)
    return out


_METERS: dict | None = None


def _leg_details(net: Network, cong: Congestion, day: str, legs: list[dict]) -> list[dict]:
    """path_to 결과를 화면용 단계로: 탑승(시각·방면·혼잡도) / 환승(걷는 시간·거리)."""
    global _METERS
    if _METERS is None:
        _METERS = _transfer_meters()
    out = []
    for i, leg in enumerate(legs):
        if leg["type"] == "탑승":
            stops = net.trip_stops[leg["trip"]]
            k = next(j for j, (n, t) in enumerate(stops) if n == leg["from"] and t >= leg["board_time"] - 1e-6)
            m = next(j for j in range(k + 1, len(stops)) if stops[j][0] == leg["to"])
            ride = stops[k:m + 1]
            direction = trip_direction(leg["trip"])
            # 지나는 역마다(내리는 역 제외) 그 역을 떠날 때의 혼잡도
            along = [(net.names[n], t, cong.at(day, leg["line"], net.codes.get(n), direction, t)) for n, t in ride[:-1]]
            known = [a for a in along if a[2] is not None]
            worst = max(known, key=lambda a: a[2]) if known else None
            km = sum(haversine_km(*net.coords[a], *net.coords[b]) for (a, _), (b, _) in zip(ride, ride[1:]))
            out.append({
                "kind": "ride", "line": leg["line"], "trip": leg["trip"],
                "from": net.names[leg["from"]], "to": net.names[leg["to"]],
                "board": ride[0][1], "alight": ride[-1][1], "stops": len(ride) - 1,
                "toward": net.names[stops[-1][0]], "direction": direction,
                "pct_board": along[0][2] if along else None,
                # 지나는 역마다 (역, 시각, 그 역을 떠날 때 혼잡도). 내리는 역은 혼잡도 없음
                "path": along + [(net.names[ride[-1][0]], ride[-1][1], None)],
                "after": net.names[stops[m + 1][0]] if m + 1 < len(stops) else None,   # 내린 역 다음 역 (방향)
                "worst": worst, "km": km,
            })
        else:
            a, b = leg["from"], leg["to"]
            same_name = net.names[a] == net.names[b]
            minutes = net.transfers[a][b]
            meters = _METERS.get((a[0], net.names[a], b[0])) if same_name else None
            if meters is None:
                meters = int(round(haversine_km(*net.coords[a], *net.coords[b]) * 1000 * 1.2))
            prev_ride = next((o for o in reversed(out) if o["kind"] == "ride"), None)
            out.append({
                "kind": "walk", "from_line": a[0], "to_line": b[0],
                "from": net.names[a], "to": net.names[b], "same_name": same_name,
                "minutes": minutes, "meters": meters,
                "start": prev_ride["alight"] if prev_ride else None,
                "first": i == 0,  # 출발역에서 다른 호선으로 걸어가는 경우
            })
    return out


def _search(net: Network, origin: str, dest: str, depart: float):
    arr, prev = net.earliest_arrivals(origin, depart)
    nodes = [n for n in net.nodes_of(dest) if arr.get(n, math.inf) < math.inf]
    if not nodes:
        return None
    node = min(nodes, key=lambda n: arr[n])
    legs = net.path_to(prev, node)
    rides = [l for l in legs if l["type"] == "탑승"]
    if not rides:
        return None
    return arr[node], legs


def plan_journey(net: Network, cong: Congestion, origin: str, dest: str, depart: float,
                 day: str = "DAY", alternatives: int = 1) -> list[dict]:
    """출발 시각 이후 가장 빨리 도착하는 경로 + 그다음 열차로 가는 경로(alternatives개).

    반환: [{"arrive", "board", "legs", "transfers", "minutes", "fare", "wait"}...] (도착 순)
    """
    if origin == dest:
        return []
    results, t = [], depart
    for _ in range(alternatives + 1):
        found = _search(net, origin, dest, t)
        if found is None:
            break
        arrive, legs = found
        # 같은 시각에 도착하면서 더 늦게 출발하는 열차가 있으면 그것을 쓴다 (최대 5번 미룸)
        for _ in range(5):
            first = next(l for l in legs if l["type"] == "탑승")["board_time"]
            later = _search(net, origin, dest, first + 0.01)
            if later is None or later[0] > arrive + 1e-6:
                break
            legs = later[1]
        steps = _leg_details(net, cong, day, legs)
        rides = [s for s in steps if s["kind"] == "ride"]
        board = rides[0]["board"]
        results.append({
            "arrive": arrive, "board": board, "legs": steps,
            "transfers": len(rides) - 1, "minutes": arrive - board,
            "wait": board - depart, "fare": subway_fare(sum(r["km"] for r in rides)),
        })
        t = board + 0.01  # 다음 열차부터 다시
    return results


def peak_pct(result: dict) -> float | None:
    """경로 전체에서 가장 붐빌 때의 혼잡도(%) — 열차 고르기 카드에 쓴다."""
    vals = [p for s in result["legs"] if s["kind"] == "ride" for _, _, p in s["path"] if p is not None]
    return max(vals) if vals else None


def describe(result: dict) -> list[str]:
    """화면 읽기·테스트용 한 줄 설명들 ('12:14 홍대입구 2호선 승차 (신도림 방면, 혼잡 45%)')."""
    lines = []
    for s in result["legs"]:
        if s["kind"] == "ride":
            pct = f", 혼잡 {s['pct_board']:.0f}%" if s["pct_board"] is not None else ""
            lines.append(f"{fmt_time(s['board'])} {s['from']} {s['line']} 승차 ({s['toward']} 방면{pct})")
            lines.append(f"{fmt_time(s['alight'])} {s['to']} 하차 ({s['stops']}개 역)")
        else:
            lines.append(f"{s['from']} {s['from_line']} → {s['to_line']} 갈아타기 (약 {math.ceil(s['minutes'])}분, {s['meters']}m)")
    return lines
