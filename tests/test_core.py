"""핵심 로직 테스트: python -m pytest -q"""
import pandas as pd

from src.analysis import compare_groups, detect_peaks, hourly_profile
from src.clustering import cluster_stations, station_ratio_vectors
from src.data_loader import add_features
from src.preprocess import clean, parse_hour, standardize
from src.recommend import recommend
from src.sample_data import make_sample

DF = add_features(make_sample(years=(2025,)))


def test_parse_hour():
    assert parse_hour("05~06") == 5
    assert parse_hour("06시이전") == 5
    assert parse_hour("24시이후") == 24
    assert parse_hour("08시-09시 승차인원") == 8


def test_standardize_format_a():
    raw = pd.DataFrame({
        "날짜": ["2019-03-04"] * 2, "호선": ["7호선"] * 2, "역번호": [2738] * 2,
        "역명": ["숭실대입구(살피재)"] * 2, "구분": ["승차", "하차"],
        "05~06": [10, 3], "08~09": [1000, 2000],
    })
    out = clean(standardize(raw))
    row = out[out["hour"] == 8].iloc[0]
    assert row["station"] == "숭실대입구" and row["ride"] == 1000 and row["alight"] == 2000


def test_standardize_format_b():
    raw = pd.DataFrame({"사용월": [202105], "호선명": ["7"], "지하철역": ["숭실대입구"],
                        "08시-09시 승차인원": [5], "08시-09시 하차인원": [7]})
    out = clean(standardize(raw))
    assert out.iloc[0]["date"] == pd.Timestamp("2021-05-01") and out.iloc[0]["line"] == "7호선"


def test_profile_and_peaks():
    prof = hourly_profile(DF, "숭실대입구", day_type="평일")
    assert len(prof) == 20 and prof["mean"].gt(0).all()
    assert not detect_peaks(prof).empty


def test_recommend_picks_min():
    prof = hourly_profile(DF, "숭실대입구", day_type="평일")
    rec = recommend(prof, 8, 2)
    assert rec["best_hour"] in (6, 7, 8)
    assert rec["saving_pct"] >= 0


def test_compare_semester():
    res = compare_groups(DF, "숭실대입구", "period", "학기", "방학")
    assert res["유의(p<0.05)"].any()


def test_clustering():
    X = station_ratio_vectors(DF)
    result, centers = cluster_stations(X, 3)
    assert set(result["station"]) == set(X.index) and len(centers) == 3


# ---------------- 막차 택시비 기능 ----------------
from src.night_route import plan, summary  # noqa: E402
from src.taxi import subway_fare, taxi_fare  # noqa: E402
from src.transit import Network, load_transit, parse_time  # noqa: E402


def test_taxi_fare_table():
    assert taxi_fare(1.0, parse_time("12:00")) == 4800        # 기본거리 이내
    assert taxi_fare(1.0, parse_time("23:30")) == 6700        # 심야 40%
    assert taxi_fare(1.0, parse_time("22:30")) == 5800        # 심야 20%
    assert taxi_fare(1.6 + 0.131, parse_time("12:00")) == 4900
    assert taxi_fare(5, parse_time("01:00"), outside_seoul=True) > taxi_fare(5, parse_time("01:00"))


def test_subway_fare():
    assert subway_fare(0) == 0 and subway_fare(10) == 1550
    assert subway_fare(10.1) == 1650 and subway_fare(15) == 1650 and subway_fare(15.1) == 1750


def test_parse_time_after_midnight():
    assert parse_time("00:10") == 1450 and parse_time("24:10") == 1450 and parse_time("23:50") == 1430


def _tiny_network():
    """A - B - C 한 줄 + B에서 다른 호선 X로 환승 가능한 작은 노선"""
    st = pd.DataFrame([
        ("1호선", "A", 0, 37.50, 127.00), ("1호선", "B", 1, 37.52, 127.00), ("1호선", "C", 2, 37.54, 127.00),
        ("2호선", "B", 0, 37.52, 127.00), ("2호선", "X", 1, 37.52, 127.05),
    ], columns=["line", "station", "seq", "lat", "lon"])
    tt = pd.DataFrame([
        ("t1", "1호선", "A", "23:50"), ("t1", "1호선", "B", "23:55"), ("t1", "1호선", "C", "24:00"),
        ("t2", "1호선", "A", "24:10"), ("t2", "1호선", "B", "24:15"),          # 막차는 B까지만
        ("u1", "2호선", "B", "24:01"), ("u1", "2호선", "X", "24:06"),           # 환승 막차
    ], columns=["trip_id", "line", "station", "time"])
    tt["time"] = tt["time"].map(parse_time)
    return Network(st, tt)


def test_last_train_cuts_route():
    net = _tiny_network()
    arr, _ = net.earliest_arrivals("A", parse_time("23:45"))
    assert arr[("1호선", "C")] == parse_time("24:00")
    assert arr[("2호선", "X")] == parse_time("24:06")            # 23:55 B 도착 + 환승 5분 <= 24:01
    arr, _ = net.earliest_arrivals("A", parse_time("24:05"))
    assert arr[("1호선", "B")] == parse_time("24:15")
    assert arr[("1호선", "C")] == float("inf")                     # 막차가 B에서 끝남
    assert arr[("2호선", "X")] == float("inf")                     # 환승 열차도 이미 끊김


def test_plan_prefers_subway_then_taxi():
    net = _tiny_network()
    dest = (37.60, 127.00)                                         # C보다 더 북쪽
    df = plan(net, "A", dest, parse_time("24:05"))
    s = summary(df)
    assert s["best"]["하차 위치"] == "B" and s["saving"] > 0


