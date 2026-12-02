"""지하철 열차 시각표 → 막차 기능용 timetable.csv / stations.csv 변환

원본 (둘 다 공공데이터포털에서 로그인 없이 받을 수 있음)
    1. 서울교통공사_서울 도시철도 열차운행시각표 (data.go.kr 15098251)
       고유번호, 호선, 역사코드, 역사명, 주중주말(DAY/SAT/END), 방향, 급행여부, 열차코드,
       열차도착시간, 열차출발시간, 출발역, 도착역  (자정 이후는 24:14:40 처럼 24시 이상으로 적혀 있음)
    2. 서울교통공사_1_8호선 역사 좌표(위경도) 정보 (data.go.kr 15099316)
       연번, 호선, 고유역번호(외부역코드), 역명, 위도, 경도, ...

두 파일은 역 코드(시각표 '역사코드' = 좌표 '고유역번호(외부역코드)')로 잇는다. 역 이름은 좌표 파일 것을 쓴다.

사용법
    python -m src.timetable 시각표.csv 좌표.csv                 # 평일·토·일 세 개, 21시 이후, 1~8호선
    python -m src.timetable 시각표.csv 좌표.csv --days DAY --after 22:00
결과
    data/transit/timetable_DAY.csv, timetable_SAT.csv, timetable_END.csv : trip_id, line, station, time
    data/transit/stations.csv : line, station, seq, lat, lon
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


def main():
    ap = argparse.ArgumentParser(description="열차운행시각표 → 막차 기능용 timetable.csv / stations.csv")
    ap.add_argument("timetable_csv", help="서울교통공사_서울 도시철도 열차운행시각표 CSV")
    ap.add_argument("coords_csv", help="서울교통공사_1_8호선 역사 좌표(위경도) 정보 CSV")
    ap.add_argument("--days", nargs="+", default=list(DAY_NAMES), choices=list(DAY_NAMES),
                    help="DAY=평일, SAT=토요일, END=일요일·공휴일 (기본: 셋 다)")
    ap.add_argument("--after", default="21:00", help="이 시각 이후에도 달리는 열차만 (HH:MM)")
    ap.add_argument("--lines", nargs="+", default=[str(i) for i in range(1, 9)], help="호선 번호 (기본 1~8)")
    ap.add_argument("--out-dir", default=str(TRANSIT_DIR))
    a = ap.parse_args()

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    all_stations = []
    for day in a.days:
        timetable, stations, s = convert(a.timetable_csv, a.coords_csv, day, a.after, a.lines)
        timetable.to_csv(out / f"timetable_{day}.csv", index=False, encoding="utf-8-sig")
        all_stations.append(stations)
        print(f"저장 완료: {out}/timetable_{day}.csv ({s['rows']:,}행, 열차 {s['trips']:,}대, {DAY_NAMES[day]}, {a.after} 이후)")
    stations = pd.concat(all_stations).drop_duplicates(["line", "station"]).sort_values(["line", "seq"])
    stations.to_csv(out / "stations.csv", index=False, encoding="utf-8-sig")
    print(f"           {out}/stations.csv ({len(stations)}개 역, {', '.join(s['lines'])})")
    if s["missing_rows"]:
        print(f"좌표가 없어 뺀 기록 {s['missing_rows']:,}행 (예: {', '.join(s['missing_codes'][:8])})"
              " — 서울교통공사 관할이 아닌 역입니다.")


if __name__ == "__main__":
    main()
