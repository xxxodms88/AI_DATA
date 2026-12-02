"""지하철 열차 시각표 → 막차 기능용 timetable.csv / stations.csv 변환

원본 (둘 다 공공데이터포털에서 로그인 없이 받을 수 있음)
    1. 서울교통공사_서울 도시철도 열차운행시각표 (data.go.kr 15098251)
       고유번호, 호선, 역사코드, 역사명, 주중주말(DAY/SAT/END), 방향, 급행여부, 열차코드,
       열차도착시간, 열차출발시간, 출발역, 도착역  (자정 이후는 24:14:40 처럼 24시 이상으로 적혀 있음)
    2. 서울교통공사_1_8호선 역사 좌표(위경도) 정보 (data.go.kr 15099316)
       연번, 호선, 고유역번호(외부역코드), 역명, 위도, 경도, ...

두 파일은 역 코드(시각표 '역사코드' = 좌표 '고유역번호(외부역코드)')로 잇는다. 역 이름은 좌표 파일 것을 쓴다.

사용법
    python -m src.timetable 시각표.csv 좌표.csv                 # 평일·토·일, 하루 전체, 1~8호선
    python -m src.timetable 시각표.csv 좌표.csv --after 21:00   # 21시 이후 열차만 (막차 기능만 쓸 때)
    python -m src.timetable 시각표.csv 좌표.csv --congestion 혼잡도.csv --transfers 환승소요시간.csv
결과 (data/transit/)
    timetable_DAY.csv.gz, timetable_SAT.csv.gz, timetable_END.csv.gz : trip_id, line, station, time
    stations.csv : line, station, seq(=역 코드), lat, lon
    congestion.csv : day, line, code, direction, slot(분), pct   ← 서울교통공사_지하철혼잡도정보 (15071311)
    transfer_times.csv : line, station, to_line, seconds, meters  ← 서울교통공사_환승역거리 소요시간 정보 (15044419)
    (앱은 출발하는 날에 맞는 파일을 쓴다. 자정~새벽 4시는 전날 운행표로 본다.)
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.preprocess import normalize_station, read_csv_any_encoding

TRANSIT_DIR = Path(__file__).resolve().parent.parent / "data" / "transit"
DAY_NAMES = {"DAY": "평일", "SAT": "토요일", "END": "일요일·공휴일"}


def _minutes(t) -> float | None:
    """'24:14:40' -> 1454.67, '05:20' -> 320.0"""
    if not isinstance(t, str) or ":" not in t:
        return None
    parts = [int(p) for p in t.strip().split(":")]
    h, m = parts[0], parts[1]
    s = parts[2] if len(parts) > 2 else 0
    return h * 60 + m + s / 60


def _hhmmss(m: float) -> str:
    total = int(round(m * 60))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


_CACHE: dict = {}


def _read(path) -> pd.DataFrame:
    """같은 원본을 요일마다 다시 읽지 않도록 한 번만 읽는다 (모든 칸을 글자로)."""
    key = str(path)
    if key not in _CACHE:
        from src.preprocess import ENCODINGS
        for enc in ENCODINGS:
            try:
                _CACHE[key] = pd.read_csv(path, encoding=enc, dtype=str).rename(columns=lambda x: str(x).strip())
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
    return _CACHE[key].copy()


def load_coords(path: str | Path) -> pd.DataFrame:
    c = read_csv_any_encoding(path).rename(columns=lambda x: str(x).strip())
    code_col = next(col for col in c.columns if "외부역코드" in col or col in ("역번호", "역코드"))
    out = pd.DataFrame({
        "code": pd.to_numeric(c[code_col], errors="coerce"),
        "line": c["호선"].astype(str).str.extract(r"(\d+)")[0] + "호선",
        "station": c["역명"].map(normalize_station),
        "lat": pd.to_numeric(c["위도"], errors="coerce"),
        "lon": pd.to_numeric(c["경도"], errors="coerce"),
    }).dropna(subset=["code", "lat", "lon"])
    out["code"] = out["code"].astype(int)
    return out


def convert(timetable_csv: str | Path, coords_csv: str | Path, day: str = "DAY", after: str = "21:00",
            lines: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(timetable, stations, 요약) 반환."""
    tt = _read(timetable_csv)
    tt = tt[tt["주중주말"].astype(str).str.strip() == day]
    tt["line_no"] = tt["호선"].astype(str).str.extract(r"(\d+)")[0]
    if lines:
        tt = tt[tt["line_no"].isin([str(x) for x in lines])]

    tt["t"] = tt["열차출발시간"].map(_minutes)
    tt["t"] = tt["t"].fillna(tt["열차도착시간"].map(_minutes))  # 종착역은 출발시간이 없음
    tt = tt.dropna(subset=["t"])
    tt["code"] = pd.to_numeric(tt["역사코드"], errors="coerce")
    tt["trip_id"] = (tt["line_no"] + "-" + day + "-" + tt["열차코드"].astype(str).str.strip()
                     + "-" + tt["방향"].astype(str).str.strip())

    # 기준 시각 이후에도 달리는 열차만, 그 열차의 기준 1시간 전부터 기록을 남긴다
    cut = _minutes(after if after.count(":") else after + ":00")
    last = tt.groupby("trip_id")["t"].transform("max")
    tt = tt[(last >= cut) & (tt["t"] >= cut - 60)]

    coords = load_coords(coords_csv)
    merged = tt.merge(coords[["code", "line", "station"]], on="code", how="left")
    missing = merged[merged["station"].isna()]
    merged = merged.dropna(subset=["station"])

    timetable = (merged.sort_values(["trip_id", "t"])
                 .assign(time=lambda d: d["t"].map(_hhmmss))[["trip_id", "line", "station", "time"]])
    used = coords[coords["code"].isin(merged["code"].unique())]
    stations = (used.rename(columns={"code": "seq"})[["line", "station", "seq", "lat", "lon"]]
                .sort_values(["line", "seq"]).drop_duplicates(["line", "station"]))
    summary = {
        "day": day, "after": after, "trips": timetable["trip_id"].nunique(), "rows": len(timetable),
        "stations": len(stations), "lines": sorted(stations["line"].unique(), key=lambda s: int(s[:-2])),
        "missing_codes": sorted(missing["역사명"].dropna().unique().tolist())[:20],
        "missing_rows": len(missing),
    }
    return timetable, stations, summary