def test_sample_network_runs():
    stations, tt, _ = load_transit()
    net = Network(stations, tt)
    df = plan(net, "숭실대입구", net.coords[("7호선", "노원")], parse_time("00:20"))
    assert not df.empty and df.iloc[0]["총 요금"] <= df[df["_direct"]]["총 요금"].min()


# ---------------- 심야버스 ----------------
from src.bus import build_timetable, convert, sample_bus  # noqa: E402
from src.taxi import transit_fare  # noqa: E402


def test_bus_timetable_from_headway():
    routes = pd.DataFrame([("N1", 0, "100", "가", 37.50, 127.0), ("N1", 1, "101", "나", 37.51, 127.0)],
                          columns=["route", "seq", "stop_id", "stop_name", "lat", "lon"])
    sch = pd.DataFrame([{"route": "N1", "first": "23:30", "last": "00:30", "headway_min": 30}])
    st, tt = build_timetable(routes, sch)
    assert tt["trip_id"].nunique() == 3                      # 23:30, 24:00, 24:30
    assert set(st["name"]) == {"가", "나"} and (st["mode"] == "심야버스").all()


def test_subway_then_walk_to_night_bus():
    """지하철로 B까지 간 뒤 근처 정류장(80m)까지 걸어가 심야버스로 갈아타는 경로를 찾는다."""
    sub_st = pd.DataFrame([("1호선", "A", 0, 37.50, 127.00), ("1호선", "B", 1, 37.52, 127.00)],
                          columns=["line", "station", "seq", "lat", "lon"])
    sub_st["name"], sub_st["mode"] = sub_st["station"], "지하철"
    sub_tt = pd.DataFrame([("t1", "1호선", "A", "24:00"), ("t1", "1호선", "B", "24:05")],
                          columns=["trip_id", "line", "station", "time"])
    routes = pd.DataFrame([("N9", 0, "900", "B정류장", 37.5207, 127.0), ("N9", 1, "901", "먼곳", 37.62, 127.0)],
                          columns=["route", "seq", "stop_id", "stop_name", "lat", "lon"])
    bus_st, bus_tt = build_timetable(routes, pd.DataFrame(
        [{"route": "N9", "first": "24:10", "last": "24:10", "headway_min": 30}]))
    tt = pd.concat([sub_tt.assign(time=sub_tt["time"].map(parse_time)), bus_tt], ignore_index=True)
    net = Network(pd.concat([sub_st, bus_st], ignore_index=True), tt)

    arr, prev = net.earliest_arrivals("A", parse_time("23:55"))
    far = ("N9", "901")
    assert arr[far] < float("inf")
    legs = net.path_to(prev, far)
    assert [l["type"] for l in legs] == ["탑승", "환승", "탑승"]
    df = plan(net, "A", (37.625, 127.0), parse_time("23:55"))
    best = df.iloc[0]
    assert best["하차 위치"] == "먼곳" and best["심야버스"] == "O"
    assert best["대중교통 요금"] == transit_fare(best["대중교통 거리(km)"], True, True)


def test_transit_fare_combos():
    assert transit_fare(5, False, True) == 2500
    assert transit_fare(5, True, False) == 1550
    assert transit_fare(12, True, True) == 2600


def test_time_value_prefers_faster():
    stations, tt, _ = load_transit()
    net = Network(stations, tt)
    dest = net.coords[("7호선", "노원")]
    cheap = plan(net, "숭실대입구", dest, parse_time("00:20"), time_value=0).iloc[0]
    fast = plan(net, "숭실대입구", dest, parse_time("00:20"), time_value=500).iloc[0]
    assert cheap["총 요금"] <= fast["총 요금"] and fast["소요(분)"] <= cheap["소요(분)"]


def test_sample_bus_loop_is_consistent():
    st, tt = sample_bus()
    assert tt.groupby("trip_id")["time"].apply(lambda s: s.is_monotonic_increasing).all()


def test_convert_bus_csv(tmp_path):
    src = tmp_path / "raw.csv"
    pd.DataFrame({"노선명": ["N61", "N61", "100"], "순번": [1, 2, 1], "ARS-ID": ["1", "2", "3"],
                  "정류소명": ["가", "나", "다"], "X좌표": [126.9, 126.91, 127.0], "Y좌표": [37.5, 37.51, 37.6]}
                 ).to_csv(src, index=False, encoding="cp949")
    out = convert(str(src), ["N61"], tmp_path)
    df = pd.read_csv(out)
    assert list(df["stop_name"]) == ["가", "나"]
    assert (tmp_path / "bus_schedule_template.csv").exists() and not (tmp_path / "bus_schedule.csv").exists()


def test_convert_bus_xlsx(tmp_path):
    src = tmp_path / "raw.xlsx"
    pd.DataFrame({"노선ID": [1, 1], "노선명": ["N61", "N61"], "순번": [1, 2], "NODE_ID": [10, 11],
                  "ARS_ID": ["01001", "01002"], "정류소명": ["가", "나"],
                  "X좌표": [126.9, 126.91], "Y좌표": [37.5, 37.51]}).to_excel(src, index=False)
    out = convert(str(src), ["N61"], tmp_path)
    assert list(pd.read_csv(out)["stop_name"]) == ["가", "나"]



# ---------------- 2025~2026 월별 데이터 ----------------
from src.analysis import compare_years, latest_month_fact  # noqa: E402
from src.data_loader import MONTHLY_PATH  # noqa: E402
from src.monthly import build_monthly  # noqa: E402


