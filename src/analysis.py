"""[팀원 2] 패턴 분석: 시간대 피크 탐지, 조건별 비교, 통계 검정"""
from __future__ import annotations

import pandas as pd
from scipy import stats

from src.config import HOURS, hour_label

METRICS = {"total": "승하차 합계", "ride": "승차", "alight": "하차"}


def daily_hourly(df: pd.DataFrame, station: str) -> pd.DataFrame:
    """역 하나의 날짜 x 시간대 데이터 (환승역은 호선 합산)."""
    keys = ["date", "hour", "year", "weekday", "weekday_num", "day_type", "period"]
    d = df[df["station"] == station]
    return d.groupby(keys, as_index=False)[["ride", "alight", "total"]].sum()


def hourly_profile(df: pd.DataFrame, station: str, metric="total", **filters) -> pd.DataFrame:
    """시간대별 평균 인원. filters 예: day_type='평일', period='학기'"""
    d = daily_hourly(df, station)
    for col, val in filters.items():
        if val is not None:
            d = d[d[col] == val]
    prof = d.groupby("hour")[metric].mean().reindex(HOURS).fillna(0).reset_index()
    prof.columns = ["hour", "mean"]
    prof["label"] = prof["hour"].map(hour_label)
    return prof


def detect_peaks(profile: pd.DataFrame, quantile=0.8) -> pd.DataFrame:
    """평균 인원이 상위 (1-quantile) 구간인 시간대를 피크로 정의하고 출근/점심/퇴근으로 이름 붙인다."""
    th = profile["mean"].quantile(quantile)
    peaks = profile[profile["mean"] >= th].copy()

    def name(h):
        if 6 <= h <= 9:
            return "출근·등교"
        if 11 <= h <= 13:
            return "점심"
        if 17 <= h <= 20:
            return "퇴근·하교"
        return "기타"

    peaks["구분"] = peaks["hour"].map(name)
    return peaks.sort_values("mean", ascending=False)


def weekday_hour_matrix(df: pd.DataFrame, station: str, metric="total", **filters) -> pd.DataFrame:
    """요일 x 시간대 평균 (히트맵용)."""
    d = daily_hourly(df, station)
    for col, val in filters.items():
        if val is not None:
            d = d[d[col] == val]
    m = d.pivot_table(index="weekday_num", columns="hour", values=metric, aggfunc="mean")
    return m.reindex(columns=HOURS)


def compare_groups(df: pd.DataFrame, station: str, by: str, group_a: str, group_b: str,
                   metric="total", day_type: str | None = "평일") -> pd.DataFrame:
    """두 조건(예: 학기 vs 방학)을 시간대별로 비교하고 Welch t-검정 p값을 붙인다."""
    d = daily_hourly(df, station)
    if day_type:
        d = d[d["day_type"] == day_type]
    rows = []
    for h in HOURS:
        a = d[(d["hour"] == h) & (d[by] == group_a)][metric]
        b = d[(d["hour"] == h) & (d[by] == group_b)][metric]
        p = stats.ttest_ind(a, b, equal_var=False).pvalue if len(a) > 1 and len(b) > 1 else float("nan")
        rows.append({
            "hour": h, "label": hour_label(h),
            group_a: a.mean(), group_b: b.mean(),
            "차이(%)": (b.mean() - a.mean()) / a.mean() * 100 if a.mean() else float("nan"),
            "p값": p, "유의(p<0.05)": bool(p < 0.05) if p == p else False,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 월별 데이터 (올해 vs 작년)
def common_months(m: pd.DataFrame, year_a: int, year_b: int) -> list[int]:
    """두 해 모두 데이터가 있는 달 (예: 2026년이 10월까지면 1~10월)."""
    a = set(m.loc[m["year"] == year_a, "month_num"])
    b = set(m.loc[m["year"] == year_b, "month_num"])
    return sorted(a & b)


def compare_years(m: pd.DataFrame, station: str, year_a: int, year_b: int, metric="total") -> pd.DataFrame:
    """같은 달끼리 두 해의 시간대별 '하루 평균'을 비교하고, 달별 값으로 Welch t-검정."""
    col = f"{metric}_day"
    months = common_months(m, year_a, year_b)
    d = m[(m["station"] == station) & m["month_num"].isin(months)]
    d = d.groupby(["year", "month_num", "hour"], as_index=False)[col].sum()  # 환승역 호선 합산
    rows = []
    for h in HOURS:
        a = d[(d["hour"] == h) & (d["year"] == year_a)][col]
        b = d[(d["hour"] == h) & (d["year"] == year_b)][col]
        p = stats.ttest_ind(a, b, equal_var=False).pvalue if len(a) > 1 and len(b) > 1 else float("nan")
        rows.append({
            "hour": h, "label": hour_label(h), str(year_a): a.mean(), str(year_b): b.mean(),
            "차이(%)": (b.mean() - a.mean()) / a.mean() * 100 if a.mean() else float("nan"),
            "p값": p, "유의(p<0.05)": bool(p < 0.05) if p == p else False,
        })
    return pd.DataFrame(rows)


def latest_month_fact(m: pd.DataFrame, station: str) -> dict | None:
    """가장 최근 달의 하루 평균 승하차와 작년 같은 달 대비 변화."""
    d = m[m["station"] == station]
    if d.empty:
        return None
    by = d.groupby("month")["total_day"].sum()
    last = by.index.max()
    prev = last - pd.DateOffset(years=1)
    out = {"month": last, "per_day": float(by[last]), "prev_per_day": None, "change_pct": None}
    if prev in by.index and by[prev]:
        out["prev_per_day"] = float(by[prev])
        out["change_pct"] = (by[last] - by[prev]) / by[prev] * 100
    return out