# ------------------------------------------------------------------ 혼잡도 · 환승 소요시간
DIR_KO = {"UP": "상선", "DOWN": "하선", "IN": "내선", "OUT": "외선"}
DAY_KO = {"평일": "DAY", "토요일": "SAT", "일요일": "END", "공휴일": "END"}
STATION_ALIAS = {"이수": "총신대입구"}  # 환승 파일은 7호선 쪽을 '이수'로 적는다


def convert_congestion(path) -> pd.DataFrame:
    """30분 단위 열차 혼잡도(%)를 긴 형식으로. slot은 그 30분 구간의 시작(분, 자정 이후는 1440+)."""
    c = _read(path)
    slots = [col for col in c.columns if "시" in col and "분" in col]
    long = c.melt(id_vars=["구분", "호선", "역번호", "상하구분"], value_vars=slots, var_name="slot_col", value_name="pct")

    def slot_min(col):
        h, m = col.replace("분", "").split("시")
        v = int(h) * 60 + int(m)
        return v + 1440 if v < 240 else v

    long["slot"] = long["slot_col"].map(slot_min)
    out = pd.DataFrame({
        "day": long["구분"].str.strip().map(DAY_KO),
        "line": long["호선"].astype(str).str.extract(r"(\d+)")[0] + "호선",
        "code": pd.to_numeric(long["역번호"], errors="coerce"),
        "direction": long["상하구분"].str.strip(),
        "slot": long["slot"],
        "pct": pd.to_numeric(long["pct"], errors="coerce"),
    }).dropna()
    out["code"] = out["code"].astype(int)
    return out.sort_values(["day", "line", "code", "direction", "slot"])