def _monthly_csv(tmp_path):
    rows = []
    for ym, v in [("202509", 100), ("202510", 200), ("202609", 110), ("202610", 260)]:
        rows.append({"사용월": ym, "호선명": "7호선", "지하철역": "숭실대입구(살피재)",
                     "08시-09시 승차인원": v * 30, "08시-09시 하차인원": v * 30, "작업일자": "20261103"})
    rows.append(dict(rows[-1]))  # 원본에 있는 중복 행 흉내 (2026-10이 두 번)
    p = tmp_path / "monthly.csv"
    pd.DataFrame(rows).to_csv(p, index=False, encoding="cp949")
    return p


def test_build_monthly_drops_duplicate_rows(tmp_path):
    m = build_monthly(_monthly_csv(tmp_path), since="202501")
    oct26 = m[(m["month"] == "2026-10-01") & (m["hour"] == 8)]
    assert len(oct26) == 1 and oct26.iloc[0]["ride"] == 260 * 30   # 두 배로 더해지지 않음
    assert set(m["station"]) == {"숭실대입구"} and (m["days"] > 27).all()


def test_monthly_year_compare_and_latest_fact(tmp_path):
    m = build_monthly(_monthly_csv(tmp_path), since="202501")
    m["year"], m["month_num"] = m["month"].dt.year, m["month"].dt.month
    for c in ("ride", "alight"):
        m[f"{c}_day"] = m[c] / m["days"]
    m["total_day"] = m["ride_day"] + m["alight_day"]
    res = compare_years(m, "숭실대입구", 2025, 2026)
    row = res[res["hour"] == 8].iloc[0]
    assert row["2026"] > row["2025"]
    fact = latest_month_fact(m, "숭실대입구")
    assert fact["month"] == pd.Timestamp("2026-10-01") and round(fact["change_pct"]) == 30


def test_real_processed_data_if_present():
    """저장소에 실제 데이터가 있으면 기본 상태를 확인 (없으면 건너뜀)."""
    from src.data_loader import PROCESSED_PATH, load_data, load_monthly
    if not (PROCESSED_PATH.exists() and MONTHLY_PATH.exists()):
        return
    df, is_sample = load_data()
    m = load_monthly()
    assert not is_sample and "숭실대입구" in set(df["station"])
    # 같은 달·역 중복이 없어야 함
    assert not m.duplicated(["month", "line", "station", "hour"]).any()



# ---------------- 열차운행시각표 변환 ----------------
from src.timetable import convert as convert_timetable  # noqa: E402
from src.transit import fmt_time, service_day_type  # noqa: E402


def _timetable_fixture(tmp_path):
    rows = [  # 7호선 하행 막차 두 대: 하나는 끝까지, 하나는 중간(B)에서 끝남
        ("1", "7", "2739", "A역", "DAY", "DOWN", "0", "7001", "", "23:50:00", "A역", "C역"),
        ("2", "7", "2740", "B역", "DAY", "DOWN", "0", "7001", "23:52:00", "23:52:30", "A역", "C역"),
        ("3", "7", "2741", "C역", "DAY", "DOWN", "0", "7001", "23:55:00", "", "A역", "C역"),
        ("4", "7", "2739", "A역", "DAY", "DOWN", "0", "7003", "", "24:20:00", "A역", "B역"),
        ("5", "7", "2740", "B역", "DAY", "DOWN", "0", "7003", "24:22:00", "", "A역", "B역"),
        ("6", "7", "2739", "A역", "SAT", "DOWN", "0", "7101", "", "23:40:00", "A역", "B역"),
        ("7", "7", "2740", "B역", "SAT", "DOWN", "0", "7101", "23:42:00", "", "A역", "B역"),
        ("8", "1", "1800", "코레일역", "DAY", "UP", "0", "K1", "", "23:30:00", "X", "Y"),  # 좌표 없는 역
        ("9", "7", "2739", "A역", "DAY", "DOWN", "0", "7000", "", "12:00:00", "A역", "C역"),  # 낮 열차
    ]
    cols = ["고유번호", "호선", "역사코드", "역사명", "주중주말", "방향", "급행여부", "열차코드",
            "열차도착시간", "열차출발시간", "출발역", "도착역"]
    tt = tmp_path / "tt.csv"
    pd.DataFrame(rows, columns=cols).to_csv(tt, index=False, encoding="cp949")
    coords = tmp_path / "coords.csv"
    pd.DataFrame({"연번": [1, 2, 3], "호선": [7, 7, 7], "고유역번호(외부역코드)": [2739, 2740, 2741],
                  "역명": ["가나역", "다라역", "마바역"], "위도": [37.50, 37.51, 37.52], "경도": [126.95] * 3}
                 ).to_csv(coords, index=False, encoding="cp949")
    return tt, coords


def test_timetable_convert_keeps_short_turn_and_drops_unknown(tmp_path):
    tt, coords = _timetable_fixture(tmp_path)
    timetable, stations, summary = convert_timetable(tt, coords, day="DAY", after="21:00")
    assert summary["trips"] == 2 and summary["missing_rows"] == 1          # 낮 열차·좌표 없는 역 제외
    assert set(stations["station"]) == {"가나", "다라", "마바"}            # 이름은 좌표 파일 것 ('역' 떼기)
    short = timetable[timetable["trip_id"].str.contains("7003")]
    assert list(short["station"]) == ["가나", "다라"] and short["time"].iloc[-1] == "24:22:00"
    # 그대로 막차 탐색에 넣으면 B(나)에서 끝나는 막차가 반영된다
    tt2 = timetable.assign(time=timetable["time"].map(parse_time))
    net = Network(stations, tt2)
    arr, _ = net.earliest_arrivals("가나", parse_time("24:00"))
    assert arr[("7호선", "다라")] < float("inf") and arr[("7호선", "마바")] == float("inf")


