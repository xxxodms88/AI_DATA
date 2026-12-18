"""심야버스(N버스)를 지하철과 같은 시간표 형식으로 바꿔서 함께 탐색한다.

필요한 파일 (data/transit/)
    bus_routes.csv   : route, seq, stop_id, stop_name, lat, lon     (노선별 정류장 순서·좌표)
    bus_schedule.csv : route, first, last, headway_min              (기점 첫차·막차 시각, 배차간격)

bus_routes.csv 만들기
    서울 열린데이터광장 '서울시 버스 노선 정보 조회'(OA-1095)의
    '서울시버스노선별정류소정보(날짜).xlsx'(또는 예전 CSV)를 받아서
        python -m src.bus convert 받은파일.xlsx --routes N13 N16 N61
    처럼 필요한 N버스 노선만 뽑는다. (좌표가 위경도(WGS84)인 파일이어야 함)
    첫차·막차·배차간격은 이 파일에 없다. 둘 중 하나로 bus_schedule.csv를 만든다.
      - API: python -m src.bus schedule --key 인증키   (서울특별시_노선정보조회 서비스, data.go.kr 15000193)
      - 손으로: bus_schedule_template.csv를 서울버스 앱 값으로 채워 bus_schedule.csv로 저장

배차간격 기반이라 실제 버스 도착 시각과는 몇 분씩 차이가 날 수 있다.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.taxi import haversine_km

TRANSIT_DIR = Path(__file__).resolve().parent.parent / "data" / "transit"
BUS_SPEED_KMH = 25      # 심야 버스 평균 주행 속도
BUS_DWELL_MIN = 0.5     # 정류장 정차 시간
ROAD_FACTOR_BUS = 1.25  # 정류장 사이 직선거리 -> 도로거리

# 샘플(가짜) 심야버스: 숭실대입구역 ~ 노원역을 7호선과 비슷하게 잇는 '가상의' 노선
_SAMPLE_PATH = ["숭실대입구", "남성", "이수", "고속터미널", "논현", "강남구청", "청담", "건대입구",
                "군자", "중곡", "상봉", "먹골", "태릉입구", "공릉", "하계", "중계", "노원"]


def _hhmm(s) -> float:
    from src.transit import parse_time

    return parse_time(s)


def turnaround_index(pts: list, loop_km: float = 1.5) -> int | None:
    """기점과 종점이 가까운(왕복) 노선이면 기점에서 가장 먼 정류장의 순번, 아니면 None."""
    if len(pts) < 3 or haversine_km(*pts[0], *pts[-1]) > loop_km:
        return None
    far = max(range(len(pts)), key=lambda i: haversine_km(*pts[0], *pts[i]))
    return far if 0 < far < len(pts) - 1 else None


def build_timetable(routes: pd.DataFrame, schedule: pd.DataFrame,
                    mode: str = "심야버스") -> tuple[pd.DataFrame, pd.DataFrame]:
    """노선·배차 정보 -> (stations, timetable) (transit.Network 형식)"""
    routes = routes.copy()
    routes["stop_id"] = routes["stop_id"].astype(str)
    stations = (routes.drop_duplicates(["route", "stop_id"])
                .rename(columns={"route": "line", "stop_id": "station", "stop_name": "name"})
                [["line", "station", "name", "lat", "lon"]])
    stations["mode"] = mode

    rows = []
    for sch in schedule.itertuples():
        r = routes[routes["route"] == sch.route].sort_values("seq")
        if r.empty:
            continue
        run = [0.0]
        pts = list(zip(r["lat"], r["lon"]))
        for a, b in zip(pts, pts[1:]):
            km = haversine_km(*a, *b) * ROAD_FACTOR_BUS
            run.append(run[-1] + km / BUS_SPEED_KMH * 60 + BUS_DWELL_MIN)
        # 왕복 노선(기점으로 돌아오는 노선)은 회차지(기점에서 가장 먼 정류장)에서 나눈다.
        # 나누지 않으면 회차지를 지나 반대 방향으로 계속 타는 비현실적인 경로가 나온다.
        cut = turnaround_index(pts)
        parts = [(0, cut), (cut, len(pts) - 1)] if cut else [(0, len(pts) - 1)]
        stops = list(r["stop_id"])
        t, last, k = _hhmm(sch.first), _hhmm(sch.last), 0
        if last < t:  # 예: 첫차 23:30, 막차 04:20 → 막차는 다음 날
            last += 1440
        while t <= last + 1e-6:
            for p, (i0, i1) in enumerate(parts):
                trip = f"{sch.route}_{k}" + (f"_{'ab'[p]}" if cut else "")
                for stop, dt in zip(stops[i0:i1 + 1], run[i0:i1 + 1]):
                    rows.append({"trip_id": trip, "line": sch.route, "station": stop, "time": round(t + dt, 1)})
            t += float(sch.headway_min)
            k += 1
    return stations, pd.DataFrame(rows, columns=["trip_id", "line", "station", "time"])


def sample_bus() -> tuple[pd.DataFrame, pd.DataFrame]:
    """가짜 노선 'N샘플' (왕복). 정류장은 지하철역에서 약 60m 떨어진 곳에 둔다."""
    from src.transit import _LINE7

    coords = {n: (la, lo) for n, la, lo in _LINE7}
    path = _SAMPLE_PATH + _SAMPLE_PATH[-2::-1]  # 노원에서 다시 숭실대입구로
    routes = pd.DataFrame([
        {"route": "N샘플", "seq": i, "stop_id": f"NS{i:02d}", "stop_name": f"{n}역",
         "lat": coords[n][0], "lon": coords[n][1] + 0.0007}
        for i, n in enumerate(path)
    ])
    schedule = pd.DataFrame([{"route": "N샘플", "first": "23:40", "last": "03:30", "headway_min": 30}])
    return build_timetable(routes, schedule)


def load_bus(allow_sample: bool) -> tuple[pd.DataFrame, pd.DataFrame, str] | None:
    rp, sp = TRANSIT_DIR / "bus_routes.csv", TRANSIT_DIR / "bus_schedule.csv"
    if rp.exists() and sp.exists():
        st, tt = build_timetable(pd.read_csv(rp), pd.read_csv(sp))
        tt["time"] = tt["time"].astype(float)
        return st, tt, "실제"
    if allow_sample:
        st, tt = sample_bus()
        return st, tt, "샘플"
    return None


# ------------------------------------------------------------------ 변환 스크립트
_COLS = {
    "route": ["노선명", "ROUTE_NM", "노선번호", "노선"],
    "seq": ["순번", "SEQ", "STATION_ORD", "정류소순번", "정류장순번"],
    "stop_id": ["ARS-ID", "ARS_ID", "정류소번호(ARS_ID)", "ARSID", "정류소번호", "NODE_ID", "표준ID"],
    "stop_name": ["정류소명", "정류장명", "STATION_NM", "NODE_NM", "역명"],
    "lon": ["X좌표", "GPS_X", "X", "경도"],
    "lat": ["Y좌표", "GPS_Y", "Y", "위도"],
}


ROUTE_ID_COLS = ["ROUTE_ID", "노선ID", "노선_ID", "busRouteId"]


def convert(src_csv: str, routes: list[str] | None, out_dir: Path = TRANSIT_DIR, night_only: bool = False) -> Path:
    """정류장 목록 → bus_routes.csv. routes를 비우고 night_only=True면 N으로 시작하는 노선 전부."""
    from src.preprocess import read_csv_any_encoding

    if str(src_csv).lower().endswith((".xlsx", ".xls")):  # 2025년 이후 파일은 엑셀로 배포됨
        raw = pd.read_excel(src_csv)
    else:
        raw = read_csv_any_encoding(src_csv)
    raw = raw.rename(columns=lambda c: str(c).strip())
    mapping = {}
    for key, cands in _COLS.items():
        found = next((c for c in cands if c in raw.columns), None)
        if not found:
            raise SystemExit(f"'{key}' 컬럼을 찾지 못했습니다. 파일 컬럼: {list(raw.columns)}")
        mapping[found] = key
    rid = next((c for c in ROUTE_ID_COLS if c in raw.columns), None)
    if rid:
        mapping[rid] = "route_id"
    cols = list(_COLS) + (["route_id"] if rid else [])
    df = raw.rename(columns=mapping)[cols]
    df["route"] = df["route"].astype(str).str.strip()
    if routes:
        df = df[df["route"].isin(routes)]
    elif night_only:
        df = df[df["route"].str.match(r"^N\d")]
    if df.empty:
        raise SystemExit(f"노선 {routes or 'N버스'}를 찾지 못했습니다.")
    if not (df["lat"].between(33, 39).all() and df["lon"].between(124, 132).all()):
        raise SystemExit("좌표가 위경도(WGS84)가 아닌 것 같습니다. 위경도 좌표가 들어 있는 파일을 받아 주세요.")

    out_dir.mkdir(parents=True, exist_ok=True)
    rp = out_dir / "bus_routes.csv"
    df.sort_values(["route", "seq"]).to_csv(rp, index=False, encoding="utf-8-sig")
    # 첫차·막차·배차는 이 파일에 없다. 지어낸 값이 실제처럼 쓰이지 않도록 bus_schedule.csv는 만들지 않고,
    # 빈 틀만 남긴다. 실제 값은 `python -m src.bus schedule`(API) 또는 서울버스 앱을 보고 채운다.
    tp = out_dir / "bus_schedule_template.csv"
    pd.DataFrame([{"route": r, "first": "", "last": "", "headway_min": ""}
                  for r in sorted(df["route"].unique())]).to_csv(tp, index=False, encoding="utf-8-sig")
    print(f"저장 완료: {rp} (노선 {df['route'].nunique()}개, 정류장 {len(df)}개)")
    print(f"빈 틀: {tp} — 채워서 bus_schedule.csv로 저장하거나 `python -m src.bus schedule`을 실행하세요.")
    return rp


# ------------------------------------------------------------------ 첫차·막차·배차 (API)
API_URL = "http://ws.bus.go.kr/api/rest/busRouteInfo/getRouteInfo"


def _api_hhmm(ts: str) -> str:
    """API의 '20261202233000' 또는 '2330' → '23:30'"""
    ts = str(ts).strip()
    hhmm = ts[8:12] if len(ts) >= 12 else ts[:4]
    return f"{hhmm[:2]}:{hhmm[2:4]}"


def parse_route_info(payload: dict) -> dict:
    """노선정보조회(getRouteInfo) 응답 → {first, last, headway_min}"""
    items = (payload.get("msgBody") or {}).get("itemList") or []
    if not items:
        head = payload.get("msgHeader") or {}
        raise ValueError(f"응답에 노선 정보가 없습니다: {head.get('headerMsg', payload)}")
    it = items[0] if isinstance(items, list) else items
    return {"first": _api_hhmm(it["firstBusTm"]), "last": _api_hhmm(it["lastBusTm"]), "headway_min": int(it["term"])}


def fetch_schedule(key: str, routes_csv: Path = TRANSIT_DIR / "bus_routes.csv",
                   out: Path = TRANSIT_DIR / "bus_schedule.csv", opener=None) -> pd.DataFrame:
    """서울특별시_노선정보조회 서비스(data.go.kr 15000193)로 노선마다 첫차·막차·배차간격을 받는다.

    key: 공공데이터포털에서 받은 일반 인증키 (Decoding 키). 코드나 저장소에 적지 말 것.
    """
    import json
    import urllib.parse
    import urllib.request

    import urllib.error

    # Encoding 키(%2B, %3D 같은 글자가 든 키)를 넣었으면 Decoding 키로 바꾼다. 아래에서 한 번 더 인코딩하기 때문.
    if "%" in key:
        key = urllib.parse.unquote(key)
    key = key.strip()
    opener = opener or (lambda url: urllib.request.urlopen(url, timeout=20).read())
    r = pd.read_csv(routes_csv, dtype=str)
    if "route_id" not in r:
        raise SystemExit("bus_routes.csv에 route_id가 없습니다. 최신 OA-1095 파일로 convert를 다시 실행하세요.")
    rows = []
    for route, rid in r.drop_duplicates("route")[["route", "route_id"]].itertuples(index=False):
        url = API_URL + "?" + urllib.parse.urlencode({"serviceKey": key, "busRouteId": rid, "resultType": "json"})
        try:
            body = opener(url)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                try:
                    server = json.loads(e.read().decode("utf-8")).get("message", "")
                except Exception:  # noqa: BLE001 — 안내문만 덜 자세해질 뿐
                    server = ""
                raise SystemExit(
                    f"인증키가 거부되었습니다 (HTTP {e.code}){': ' + server if server else ''}. 확인할 것:\n"
                    "  1) 공공데이터포털에서 '서울특별시_노선정보조회 서비스'(15000193)를 활용신청했는지 (다른 API 키는 안 됨)\n"
                    "  2) 승인 직후·재발급 직후에는 키가 퍼지기까지 1~2시간 걸릴 수 있음 → 잠시 뒤 다시 실행\n"
                    "  3) .streamlit/secrets.toml에 따옴표 안 공백 없이 키만 들어 있는지") from None
            raise
        info = parse_route_info(json.loads(body))
        rows.append({"route": route, **info})
        print(f"  {route}: 첫차 {info['first']}, 막차 {info['last']}, 배차 {info['headway_min']}분")
    df = pd.DataFrame(rows)
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"저장 완료: {out} ({len(df)}개 노선)")
    return df


SECRETS = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"


def secret_key(path: Path = SECRETS) -> str | None:
    """.streamlit/secrets.toml의 DATA_GO_KR_SERVICE_KEY (저장소에 올라가지 않는 파일)."""
    if not path.exists():
        return None
    import tomllib
    with open(path, "rb") as f:
        return (tomllib.load(f).get("DATA_GO_KR_SERVICE_KEY") or "").strip() or None


def main():
    ap = argparse.ArgumentParser(description="심야버스 노선 데이터 변환")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("convert", help="서울시버스노선별정류소정보 xlsx/csv -> bus_routes.csv")
    c.add_argument("csv")
    c.add_argument("--routes", nargs="+", help="예: N13 N16 N61 (비우면 --night)")
    c.add_argument("--night", action="store_true", help="N으로 시작하는 심야버스 노선 전부")
    s = sub.add_parser("schedule", help="API로 첫차·막차·배차간격 받기 → bus_schedule.csv")
    s.add_argument("--key", help="공공데이터포털 인증키(Decoding). 비우면 환경변수 DATA_GO_KR_SERVICE_KEY, 그다음 .streamlit/secrets.toml")
    args = ap.parse_args()
    if args.cmd == "convert":
        if not args.routes and not args.night:
            ap.error("--routes 또는 --night 중 하나를 주세요")
        convert(args.csv, args.routes, night_only=args.night)
    else:
        import os
        key = args.key or os.environ.get("DATA_GO_KR_SERVICE_KEY") or secret_key()
        if not key:
            ap.error("인증키가 없습니다. .streamlit/secrets.toml에 DATA_GO_KR_SERVICE_KEY = \"키\" 를 넣거나 "
                     "환경변수 DATA_GO_KR_SERVICE_KEY를 설정하세요")
        fetch_schedule(key)


if __name__ == "__main__":
    main()