def line_name(v) -> str:
    """'7' / '7호선' -> '7호선', '신분당선' -> '신분당선' (숫자 없는 노선은 이름 그대로)"""
    v = str(v).strip()
    digits = "".join(ch for ch in v if ch.isdigit())
    return f"{int(digits)}호선" if digits and ("호선" in v or v.isdigit()) else v


def convert_transfers(path) -> pd.DataFrame:
    """환승역별 환승거리·소요시간 ('03:50' = 3분 50초)."""
    x = _read(path)

    def secs(v):
        v = str(v).strip()
        if ":" in v:
            m, sec = v.split(":")[:2]
            return int(m) * 60 + int(sec)
        return int(float(v))

    name = x["환승역명"].map(normalize_station).map(lambda n: STATION_ALIAS.get(n, n))
    return pd.DataFrame({
        "line": x["호선"].map(line_name),
        "station": name,
        "to_line": x["환승노선"].map(line_name),
        "seconds": x["환승소요시간"].map(secs),
        "meters": pd.to_numeric(x["환승거리"], errors="coerce"),
    }).dropna(subset=["seconds"])


def main():
    ap = argparse.ArgumentParser(description="열차운행시각표 → 막차 기능용 timetable.csv / stations.csv")
    ap.add_argument("timetable_csv", help="서울교통공사_서울 도시철도 열차운행시각표 CSV")
    ap.add_argument("coords_csv", help="서울교통공사_1_8호선 역사 좌표(위경도) 정보 CSV")
    ap.add_argument("--days", nargs="+", default=list(DAY_NAMES), choices=list(DAY_NAMES),
                    help="DAY=평일, SAT=토요일, END=일요일·공휴일 (기본: 셋 다)")
    ap.add_argument("--after", default="04:00", help="이 시각 이후에도 달리는 열차만 (HH:MM, 기본: 하루 전체)")
    ap.add_argument("--congestion", help="서울교통공사_지하철혼잡도정보 CSV (선택)")
    ap.add_argument("--transfers", help="서울교통공사_환승역거리 소요시간 정보 CSV (선택)")
    ap.add_argument("--lines", nargs="+", default=[str(i) for i in range(1, 9)], help="호선 번호 (기본 1~8)")
    ap.add_argument("--out-dir", default=str(TRANSIT_DIR))
    a = ap.parse_args()

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    all_stations = []
    for day in a.days:
        timetable, stations, s = convert(a.timetable_csv, a.coords_csv, day, a.after, a.lines)
        timetable.to_csv(out / f"timetable_{day}.csv.gz", index=False, compression="gzip")
        (out / f"timetable_{day}.csv").unlink(missing_ok=True)  # 예전 형식 정리
        all_stations.append(stations)
        print(f"저장 완료: {out}/timetable_{day}.csv.gz ({s['rows']:,}행, 열차 {s['trips']:,}대, {DAY_NAMES[day]}, {a.after} 이후)")
    stations = pd.concat(all_stations).drop_duplicates(["line", "station"]).sort_values(["line", "seq"])
    stations.to_csv(out / "stations.csv", index=False, encoding="utf-8-sig")
    print(f"           {out}/stations.csv ({len(stations)}개 역, {', '.join(s['lines'])})")
    if s["missing_rows"]:
        print(f"좌표가 없어 뺀 기록 {s['missing_rows']:,}행 (예: {', '.join(s['missing_codes'][:8])})"
              " — 서울교통공사 관할이 아닌 역입니다.")
    if a.congestion:
        c = convert_congestion(a.congestion)
        c.to_csv(out / "congestion.csv", index=False, encoding="utf-8-sig")
        print(f"저장 완료: {out}/congestion.csv ({len(c):,}행)")
    if a.transfers:
        x = convert_transfers(a.transfers)
        x.to_csv(out / "transfer_times.csv", index=False, encoding="utf-8-sig")
        print(f"저장 완료: {out}/transfer_times.csv ({len(x)}개 환승 경로)")


if __name__ == "__main__":
    main()