def test_timetable_convert_by_day(tmp_path):
    tt, coords = _timetable_fixture(tmp_path)
    timetable, _, summary = convert_timetable(tt, coords, day="SAT", after="21:00")
    assert summary["trips"] == 1 and timetable["trip_id"].str.contains("SAT").all()


def test_service_day_type_counts_after_midnight_as_previous_day():
    import datetime as dt
    fri_night = dt.datetime(2026, 12, 4, 23, 30)      # 금요일
    sat_0030 = dt.datetime(2026, 12, 5, 0, 30)        # 토요일 새벽 = 금요일 운행
    sat_night = dt.datetime(2026, 12, 5, 23, 0)
    sun_0100 = dt.datetime(2026, 12, 6, 1, 0)         # 일요일 새벽 = 토요일 운행
    assert service_day_type(fri_night) == "DAY" and service_day_type(sat_0030) == "DAY"
    assert service_day_type(sat_night) == "SAT" and service_day_type(sun_0100) == "SAT"



# ---------------- 심야버스 첫차·막차 (API 응답 처리) ----------------
import json as _json  # noqa: E402

from src.bus import fetch_schedule, parse_route_info  # noqa: E402


def test_parse_route_info_and_fetch(tmp_path):
    payload = {"msgHeader": {"headerCd": "0"}, "msgBody": {"itemList": [
        {"busRouteNm": "N64", "firstBusTm": "20261202233000", "lastBusTm": "20261203034000", "term": "35"}]}}
    assert parse_route_info(payload) == {"first": "23:30", "last": "03:40", "headway_min": 35}
    routes = tmp_path / "bus_routes.csv"
    pd.DataFrame({"route": ["N64", "N64"], "route_id": ["100100999"] * 2, "seq": [1, 2], "stop_id": ["1", "2"],
                  "stop_name": ["가", "나"], "lat": [37.5, 37.51], "lon": [126.9, 126.91]}).to_csv(routes, index=False)
    seen = []
    df = fetch_schedule("TESTKEY", routes, tmp_path / "bus_schedule.csv",
                        opener=lambda url: (seen.append(url), _json.dumps(payload).encode())[1])
    assert "busRouteId=100100999" in seen[0] and list(df["route"]) == ["N64"]
    import pytest
    with pytest.raises(ValueError):
        parse_route_info({"msgHeader": {"headerMsg": "SERVICE KEY IS NOT REGISTERED"}, "msgBody": {}})


def test_bus_schedule_last_after_4am_wraps():
    routes = pd.DataFrame([("N1", 0, "1", "가", 37.50, 127.0), ("N1", 1, "2", "나", 37.51, 127.0)],
                          columns=["route", "seq", "stop_id", "stop_name", "lat", "lon"])
    sch = pd.DataFrame([{"route": "N1", "first": "23:30", "last": "04:30", "headway_min": 60}])
    _, tt = build_timetable(routes, sch)
    assert tt["trip_id"].nunique() == 6          # 23:30, 00:30, ..., 04:30


# ---------------- 역 → 역 길찾기 (환승·혼잡도) ----------------
from src.journey import Congestion, congestion_level, describe, plan_journey  # noqa: E402
from src.timetable import convert_congestion, convert_transfers  # noqa: E402


def _journey_net():
    st = pd.DataFrame({"line": ["2호선"] * 3 + ["7호선"] * 2, "station": ["가나", "다라", "대환", "대환", "마바"],
                       "seq": [201, 202, 203, 701, 702],
                       "lat": [37.50, 37.51, 37.52, 37.5201, 37.53], "lon": [126.90, 126.91, 126.92, 126.9201, 126.93]})
    rows = []
    for code, start in (("2001", "12:00"), ("2003", "12:05")):
        t0 = parse_time(start)
        rows += [(f"2-DAY-{code}-IN", "2호선", s, t0 + 5 * i) for i, s in enumerate(["가나", "다라", "대환"])]
    rows += [("7-DAY-7001-UP", "7호선", "대환", parse_time("12:20")), ("7-DAY-7001-UP", "7호선", "마바", parse_time("12:26"))]
    tt = pd.DataFrame(rows, columns=["trip_id", "line", "station", "time"])
    return Network(st, tt, {("2호선", "대환", "7호선"): 4.0, ("7호선", "대환", "2호선"): 4.0})


def test_journey_transfer_times_and_congestion():
    net = _journey_net()
    cong = Congestion(pd.DataFrame({"day": ["DAY", "DAY"], "line": ["2호선", "7호선"], "code": [201, 701],
                                    "direction": ["내선", "상선"], "slot": [720, 720], "pct": [40.0, 120.0]}))
    res = plan_journey(net, cong, "가나", "마바", parse_time("11:55"), "DAY")
    best = res[0]
    rides = [s for s in best["legs"] if s["kind"] == "ride"]
    walk = next(s for s in best["legs"] if s["kind"] == "walk")
    # 12:00 열차를 타도 같은 7호선 열차를 타게 되므로 더 늦은 12:05 열차를 권한다
    assert fmt_time(best["board"]) == "12:05" and fmt_time(best["arrive"]) == "12:26"
    assert best["transfers"] == 1 and walk["minutes"] == 4.0 and walk["from"] == "대환"
    assert rides[0]["pct_board"] == 40.0 and rides[1]["pct_board"] == 120.0
    assert congestion_level(40.0)[1] == "보통" and congestion_level(120.0)[1] == "붐빔"
    assert describe(best)[0].startswith("12:05 가나 2호선 승차 (대환 방면, 혼잡 40%")
    # 다음 열차가 없으면 대안도 없다, 막차 뒤에는 결과가 비어 있다
    assert len(res) == 1 and plan_journey(net, cong, "가나", "마바", parse_time("12:30"), "DAY") == []


