"""처음 화면: 서비스 이름·소개, 노선을 고르면 역 목록 → 역을 누르면 그 역 실시간 화면으로"""
import html

import streamlit as st

from src.analysis import latest_month_fact
from src.config import SERVICE_NAME, SERVICE_TAGLINE, TARGET_STATION
from src.realtime import line_order
from src.route_view import label
from src.transit import service_day_type
from src.ui import (FONT, HAIRLINE, MUTED, NAVY, SECONDARY, base_css, choice, get_monthly,
                    get_route_network, now_kst)

LINES = ["1호선", "2호선", "3호선", "4호선", "5호선", "6호선", "7호선", "8호선", "신분당선"]
LIVE_PAGE = "views/7_역_실시간.py"

CSS = f"""
<style>
[data-testid="stMarkdownContainer"] h1.brand {{ font-family: {FONT}; font-weight: 600; color: {NAVY};
     font-size: clamp(44px, 13vw, 64px); line-height: 1.2; letter-spacing: -0.03em; margin: 0 0 8px; padding: 0; overflow: visible; }}
.brand a {{ display: none; }}
[data-testid="stMarkdownContainer"] p.tagline {{ font-size: clamp(19px, 5vw, 22px); color: {NAVY}; font-weight: 500;
     margin: 0 0 8px; max-width: 26em; }}
[data-testid="stMarkdownContainer"] p.fact {{ font-size: 15px; color: {SECONDARY}; margin: 0 0 28px; }}
[data-testid="stMarkdownContainer"] p.fact b {{ color: {NAVY}; font-weight: 600; }}
[data-testid="stMarkdownContainer"] h2.sec {{ font-family: {FONT}; font-size: 20px; font-weight: 600; color: {NAVY};
     margin: 28px 0 4px; padding: 0; }}
.sec a {{ display: none; }}
[data-testid="stMarkdownContainer"] p.sec-sub {{ font-size: 14px; color: {SECONDARY}; margin: 0 0 12px; }}
[data-testid="stPageLink"] a {{ border-top: 1px solid {HAIRLINE}; border-radius: 0; padding: 12px 4px; min-height: 56px; }}
[data-testid="stPageLink"] p {{ font-size: 16px; }}
[data-testid="stMarkdownContainer"] p.note {{ font-size: 13px; color: {MUTED}; margin-top: 28px; }}
</style>
"""

base_css()
st.markdown(CSS, unsafe_allow_html=True)
ss = st.session_state

# 역을 고르면 그 역 실시간 화면으로 (콜백에서 고른 값을 옮겨 두고, 본문에서 이동)
if ss.pop("main_go", False):
    st.switch_page(LIVE_PAGE)

st.markdown(f'<h1 class="brand">{html.escape(SERVICE_NAME)}</h1>'
            f'<p class="tagline">{html.escape(SERVICE_TAGLINE)}</p>', unsafe_allow_html=True)

fact = latest_month_fact(get_monthly(), TARGET_STATION) if get_monthly() is not None else None
if fact:
    m = fact["month"]
    st.markdown(f'<p class="fact">{TARGET_STATION}역은 {m.year}년 {m.month}월에 하루 평균 '
                f'<b>{fact["per_day"]:,.0f}명</b>이 타고 내렸어요. 공공데이터로 언제 덜 붐비는지 알려드려요.</p>',
                unsafe_allow_html=True)

# ---------------------------------------------------------------- 노선 → 역
st.markdown('<h2 class="sec">노선에서 역 찾기</h2>'
            '<p class="sec-sub">역을 누르면 그 역으로 오는 열차가 지금 어디쯤인지 보여줘요</p>', unsafe_allow_html=True)
now = now_kst()
net, _ = get_route_network(service_day_type(now))
line = choice("노선", LINES, default=ss.get("live_line", "7호선"), key="main_line")
names = line_order(net, line)


def pick():
    v = ss.get("main_pick")
    if v:
        ss["live_line"], ss["live_station"] = line, v
        ss["main_pick"] = None
        ss["main_go"] = True


st.pills("역", names, format_func=label, selection_mode="single", key="main_pick", on_change=pick,
         label_visibility="collapsed")

# ---------------------------------------------------------------- 할 수 있는 것
st.markdown('<h2 class="sec">이런 걸 할 수 있어요</h2>', unsafe_allow_html=True)
st.page_link(LIVE_PAGE, label="역 실시간 · 우리 역에 오는 열차가 지금 어디쯤인지", icon=":material/train:")
st.page_link("views/0_홈.py", label="언제 탈까 · 요일·시간대별로 덜 붐비는 시간 추천", icon=":material/schedule:")
st.page_link("views/6_길찾기.py", label="역에서 역까지 · 몇 시 열차를 타고 어디서 갈아타는지", icon=":material/route:")
st.page_link("views/5_막차_택시비.py", label="막차 놓쳤을 때 · 지하철로 최대한 가고 택시는 가장 싸게",
             icon=":material/local_taxi:")

st.markdown('<p class="note">숭실대학교 팀 프로젝트(백산수) · 데이터: 서울교통공사, 서울시, 국가철도공단 공공데이터</p>',
            unsafe_allow_html=True)
