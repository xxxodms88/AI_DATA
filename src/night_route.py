"""막차 이후 택시비 최소화 플래너

아이디어: 출발역에서 지하철로 갈 수 있는 '모든 역'을 후보로 두고,
          (지하철 요금 + 그 역에서 목적지까지 택시 요금)이 가장 싼 역에서 내린다.
          목적지 가까이까지 지하철이 남아 있으면 택시 구간이 짧아져 요금이 크게 줄어든다.
"""
from __future__ import annotations

import math

import pandas as pd

MAX_EXTRA_MIN = 90  # 바로 택시보다 이만큼 넘게 늦으면 추천하지 않는다

from src.config import TAXI_SPEED_KMH, TAXI_WAIT_MIN, WALK_KM, WALK_SPEED_KMH
from src.taxi import fare_table, haversine_km, road_km, taxi_fare, transit_fare
from src.transit import Network, fmt_time


def _ride_info(net: Network, legs: list[dict]) -> tuple[float, list, str, list]:
    """(이동 거리 km, 지도용 구간 [(수단, 노선, [노드...])], 경로 설명, 구간별 시각 목록)"""
    km, segments, desc, timed = 0.0, [], [], []
    for leg in legs:
        if leg["type"] != "탑승":
            continue
        stops = net.ride_stops(leg["trip"], leg["from"], leg["to"], leg["board_time"])
        for a, b in zip(stops, stops[1:]):
            km += haversine_km(*net.coords[a], *net.coords[b])
        segments.append((leg["mode"], leg["line"], stops))
        desc.append(f"{leg['line']} {net.names[leg['from']]}→{net.names[leg['to']]}")
        trip_times = net.trip_stops[leg["trip"]]
        i = next(k for k, (n, t) in enumerate(trip_times) if n == leg["from"] and t >= leg["board_time"] - 1e-6)
        alight = next(t for n, t in trip_times[i + 1:] if n == leg["to"])
        timed.append({"line": leg["line"], "mode": leg["mode"], "from": net.names[leg["from"]],
                      "to": net.names[leg["to"]], "board": fmt_time(leg["board_time"]), "alight": fmt_time(alight)})
    return km, segments, " / ".join(desc), timed