def test_convert_congestion_and_transfers(tmp_path):
    c = tmp_path / "cong.csv"
    pd.DataFrame({"연번": [1], "구분": ["평일"], "호선": [7], "역번호": [2740], "출발역": ["숭실대입구"],
                  "상하구분": ["상선"], "5시30분": [10.5], "23시30분": [30.0], "00시00분": [12.0]}).to_csv(c, index=False)
    out = convert_congestion(c)
    assert list(out["slot"]) == [330, 1410, 1440] and set(out["day"]) == {"DAY"} and out["code"].iloc[0] == 2740
    x = tmp_path / "xfer.csv"
    pd.DataFrame({"연번": [1, 2], "호선": ["2", "7"], "환승역명": ["대림", "이수"], "환승노선": ["7호선", "4호선"],
                  "환승거리": [276, 171], "환승소요시간": ["03:50", "02:23"]}).to_csv(x, index=False)
    t = convert_transfers(x)
    assert list(t["seconds"]) == [230, 143] and t["station"].iloc[1] == "총신대입구" and t["to_line"].iloc[0] == "7호선"


# ---------------- 열차 카드 (역에서 역까지 시안 A) ----------------
from src.route_view import calmest, payload, render  # noqa: E402


def _fake_result(board, arrive, pcts):
    path = [(f"역{i}", board + i, p) for i, p in enumerate(pcts)] + [("끝", arrive, None)]
    ride = {"kind": "ride", "line": "2호선", "from": "가나", "to": "끝", "toward": "끝", "board": board,
            "alight": arrive, "stops": len(pcts), "pct_board": pcts[0], "worst": max(path[:-1], key=lambda x: x[2]),
            "path": path, "km": 5.0}
    return {"board": board, "arrive": arrive, "legs": [ride], "transfers": 0, "minutes": arrive - board,
            "wait": 0, "fare": 1550}


def test_calmest_train_and_tip():
    rs = [_fake_result(480, 500, [70, 133]), _fake_result(485, 505, [60, 125]), _fake_result(490, 510, [50, 95])]
    assert calmest(rs) == 2
    p = payload(rs)
    assert "08:10" in p["trains"][0]["tip"] and "133% → <b>95%</b>" in p["trains"][0]["tip"]
    assert p["trains"][2]["tip"].startswith("이 열차가 가장 덜 붐벼요")
    # 차이가 10%p 미만이면 '덜 붐빔' 표시를 하지 않는다
    assert calmest([_fake_result(480, 500, [70, 100]), _fake_result(485, 505, [60, 95])]) is None
    # 혼잡도 정보가 없으면 회색 막대, 표시 없음
    none = payload([_fake_result(480, 500, [None])])
    assert none["calm"] is None and none["trains"][0]["bars"] == ["#C9CDD3"]


def test_render_escapes_script_end():
    rs = [_fake_result(480, 500, [70])]
    rs[0]["legs"][0]["from"] = "</script><b>"
    html = render(rs)
    assert "</script><b>" not in html and "__DATA__" not in html


def test_bus_secret_key_from_toml(tmp_path):
    from src.bus import secret_key
    p = tmp_path / "secrets.toml"
    assert secret_key(p) is None
    p.write_text('DATA_GO_KR_SERVICE_KEY = "  abc+/=  "\n', encoding="utf-8")
    assert secret_key(p) == "abc+/="
    p.write_text('DATA_GO_KR_SERVICE_KEY = ""\n', encoding="utf-8")
    assert secret_key(p) is None


# ---------------- 신분당선 (국가철도공단 운행정보) ----------------
from src.kric import convert as kric_convert, merge_into  # noqa: E402
from src.timetable import line_name  # noqa: E402


def test_kric_packed_rows_and_midnight(tmp_path):
    raw = pd.DataFrame({
        "열차번호": ["B1", "B2", "B3"], "노선명": ["신분당선", "신분당선", "다른선"],
        "요일구분": ["평일", "공휴일", "평일"],
        "운행구간정거장": ["D19-광교+D12-정자+D07-강남", "D07-강남+D08-양재", "X1-가+X2-나"],
        "정거장도착시각": ["D19-23:50+D12-00:05+D07-00:20", "D07-10:00+D08-10:02", "X1-10:00+X2-10:05"],
        "정가장출발시각": ["D19-23:51+D12-00:06+D07-", "D07-10:00+D08-", "X1-10:00+X2-"],
    })
    tt = kric_convert(raw, "신분당선")
    b1 = tt[tt["trip_id"].str.contains("B1")]
    assert list(b1["t"]) == [23 * 60 + 51, 1440 + 6, 1440 + 20]   # 자정 넘으면 1440+, 종착역은 도착시각
    assert b1["trip_id"].iloc[0] == "신분당선-DAY-B1-UP" and set(tt["day"]) == {"DAY", "END"}
    coords = pd.DataFrame({"line": "신분당선", "station": ["광교", "정자", "강남", "양재"],
                           "lat": [37.30, 37.36, 37.49, 37.48], "lon": [127.04, 127.10, 127.02, 127.03]})
    pd.DataFrame({"trip_id": ["x"], "line": ["2호선"], "station": ["강남"], "time": ["10:00:00"]}).to_csv(
        tmp_path / "timetable_DAY.csv.gz", index=False, compression="gzip")
    merge_into(tt, coords, "신분당선", tmp_path)
    merge_into(tt, coords, "신분당선", tmp_path)                     # 두 번 돌려도 중복 없음
    day = pd.read_csv(tmp_path / "timetable_DAY.csv.gz")
    assert (day["line"] == "2호선").sum() == 1 and (day["line"] == "신분당선").sum() == 3
    assert day[day["line"] == "신분당선"]["time"].iloc[-1] == "24:20:00"


