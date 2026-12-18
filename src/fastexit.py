"""칸별 데이터 만들기: 빠른 하차·빠른 환승 칸 + 역별 시간대 승하차 (앉아 갈 칸 찾기용)

원본
    1. 서울교통공사_빠른하차정보 API (data.go.kr 15143840) — 역·방향(다음 역)별로 계단·에스컬레이터·엘리베이터와
       가장 가까운 '칸-문' (키: DATA_GO_KR_SERVICE_KEY, https라 클라우드에서도 받을 수 있음)
    2. 국토교통부_철도역 빠른 환승 정보 (data.go.kr 15151816, CSV) — 환승 통로와 가장 가까운 '칸-문'
    3. 서울시 지하철 호선별 역별 시간대별 승하차 인원 (열린데이터광장 OA-12252) — 모든 역의 시간대별 하차 인원

사용법
    python -m src.fastexit fetch                        # 1번 API → data/raw/fastexit.json (키 필요)
    python -m src.fastexit build fastexit.json 빠른환승.csv 월별승하차.csv
결과 (data/transit/)
    fast_doors.csv    : line, station, toward(다음 역), kind(계단|에스컬레이터|엘리베이터|환승), target, car, door
    station_hourly.csv: line, station, hour, ride, alight  (최근 12개월 하루 평균)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from src.preprocess import normalize_station, read_csv_any_encoding

TRANSIT_DIR = Path(__file__).resolve().parent.parent / "data" / "transit"
API = "https://apis.data.go.kr/B553766/inout/getFstExit"
CARS = {"1호선": 10, "2호선": 10, "3호선": 10, "4호선": 10, "5호선": 8, "6호선": 8, "7호선": 8, "8호선": 6,
        "신분당선": 6}


def parse_door(v) -> tuple[int, int] | None:
    """'5-3' -> (5, 3), '3-2,3-3 사이' -> (3, 2), 'NA-NA' -> None"""
    m = re.match(r"\s*(\d+)-(\d+)", str(v))
    return (int(m.group(1)), int(m.group(2))) if m else None


def fetch(key: str, out: Path, page_size: int = 200, opener=None) -> list[dict]:
    opener = opener or (lambda u: urllib.request.urlopen(u, timeout=60).read())
    if "%" in key:
        key = urllib.parse.unquote(key)
    key = key.replace(" ", "").strip()
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({"serviceKey": key, "pageNo": page, "numOfRows": page_size, "dataType": "JSON"})
        for attempt in range(4):
            try:
                body = json.loads(opener(f"{API}?{q}"))["response"]["body"]
                break
            except Exception:  # noqa: BLE001 — 끊기면 조금 쉬었다 다시
                if attempt == 3:
                    raise
                time.sleep(2 * (attempt + 1))
        items = body.get("items") or {}
        it = items.get("item", []) if isinstance(items, dict) else items
        it = [it] if isinstance(it, dict) else it
        rows += it
        if not it or len(rows) >= int(body.get("totalCount", 0)):
            break
        page += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def exits_from_api(rows: list[dict]) -> pd.DataFrame:
    out = []
    for r in rows:
        line = str(r.get("lineNm", "")).strip()
        d = parse_door(r.get("qckgffVhclDoorNo"))
        if line not in CARS or d is None or d[0] > CARS[line]:
            continue
        out.append({"line": line, "station": normalize_station(r.get("stnNm", "")),
                    "toward": normalize_station(r.get("drtnInfo", "")), "kind": str(r.get("plfmCmgFac", "")).strip(),
                    "target": "", "car": d[0], "door": d[1]})
    return pd.DataFrame(out)


def transfers_from_molit(path, net) -> pd.DataFrame:
    """빠른 환승 CSV. '종착역명'은 진행 방향 쪽 어느 역이라서, 노선 그래프에서 그 역 쪽 이웃 역(다음 역)으로 바꾼다."""
    x = read_csv_any_encoding(path).rename(columns=lambda c: str(c).strip())
    adj: dict = {}
    for stops in net.trip_stops.values():
        for (a, _), (b, _) in zip(stops, stops[1:]):
            if a[0] == b[0]:
                adj.setdefault((a[0], net.names[a]), set()).add(net.names[b])
                adj.setdefault((a[0], net.names[b]), set()).add(net.names[a])

    def dist(line, start, first, goal, limit=60):
        """start에서 first 쪽으로 출발했을 때 goal까지 몇 역 (못 가면 None)"""
        prev, cur = start, first
        for k in range(1, limit):
            if cur == goal:
                return k
            nxt = [n for n in adj.get((line, cur), ()) if n != prev]
            if not nxt:
                return None
            prev, cur = cur, nxt[0]
        return None

    out = []
    for r in x.to_dict("records"):
        line = str(r.get("노선명", "")).strip()
        line = line if "호선" in line or line in CARS else line + "호선" if line.isdigit() else line
        if line not in CARS:
            continue
        st, goal = normalize_station(r.get("역명", "")), normalize_station(r.get("종착역명", ""))
        d = (pd.to_numeric(r.get("차량순서"), errors="coerce"), pd.to_numeric(r.get("차량출입문번호"), errors="coerce"))
        if not goal or goal == st or pd.isna(d[0]) or pd.isna(d[1]) or int(d[0]) > CARS[line]:
            continue
        cands = [(dist(line, st, n, goal), n) for n in adj.get((line, st), ())]
        cands = [c for c in cands if c[0] is not None]
        if not cands:
            continue
        toward = min(cands)[1]
        target = str(r.get("환승선명", "")).strip()
        target = target + "호선" if target.isdigit() else target
        out.append({"line": line, "station": st, "toward": toward, "kind": "환승", "target": target,
                    "car": int(d[0]), "door": int(d[1])})
    return pd.DataFrame(out).drop_duplicates()


def station_hourly(monthly_csv, months: int = 12) -> pd.DataFrame:
    from src.monthly import build_monthly
    m = build_monthly(monthly_csv, since="200001")
    last = sorted(m["month"].unique())[-months:]
    m = m[m["month"].isin(last)]
    m = m.astype({"ride": float, "alight": float, "days": float})
    m["ride"] = m["ride"] / m["days"]
    m["alight"] = m["alight"] / m["days"]
    out = m.groupby(["line", "station", "hour"], as_index=False)[["ride", "alight"]].mean().round(1)
    return out


def main():
    ap = argparse.ArgumentParser(description="앉아 갈 칸 찾기용 칸·승하차 데이터")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="빠른하차정보 API → JSON")
    f.add_argument("--out", default="data/raw/fastexit.json")
    b = sub.add_parser("build", help="JSON + 빠른 환승 CSV + 월별 승하차 → data/transit/")
    b.add_argument("fastexit_json")
    b.add_argument("fast_transfer_csv")
    b.add_argument("monthly_csv")
    a = ap.parse_args()
    if a.cmd == "fetch":
        from src.bus import secret_key
        key = os.environ.get("DATA_GO_KR_SERVICE_KEY") or secret_key()
        if not key:
            ap.error("키가 없습니다. .streamlit/secrets.toml 또는 환경변수 DATA_GO_KR_SERVICE_KEY")
        rows = fetch(key, Path(a.out))
        print(f"저장 완료: {a.out} ({len(rows)}건)")
        return
    from src.transit import Network, load_transfer_times, load_transit
    s, t, _ = load_transit(include_bus=False)
    net = Network(s, t, load_transfer_times())
    exits = exits_from_api(json.loads(Path(a.fastexit_json).read_text(encoding="utf-8")))
    xfer = transfers_from_molit(a.fast_transfer_csv, net)
    doors = pd.concat([exits, xfer], ignore_index=True).sort_values(["line", "station", "toward", "kind", "car"])
    doors.to_csv(TRANSIT_DIR / "fast_doors.csv", index=False, encoding="utf-8-sig")
    hourly = station_hourly(a.monthly_csv)
    hourly.to_csv(TRANSIT_DIR / "station_hourly.csv", index=False, encoding="utf-8-sig")
    print(f"저장 완료: fast_doors.csv (출구 {len(exits)}건 + 환승 {len(xfer)}건), station_hourly.csv ({len(hourly):,}행)")


if __name__ == "__main__":
    main()
