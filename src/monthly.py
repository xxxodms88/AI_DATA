"""서울시 '지하철 호선별 역별 시간대별 승하차 인원 정보'(월별, 열린데이터광장 OA-12252) 정제

이 데이터는 한 달 합계라서 요일·학기 구분은 못 하지만, 매월 5일에 지난달 값이 올라와서
'올해 vs 작년'과 '가장 최근 달'을 보여 주는 데 쓴다. (요일·학기 분석은 서울교통공사 일별 데이터)

사용법
    python -m src.monthly 받은파일.csv --since 202501 --out data/processed/subway_monthly.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.config import COMPARE_STATIONS
from src.preprocess import clean, read_csv_any_encoding, standardize


def build_monthly(src_csv: str | Path, since: str = "202501", stations: list[str] | None = None) -> pd.DataFrame:
    raw = read_csv_any_encoding(src_csv)
    month_col = next(c for c in raw.columns if str(c).strip() in ("사용월", "USE_MON"))
    raw = raw[raw[month_col].astype(str).str[:6] >= since]
    # 원본에 같은 달·호선·역이 두 번 들어간 행이 있다 (예: 2026-03, 2026-07). 더하면 2배가 되므로
    # 작업일자가 가장 늦은 행 하나만 남긴다.
    keys = [c for c in raw.columns if str(c).strip() in ("사용월", "호선명", "지하철역")]
    work = next((c for c in raw.columns if str(c).strip() == "작업일자"), None)
    if work is not None:
        raw = raw.sort_values(work)
    raw = raw.drop_duplicates(subset=keys, keep="last")
    df = standardize(raw)
    if stations:
        df = df[df["station"].isin(stations)]
    df = clean(df).rename(columns={"date": "month"})
    df["days"] = df["month"].dt.days_in_month
    return df[["month", "line", "station", "hour", "ride", "alight", "days"]]


def main():
    ap = argparse.ArgumentParser(description="월별 시간대별 승하차 CSV 정제")
    ap.add_argument("csv")
    ap.add_argument("--since", default="202501", help="이 달부터 (YYYYMM)")
    ap.add_argument("--out", default="data/processed/subway_monthly.csv")
    ap.add_argument("--all-stations", action="store_true")
    a = ap.parse_args()
    df = build_monthly(a.csv, a.since, None if a.all_stations else list(COMPARE_STATIONS))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out, index=False, encoding="utf-8-sig")
    print(f"저장 완료: {a.out} ({len(df):,}행, {df['month'].min():%Y-%m} ~ {df['month'].max():%Y-%m}, "
          f"역 {df['station'].nunique()}개)")


if __name__ == "__main__":
    main()