def test_line_name_keeps_named_lines():
    assert line_name("7") == "7호선" and line_name("2호선") == "2호선"
    assert line_name("신분당선") == "신분당선" and line_name("GTX-A") == "GTX-A"


def test_fetch_schedule_accepts_encoding_key_and_explains_401(tmp_path):
    import urllib.error
    import urllib.parse
    routes = tmp_path / "bus_routes.csv"
    pd.DataFrame({"route": ["N64"], "route_id": ["1"], "seq": [1], "stop_id": ["1"], "stop_name": ["가"],
                  "lat": [37.5], "lon": [126.9]}).to_csv(routes, index=False)
    seen = []
    payload = {"msgHeader": {"headerCd": "0"}, "msgBody": {"itemList": [
        {"busRouteNm": "N64", "firstBusTm": "20261202233000", "lastBusTm": "20261203034000", "term": "35"}]}}
    fetch_schedule("ab%2Bc%3D%3D", routes, tmp_path / "out.csv",
                   opener=lambda url: seen.append(url) or _json.dumps(payload).encode())
    q = urllib.parse.parse_qs(urllib.parse.urlparse(seen[0]).query)
    assert q["serviceKey"] == ["ab+c=="]                     # Encoding 키를 넣어도 한 번만 인코딩된다

    def deny(url):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
    import pytest
    with pytest.raises(SystemExit, match="15000193"):
        fetch_schedule("abc", routes, tmp_path / "out2.csv", opener=deny)


# ---------------- 역 실시간 (실시간 위치 + 시각표) ----------------
from datetime import datetime as _dt  # noqa: E402

from src.realtime import fetch_positions, line_order, parse_positions, station_board  # noqa: E402


def _live_net():
    st = pd.DataFrame({"line": ["7호선"] * 4, "station": ["가가", "나나", "다다", "라라"], "seq": [1, 2, 3, 4],
                       "lat": [37.50, 37.51, 37.52, 37.53], "lon": [126.90, 126.91, 126.92, 126.93]})
    rows = [("7-DAY-7001-DOWN", "7호선", s, parse_time("12:00") + 3 * i) for i, s in enumerate(["가가", "나나", "다다", "라라"])]
    rows += [("7-DAY-7003-DOWN", "7호선", s, parse_time("12:10") + 3 * i) for i, s in enumerate(["가가", "나나", "다다", "라라"])]
    return Network(st, pd.DataFrame(rows, columns=["trip_id", "line", "station", "time"]))


def test_live_position_shifts_eta_by_delay():
    net = _live_net()
    data = {"realtimePositionList": [{"trainNo": "7001", "statnNm": "나나", "trainSttus": "2", "updnLine": "1",
                                      "statnTnm": "라라", "recptnDt": "2026-12-03 12:05:00", "lstcarAt": "1"}]}
    live = parse_positions(data, "7호선")
    assert live[0]["dir"] == "DOWN" and live[0]["status"] == "출발"
    board = station_board(net, "7호선", "다다", parse_time("12:05"), live, received_now=_dt(2026, 12, 3, 12, 5, 20))
    a, b = board["라라"]
    # 7001: 시각표상 나나 12:03 출발인데 12:05에 출발 → 2분 늦음, 다다 도착 12:06 → 12:08
    assert a.train_no == "7001" and a.live and round(a.delay) == 2 and fmt_time(a.eta) == "12:08"
    assert a.last_train and a.age_s == 20 and "나나 출발" in a.where
    # 실시간이 없는 7003은 시각표 그대로
    assert b.train_no == "7003" and not b.live and fmt_time(b.eta) == "12:16"
    assert line_order(net, "7호선") == ["가가", "나나", "다다", "라라"]


def test_fetch_positions_failure_means_schedule_only():
    def boom(url):
        raise OSError("blocked")
    assert fetch_positions("7호선", "sample", opener=boom) == []
    seen = []   # 체험 키는 5대까지만 요청
    fetch_positions("7호선", "sample", opener=lambda u: seen.append(u) or b'{"realtimePositionList": []}')
    assert "/sample/json/realtimePosition/0/5/" in seen[0]


# ---------------- 처음 화면 노선도 ----------------
from src.linemap import branches_of, line_map_html, main_line, transfers_of  # noqa: E402