def plan(net: Network, origin: str, dest: tuple[float, float], depart: float,
         outside_seoul: bool = False, time_value: float = 0.0, road=None, refine_top: int = 6) -> pd.DataFrame:
    """후보 경로표. 첫 행이 추천 경로.

    time_value: 1분을 몇 원으로 칠지. 0이면 순수하게 가장 싼 경로,
                크게 할수록 조금 비싸도 빨리 도착하는 경로를 고른다.
    road: (출발 위경도, 도착 위경도, 택시 탈 시각) -> {km, min, kakao_fare, source} | None.
          주면 직선거리로 추린 상위 refine_top개와 '바로 택시'를 실제 도로 거리·시간으로 다시 계산한다.
    """
    arr, prev = net.earliest_arrivals(origin, depart)
    best: dict = {}  # 같은 이름(환승역의 여러 호선)은 가장 빨리 도착한 노드만
    for node, t in arr.items():
        name = net.names[node]
        if not math.isinf(t) and (name not in best or t < arr[best[name]]):
            best[name] = node
    rows = []
    for name, node in best.items():
        t = arr[node]
        legs = net.path_to(prev, node)
        ride_km, segments, desc, timed = _ride_info(net, legs)
        rides = [l for l in legs if l["type"] == "탑승"]
        used_bus = any(l["mode"] != "지하철" for l in rides)
        used_subway = any(l["mode"] == "지하철" for l in rides)
        if name != origin and not rides:  # 걷기만 하고 차를 안 탄 경우
            continue

        last_km = road_km(*net.coords[node], *dest)
        if last_km <= WALK_KM:
            mode, fare_t, end = "도보", 0, t + last_km / WALK_SPEED_KMH * 60
            surcharge = "-"
        else:
            board = t + TAXI_WAIT_MIN
            mode = "택시"
            taxi_min = last_km / TAXI_SPEED_KMH * 60
            fare_t = taxi_fare(last_km, board, outside_seoul, taxi_min)
            end = board + taxi_min
            surcharge = fare_table(board)[2]
        fare_s = transit_fare(ride_km, used_subway, used_bus)
        rows.append({
            "하차 위치": name if rides else f"{name} (바로 택시)",
            "경로": desc or "-",
            "첫 탑승": fmt_time(rides[0]["board_time"]) if rides else "-",
            "하차 시각": fmt_time(t) if rides else "-",
            "대중교통 거리(km)": round(ride_km, 1),
            "대중교통 요금": fare_s,
            "심야버스": "O" if used_bus else "",
            "마지막 이동": mode,
            "택시 거리(km)": round(last_km, 1) if mode == "택시" else 0.0,
            "할증": surcharge,
            "택시 요금": fare_t,
            "총 요금": fare_s + fare_t,
            "도착 예상": fmt_time(end),
            "소요(분)": int(round(end - depart)),
            "_end": end,
            "_score": fare_s + fare_t + time_value * (end - depart),
            "_direct": not rides,
            "_node": node,
            "_taxi_board": t + TAXI_WAIT_MIN if mode == "택시" else None,
            "_road": "추정 (직선거리×1.3)" if mode == "택시" else "",
            "카카오 예상": None,
            "_segments": segments,
            "_legs": timed,
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    if road is not None:
        df = _refine(df, net, dest, depart, outside_seoul, time_value, road, refine_top)
    # 바로 택시보다 90분 넘게 늦는 방법은 싸더라도 뺀다 (예: 할증이 끝날 때까지 몇 시간 돌아가기)
    limit = _limit(df)
    if limit is not None:
        stats = df.attrs.get("road_stats")
        df = df[df["_direct"] | (df["소요(분)"] <= limit)]
        if stats is not None:
            df.attrs["road_stats"] = stats
    stats = df.attrs.get("road_stats")
    df = df.sort_values(["_score", "총 요금", "_end"]).reset_index(drop=True)
    if stats is not None:
        df.attrs["road_stats"] = stats
    return df


def _limit(df) -> float | None:
    direct = df[df["_direct"]]
    return float(direct["소요(분)"].min()) + MAX_EXTRA_MIN if not direct.empty else None


def road_fare(got: dict, board: float, outside_seoul: bool) -> int:
    """길찾기 결과로 택시 요금.

    카카오 예상 요금이 있으면 그것을 기준으로 삼고(실제 카카오 지도와 같은 값),
    카카오가 계산한 시각과 내가 탈 시각의 할증 차이만 서울시 요금표 비율로 맞춘다.
    카카오 요금이 없으면 서울시 요금표 + 도로 거리·시간으로 계산한다.
    """
    ours = taxi_fare(got["km"], board, outside_seoul, got["min"])
    if not got.get("kakao_fare") or got.get("ref_minute") is None:
        return ours
    at_board = taxi_fare(got["km"], board, False, got["min"])
    at_ref = taxi_fare(got["km"], got["ref_minute"], False, got["min"])
    outside_extra = ours - at_board                          # 시계외 할증은 서울시 요금표대로 더한다
    return int(round(got["kakao_fare"] * at_board / at_ref + outside_extra, -2))


def _refine(df, net, dest, depart, outside_seoul, time_value, road, top, max_calls: int = 20):
    """직선거리로 고른 상위 후보와 '바로 택시'의 택시 구간을 실제 도로 거리·시간으로 다시 계산.

    다시 계산하면 요금이 바뀌어 순서가 달라지므로, 1등이 실제 도로로 계산된 후보가 될 때까지
    1등을 이어서 다시 계산한다 (호출은 max_calls번까지).
    """
    stats = {"ok": 0, "fail": 0}
    tried: set = set()

    def redo(i):
        r = df.loc[i]
        tried.add(i)
        if r["마지막 이동"] != "택시":
            return
        board = float(r["_taxi_board"])
        got = road(net.coords[r["_node"]], dest, board)
        if not got:
            stats["fail"] += 1
            return
        stats["ok"] += 1
        fare_t = road_fare(got, board, outside_seoul)
        end = board + got["min"]
        total = int(r["대중교통 요금"]) + fare_t
        df.loc[i, ["택시 거리(km)", "택시 요금", "총 요금", "도착 예상", "소요(분)", "_end", "_score", "_road",
                   "카카오 예상"]] = [round(got["km"], 1), fare_t, total, fmt_time(end), int(round(end - depart)),
                                     end, total + time_value * (end - depart), got["source"], got.get("kakao_fare")]

    def allowed():
        """바로 택시보다 MAX_EXTRA_MIN 넘게 늦지 않은 후보 (바로 택시는 다시 계산된 값 기준)"""
        lim = _limit(df)
        return df[df["_direct"] | (df["소요(분)"] <= lim)] if lim is not None else df

    df = df.sort_values(["_score", "총 요금"]).reset_index(drop=True)
    for i in df[df["_direct"]].index:                      # 바로 택시부터 (90분 기준이 여기서 정해진다)
        redo(i)
    ok = allowed()
    for i in list(ok[ok["마지막 이동"] == "택시"].head(top).index):
        if len(tried) >= max_calls:
            break
        if i not in tried:
            redo(i)
    while len(tried) < max_calls:                          # 1등이 실제 도로로 계산된 후보가 될 때까지
        order = allowed().sort_values(["_score", "총 요금"]).index
        nxt = next((i for i in order[:3] if i not in tried and df.loc[i, "마지막 이동"] == "택시"), None)
        if nxt is None:
            break
        redo(nxt)
    df.attrs["road_stats"] = stats
    return df


def summary(df: pd.DataFrame) -> dict:
    best = df.iloc[0]
    direct = df[df["_direct"]]
    direct_fare = int(direct["총 요금"].min()) if not direct.empty else None
    return {
        "best": best,
        "direct_fare": direct_fare,
        "saving": (direct_fare - int(best["총 요금"])) if direct_fare is not None else 0,
    }
