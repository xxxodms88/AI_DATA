import plotly.graph_objects as go
import streamlit as st

from src.analysis import METRICS, common_months, compare_groups, compare_years
from src.config import YEAR_A, YEAR_B
from src.ui import GREY_SERIES, OLIVE, choice, data_note, get_monthly, sidebar

df, station, year = sidebar(show_year=False)
monthly = get_monthly()

st.title("조건별 비교 + 통계 검정")
YEARS = f"{YEAR_A} vs {YEAR_B}"
COMPARISONS = {
    "학기 vs 방학": ("period", "학기", "방학", "평일"),
    "평일 vs 주말": ("day_type", "평일", "주말", None),
    YEARS: None,  # 월별 데이터로 비교
}
c1, c2 = st.columns(2)
picked = choice("비교", list(COMPARISONS), container=c1)
metric = choice("지표", list(METRICS), format_func=METRICS.get, container=c2)

if picked == YEARS:
    if monthly is None:
        st.info("월별 데이터가 없어요. `python -m src.monthly 받은파일.csv`로 data/processed/subway_monthly.csv를 만들어 주세요.")
        st.stop()
    months = common_months(monthly, YEAR_A, YEAR_B)
    a, b = str(YEAR_A), str(YEAR_B)
    res = compare_years(monthly, station, YEAR_A, YEAR_B, metric)
    unit = "하루 평균 인원"
    scope = f"두 해 모두 있는 {months[0]}~{months[-1]}월끼리, 달마다 하루 평균으로 비교 (평일·주말 합친 값)"
else:
    by, a, b, day_type = COMPARISONS[picked]
    res = compare_groups(df, station, by, a, b, metric, day_type)
    unit = "평균 인원"
    scope = f"{df['year'].min()}년 일별 데이터{', 평일만' if day_type else ''}"

if res[[a, b]].isna().all().any():
    st.info(f"‘{a}’ 또는 ‘{b}’에 해당하는 데이터가 없어요. src/config.py의 학사일정을 확인해 보세요.")
    st.stop()

fig = go.Figure()
fig.add_bar(x=res["label"], y=res[a], name=a, marker_color=GREY_SERIES if picked == YEARS else OLIVE)
fig.add_bar(x=res["label"], y=res[b], name=b, marker_color=OLIVE if picked == YEARS else GREY_SERIES)
fig.update_layout(barmode="group", height=400, xaxis_title="시간대", yaxis_title=unit)
st.plotly_chart(fig, width="stretch")

sig = res[res["유의(p<0.05)"]]
if len(sig):
    st.markdown(f"**{len(res)}개 시간대 중 {len(sig)}개**에서 {a}와 {b}의 차이가 통계적으로 유의해요 "
                f"(Welch t-검정, p < 0.05).")
else:
    st.markdown(f"**어느 시간대에서도** {a}와 {b}의 차이가 통계적으로 유의하지 않아요 (Welch t-검정, p < 0.05). "
                f"비슷한 수준이라고 보면 돼요.")
st.caption(scope)

show = res.rename(columns={"label": "시간대"})
show[[a, b]] = show[[a, b]].round().astype(int)
show["차이(%)"] = show["차이(%)"].round(1)
show["p값"] = show["p값"].map(lambda p: f"{p:.4f}")
st.dataframe(show[["시간대", a, b, "차이(%)", "p값", "유의(p<0.05)"]],
             hide_index=True, width="stretch")
data_note()