def test_line_map_snake_links_and_branch():
    st = pd.DataFrame({"line": ["2호선"] * 6 + ["7호선"], "station": ["가가", "나나", "다다", "라라", "지지", "선선", "다다"],
                       "seq": range(7), "lat": [37.5 + i / 100 for i in range(7)], "lon": [127.0] * 7})
    rows = [("2-DAY-1-IN", "2호선", s, 600 + i) for i, s in enumerate(["가가", "나나", "다다", "라라"])]
    rows += [("2-DAY-2-OUT", "2호선", s, 700 + i) for i, s in enumerate(["선선", "지지", "나나"])]     # 지선: 나나에서 갈라짐
    rows += [("7-DAY-3-UP", "7호선", s, 800 + i) for i, s in enumerate(["다다"])]
    net = Network(st, pd.DataFrame(rows, columns=["trip_id", "line", "station", "time"]))
    main = main_line(net, "2호선")
    assert main == ["가가", "나나", "다다", "라라"]
    assert branches_of(net, "2호선", main) == [["나나", "지지", "선선"]]       # 갈림 역이 앞에
    html = line_map_html("2호선", main, branches_of(net, "2호선", main), transfers_of(net), me="다다")
    assert "station=%EB%8B%A4%EB%8B%A4" in html and 'class="stn xfer me"' in html   # 다다: 7호선 환승 + 고른 역
    assert html.count('class="row"') == 2 + 1 and "지선" in html                  # 본선 4역 = 2줄, 지선 1줄


# ---------------- 앉아 갈 칸 찾기 ----------------
from src.carseat import CarSeat  # noqa: E402
from src.fastexit import parse_door  # noqa: E402


def _seat_model():
    st = pd.DataFrame({"line": ["7호선"] * 4, "station": ["가가", "나나", "다다", "라라"], "seq": [1, 2, 3, 4],
                       "lat": [37.50, 37.51, 37.52, 37.53], "lon": [126.90, 126.91, 126.92, 126.93]})
    rows = [("7-DAY-1-DOWN", "7호선", s, 480 + 3 * i) for i, s in enumerate(["가가", "나나", "다다", "라라"])]
    net = Network(st, pd.DataFrame(rows, columns=["trip_id", "line", "station", "time"]))
    doors = pd.DataFrame([
        {"line": "7호선", "station": "나나", "toward": "다다", "kind": "계단", "target": None, "car": 2, "door": 3},
        {"line": "7호선", "station": "나나", "toward": "다다", "kind": "환승", "target": "2호선", "car": 7, "door": 1},
        {"line": "7호선", "station": "라라", "toward": "마마", "kind": "계단", "target": None, "car": 6, "door": 2}])
    hourly = pd.DataFrame([{"line": "7호선", "station": "나나", "hour": 8, "ride": 100.0, "alight": 300.0}])
    return CarSeat(net, doors=doors, hourly=hourly)


def test_car_weights_and_seat_plan():
    m = _seat_model()
    w = m.weights("7호선", "나나", "다다")
    assert abs(w.sum() - 1) < 1e-9 and w.argmax() + 1 == 2 and w[6] > w[4]     # 계단 칸(2) > 환승 칸(7) > 나머지
    assert (m.weights("7호선", "다다", "라라") == 1 / 8).all()                 # 정보 없는 역은 고르게
    leg = {"line": "7호선", "to": "라라", "after": "마마",
           "path": [("가가", 480, 90.0), ("나나", 483, 90.0), ("다다", 486, 90.0), ("라라", 489, None)]}
    p = m.plan(leg)
    assert p["best"] == {"car": 2, "door": 3} and p["reason"] == ["나나"] and p["levels"][1] == "높음"
    assert p["exit"] == {"car": 6, "door": 2, "what": "계단"} and not p["board_seat"]
    # 탈 때부터 한산하면 그렇다고 알려준다, 혼잡도 자료가 없으면 칸 추천을 하지 않는다
    leg2 = dict(leg, path=[(n, t, 20.0 if c is not None else None) for n, t, c in leg["path"]])
    assert m.plan(leg2)["board_seat"]
    leg3 = dict(leg, path=[(n, t, None) for n, t, _ in leg["path"]])
    assert m.plan(leg3)["levels"] is None
    assert parse_door("3-2,3-3 사이") == (3, 2) and parse_door("NA-NA") is None


# ---------------- 막차: 왕복 심야버스 회차지 · 너무 오래 걸리는 방법 빼기 ----------------
from src.bus import build_timetable, turnaround_index  # noqa: E402


def test_round_trip_bus_is_split_at_turnaround():
    pts = [(37.50, 127.00), (37.52, 127.00), (37.54, 127.00), (37.52, 127.0005), (37.5001, 127.0)]
    assert turnaround_index(pts) == 2
    assert turnaround_index(pts[:3]) is None                     # 한 방향 노선은 나누지 않는다
    routes = pd.DataFrame({"route": "N99", "seq": range(1, 6), "stop_id": ["a", "b", "c", "d", "e"],
                           "stop_name": list("가나다라마"), "lat": [p[0] for p in pts], "lon": [p[1] for p in pts]})
    _, tt = build_timetable(routes, pd.DataFrame({"route": ["N99"], "first": ["23:30"], "last": ["23:30"],
                                                   "headway_min": [30]}))
    trips = tt.groupby("trip_id")["station"].apply(list).to_dict()
    assert trips == {"N99_0_a": ["a", "b", "c"], "N99_0_b": ["c", "d", "e"]}   # 회차지(c)를 지나 계속 탈 수 없음


def test_plan_drops_options_much_slower_than_direct_taxi(monkeypatch):
    from src import night_route
    net = _tiny_network()
    dest = (37.60, 127.00)
    full = plan(net, "A", dest, parse_time("24:05"))
    direct = full[full["_direct"]]["소요(분)"].min()
    assert (full["소요(분)"] > direct).any()                       # 바로 택시보다 오래 걸리는 방법이 있는데
    monkeypatch.setattr(night_route, "MAX_EXTRA_MIN", 0)          # 허용 시간을 0분으로 줄이면
    cut = plan(net, "A", dest, parse_time("24:05"))
    assert (cut["소요(분)"] <= direct).all()                      # 그런 방법은 빠진다


