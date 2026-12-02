"""국가철도공단 도시철도 운행정보 → 길찾기·막차용 시각표에 노선 추가 (신분당선 등)

서울교통공사 시각표(src/timetable.py)에는 1~8호선만 있다. 다른 운영기관 노선은
철도데이터포털(data.kric.go.kr)의 '전체_도시철도운행정보'(열차이용정보표준데이터 운행정보, 로그인 없이 다운로드)에서 가져온다.
이 파일은 열차 한 대가 한 줄이고, 정거장·시각이 'D19-광교+D18-광교중앙+…', 'D19-05:30+D18-05:33+…'처럼 묶여 있다.
역 좌표는 노선마다 따로 받는다 (신분당선: 공공데이터포털 '국가철도공단_신분당선_역위치' 15041337).

사용법
    python -m src.kric 전체_도시철도운행정보.xlsx --line 신분당선 --coords 신분당선_역위치.csv
결과: data/transit/timetable_{DAY,SAT,END}.csv.gz 와 stations.csv 에서 그 노선 줄을 지우고 새로 넣는다 (여러 번 돌려도 같음).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.preprocess import normalize_station, read_csv_any_encoding
from src.timetable import TRANSIT_DIR, _hhmmss

DAY_KRIC = {"평일": "DAY", "토요일": "SAT", "공휴일": "END", "일요일": "END", "휴일": "END"}


def _pairs(packed) -> list[tuple[str, str]]:
    """'D19-광교+D18-광교중앙' -> [('D19', '광교'), ('D18', '광교중앙')]"""
    if not isinstance(packed, str) or not packed.strip():
        return []
    out = []
    for part in packed.split("+"):
        code, _, val = part.strip().partition("-")
        out.append((code.strip(), val.strip()))
    return out


def _minutes(hhmm: str) -> float | None:
    try:
        parts = [int(p) for p in hhmm.split(":")]
    except (ValueError, AttributeError):
        return None
    m = parts[0] * 60 + parts[1] + (parts[2] / 60 if len(parts) > 2 else 0)
    return m + 1440 if m < 240 else m  # 새벽 4시 전은 전날 운행의 연장 (src.transit.parse_time과 같은 규칙)


def convert(xlsx_or_df, line: str) -> pd.DataFrame:
    """운행정보 → 긴 형식 시각표 (day, trip_id, line, station, code, time(분))."""
    x = xlsx_or_df if isinstance(xlsx_or_df, pd.DataFrame) else pd.read_excel(xlsx_or_df, dtype=str)
    x = x.rename(columns=lambda c: str(c).strip())
    dep_col = next(c for c in x.columns if c.endswith("출발시각"))  # 원본 열 이름 오타('정가장출발시각') 대비
    arr_col = next(c for c in x.columns if c.endswith("도착시각"))
    x = x[x["노선명"].astype(str).str.strip() == line]
    rows = []
    for rec in x.to_dict("records"):
        day = DAY_KRIC.get(str(rec["요일구분"]).strip())
        if day is None:
            continue
        stops = _pairs(rec["운행구간정거장"])
        dep = dict(_pairs(rec[dep_col]))
        arr = dict(_pairs(rec[arr_col]))
        prev = None
        seq = []
        for code, name in stops:
            m = _minutes(dep.get(code) or arr.get(code))
            if m is None:
                continue
            if prev is not None and m < prev - 600:  # 자정을 넘었는데 4시 규칙으로 못 잡은 경우
                m += 1440
            prev = m
            seq.append((code, normalize_station(name), m))
        if len(seq) < 2:
            continue
        nums = [int("".join(ch for ch in c if ch.isdigit()) or 0) for c, _, _ in seq]
        direction = "DOWN" if nums[-1] > nums[0] else "UP"
        trip = f"{line}-{day}-{str(rec['열차번호']).strip()}-{direction}"
        rows += [(day, trip, line, name, code, m) for code, name, m in seq]
    return pd.DataFrame(rows, columns=["day", "trip_id", "line", "station", "code", "t"])


def load_line_coords(path, line: str) -> pd.DataFrame:
    """국가철도공단 '역위치' 파일 (철도운영기관명, 선명, 역명, 경도, 위도)."""
    c = read_csv_any_encoding(path).rename(columns=lambda s: str(s).strip())
    if "선명" in c:
        c = c[c["선명"].astype(str).str.strip() == line]
    return pd.DataFrame({"line": line, "station": c["역명"].map(normalize_station),
                         "lat": pd.to_numeric(c["위도"], errors="coerce"),
                         "lon": pd.to_numeric(c["경도"], errors="coerce")}).dropna()


def merge_into(tt: pd.DataFrame, coords: pd.DataFrame, line: str, out_dir: Path = TRANSIT_DIR) -> dict:
    """기존 시각표·역 목록에서 그 노선을 빼고 새로 넣는다."""
    codes = tt.drop_duplicates("station").set_index("station")["code"]
    st_new = coords.assign(seq=coords["station"].map(
        lambda n: int("".join(ch for ch in str(codes.get(n, "")) if ch.isdigit()) or 0) + 9000))
    missing = sorted(set(tt["station"]) - set(st_new["station"]))
    tt = tt[tt["station"].isin(st_new["station"])]
    summary = {"missing_coords": missing}
    for day, g in tt.groupby("day"):
        p = out_dir / f"timetable_{day}.csv.gz"
        old = pd.read_csv(p, dtype=str) if p.exists() else pd.DataFrame(columns=["trip_id", "line", "station", "time"])
        old = old[old["line"] != line]
        new = g.sort_values(["trip_id", "t"]).assign(time=lambda d: d["t"].map(_hhmmss))[["trip_id", "line", "station", "time"]]
        pd.concat([old, new], ignore_index=True).to_csv(p, index=False, compression="gzip")
        summary[day] = {"trips": new["trip_id"].nunique(), "rows": len(new)}
    sp = out_dir / "stations.csv"
    old_st = pd.read_csv(sp) if sp.exists() else pd.DataFrame(columns=["line", "station", "seq", "lat", "lon"])
    old_st = old_st[old_st["line"] != line]
    pd.concat([old_st, st_new[["line", "station", "seq", "lat", "lon"]]], ignore_index=True).to_csv(
        sp, index=False, encoding="utf-8-sig")
    summary["stations"] = len(st_new)
    return summary


def main():
    ap = argparse.ArgumentParser(description="국가철도공단 도시철도 운행정보 → 시각표에 노선 추가")
    ap.add_argument("xlsx", help="철도데이터포털 '전체_도시철도운행정보' xlsx")
    ap.add_argument("--line", default="신분당선", help="노선명 (파일의 '노선명' 그대로, 기본: 신분당선)")
    ap.add_argument("--coords", required=True, help="그 노선의 역위치 CSV (역명, 경도, 위도)")
    ap.add_argument("--out-dir", default=str(TRANSIT_DIR))
    a = ap.parse_args()
    tt = convert(a.xlsx, a.line)
    s = merge_into(tt, load_line_coords(a.coords, a.line), a.line, Path(a.out_dir))
    for day in ("DAY", "SAT", "END"):
        if day in s:
            print(f"{a.line} {day}: 열차 {s[day]['trips']}대, {s[day]['rows']:,}행")
    print(f"역 {s['stations']}개" + (f", 좌표가 없어 뺀 역: {', '.join(s['missing_coords'])}" if s["missing_coords"] else ""))


if __name__ == "__main__":
    main()