# ---------------- 택시: 시간요금 · 카카오 길찾기 ----------------
from datetime import datetime as _dt2  # noqa: E402

from src import kakao  # noqa: E402


def test_taxi_time_fare_and_kakao_route():
    # 같은 거리라도 오래 걸리면(정체) 시간요금이 붙어 더 비싸다
    assert taxi_fare(10, parse_time("14:00"), minutes=60) > taxi_fare(10, parse_time("14:00"), minutes=20)
    kakao._CACHE.clear()
    seen = []

    def ok(req):
        seen.append((req.full_url, req.get_header("Authorization")))
        return _json.dumps({"routes": [{"result_code": 0, "summary": {
            "distance": 27850, "duration": 2280, "fare": {"taxi": 34700, "toll": 0}}}]}).encode()
    now = _dt2(2026, 12, 10, 14, 0)
    when = kakao.departure_for(parse_time("00:30"), now)
    assert when == _dt2(2026, 12, 11, 0, 30)                         # 지금 이후 가장 가까운 00:30
    r = kakao.route((37.4963, 126.9536), (37.6678, 127.0615), "KEY", when=when, now=now, opener=ok)
    assert r == {"km": 27.85, "min": 38.0, "kakao_fare": 34700, "ref_minute": parse_time("00:30"),
                 "source": "카카오 (출발 시각 기준)"}
    assert "/v1/future/directions" in seen[0][0] and "departure_time=202612110030" in seen[0][0]
    assert seen[0][1] == "KakaoAK KEY" and "origin=126.9536,37.4963&" in seen[0][0]   # 경도,위도 순서

    kakao._CACHE.clear()
    calls = []

    def future_fails(req):
        calls.append(req.full_url)
        if "/future/" in req.full_url:
            raise OSError("not allowed")
        return ok(req)
    r2 = kakao.route((37.4963, 126.9536), (37.6678, 127.0615), "KEY", when=when, now=now, opener=future_fails)
    assert r2["source"] == "카카오 (지금 교통 기준)" and len(calls) == 2              # 미래 길찾기 실패 → 지금 기준

    kakao._CACHE.clear()
    assert kakao.route((37.5, 127.0), (37.6, 127.1), "BAD", opener=lambda req: (_ for _ in ()).throw(OSError())) is None
    kakao._CACHE.clear()
    bad = lambda req: _json.dumps({"routes": [{"result_code": 104, "result_msg": "출발지와 도착지가 5 m 이내"}]}).encode()
    assert kakao.route((37.5, 127.0), (37.6, 127.1), "KEY", opener=bad) is None and "104" in kakao.last_error


def test_plan_uses_road_distance_when_given():
    net = _tiny_network()
    dest = (37.60, 127.00)
    est = plan(net, "A", dest, parse_time("24:05"))
    road = lambda o, d, m: {"km": 3.0, "min": 9.0, "kakao_fare": 9999, "source": "카카오 (출발 시각 기준)"}
    got = plan(net, "A", dest, parse_time("24:05"), road=road)
    taxi_rows = got[got["_road"] == "카카오 (출발 시각 기준)"]
    assert not taxi_rows.empty and (taxi_rows["택시 거리(km)"] == 3.0).all()
    assert (taxi_rows["카카오 예상"] == 9999).all()
    assert got[got["_direct"]]["_road"].iloc[0].startswith("카카오")                 # 바로 택시도 다시 계산
    assert set(est["_road"]) <= {"추정 (직선거리×1.3)", ""}


def test_plan_keeps_refining_until_best_uses_road():
    net = _tiny_network()
    dest = (37.60, 127.00)
    calls = []

    def road(o, d, m):                          # 실제 도로가 직선 추정보다 훨씬 길다고 해 보자
        calls.append(o)
        return {"km": 40.0, "min": 70.0, "kakao_fare": None, "source": "카카오 (출발 시각 기준)"}
    got = plan(net, "A", dest, parse_time("24:05"), road=road, refine_top=1)
    best = got.iloc[0]
    assert best["마지막 이동"] != "택시" or best["_road"].startswith("카카오")   # 1등은 반드시 실제 도로 기준
    assert got.attrs["road_stats"]["ok"] == len(calls) >= 2

    fail = plan(net, "A", dest, parse_time("24:05"), road=lambda o, d, m: None, refine_top=1)
    assert fail.attrs["road_stats"]["ok"] == 0 and fail.attrs["road_stats"]["fail"] >= 1


def test_road_fare_follows_kakao_and_adjusts_surcharge():
    from src.night_route import road_fare
    g = {"km": 23.8, "min": 35.0, "kakao_fare": 29300}
    same = road_fare(dict(g, ref_minute=parse_time("22:30")), parse_time("03:02"), False)
    assert same == 29300                                           # 같은 20% 할증 시간대면 카카오 값 그대로
    up = road_fare(dict(g, ref_minute=parse_time("14:00")), parse_time("00:30"), False)
    assert up > 29300 * 1.3                                        # 낮 기준 값을 40% 할증 시간으로 올린다
    assert road_fare({"km": 23.8, "min": 35.0, "kakao_fare": None, "ref_minute": None},
                     parse_time("00:30"), False) == taxi_fare(23.8, parse_time("00:30"), False, 35.0)
