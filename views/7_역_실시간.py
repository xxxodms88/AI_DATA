"""역 실시간: 이 역으로 오는 열차가 지금 어디쯤인지, 몇 시에 도착하는지 (15초마다 갱신)"""
import html
from datetime import datetime, time

import streamlit as st
from streamlit.errors import StreamlitAPIException

from src.config import TARGET_STATION
from src.realtime import api_key, fetch_positions, line_order, minute_of, station_board
from src.route_view import label
from src.transit import DAY_TYPES, fmt_time, service_day_type
from src.ui import (BUSY, CARD, FONT, HAIRLINE, LINE_COLORS, MUTED, NAVY, PACKED, SECONDARY, base_css,
                    get_data, get_route_network, now_kst)

LINES = ["1호선", "2호선", "3호선", "4호선", "5호선", "6호선", "7호선", "8호선", "신분당선"]

CSS = f"""
<style>
[data-testid="stMarkdownContainer"] h1.live-title {{ font-family: {FONT}; font-weight: 600; color: {NAVY};
     font-size: clamp(30px, 8vw, 40px); letter-spacing: -0.02em; margin: 0; padding: 0; }}
.live-title a {{ display: none; }}
.live-line {{ display: inline-block; border: 2px solid var(--c); border-radius: 4px; padding: 0 8px;
             font-weight: 600; font-size: 14px; color: {NAVY}; margin: 0 0 6px; }}
[data-testid="stMarkdownContainer"] p.live-meta {{ color: {SECONDARY}; font-size: 14px; margin: 4px 0 16px; }}
.dir {{ background: {CARD}; border: 1px solid {HAIRLINE}; border-radius: 12px; padding: 16px 16px 4px; margin: 0 0 12px; }}
.dir h2 {{ font-family: {FONT}; font-size: 17px; font-weight: 600; color: {NAVY}; margin: 0 0 8px; padding: 0; }}
.dir h2 a {{ display: none; }}
.tr {{ border-top: 1px solid {HAIRLINE}; padding: 12px 0; }}
.tr:first-of-type {{ border-top: 0; padding-top: 4px; }}
.tr-top {{ display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }}
.tr .eta {{ font-family: {FONT}; font-weight: 600; font-size: 26px; color: {NAVY}; letter-spacing: -0.02em; }}
.tr .at {{ color: {SECONDARY}; font-size: 15px; }}
.tr .tag {{ font-size: 12px; font-weight: 600; border-radius: 4px; padding: 1px 6px; border: 1px solid currentColor; }}
.tr .where {{ font-size: 15px; color: {NAVY}; margin-top: 2px; }}
.tr .src {{ font-size: 13px; color: {MUTED}; margin-top: 2px; }}
.track {{ display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; margin: 10px 0 4px; position: relative; }}
.track::before {{ content: ""; position: absolute; left: 6%; right: 6%; top: 9px; height: 4px; border-radius: 2px;
                 background: var(--c); opacity: .35; }}
.st {{ position: relative; text-align: center; font-size: 11px; color: {SECONDARY}; line-height: 1.2; padding-top: 22px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.st::before {{ content: ""; position: absolute; top: 5px; left: 50%; width: 12px; height: 12px; margin-left: -6px;
              border-radius: 50%; background: #fff; border: 3px solid var(--c); box-sizing: border-box; }}
.st.me {{ color: {NAVY}; font-weight: 600; }}
.st.me::before {{ background: var(--c); }}
.train {{ position: absolute; top: 0; width: 22px; height: 22px; margin-left: -11px; border-radius: 6px;
         background: {NAVY}; color: #fff; font-size: 12px; font-weight: 600; display: grid; place-items: center; }}
@media (prefers-reduced-motion: no-preference) {{ .train {{ transition: left 600ms cubic-bezier(0.22, 1, 0.36, 1); }} }}
[data-testid="stMarkdownContainer"] p.note {{ font-size: 13px; color: {MUTED}; margin-top: 16px; }}
</style>
"""


@st.cache_data(ttl=10, show_spinner=False)
def live_positions(line: str, key: str):
    """실시간 위치 (10초 동안 같은 응답을 재사용). 실패하면 빈 목록."""
    return fetch_positions(line, key), datetime.now()


def track_html(a, color: str) -> str:
    names = [label(n) for n, _ in a.path]
    n = len(names)
    cells = "".join(f'<div class="st{" me" if i == n - 1 else ""}" title="{html.escape(nm)}">{html.escape(nm)}</div>'
                    for i, nm in enumerate(names))
    left = (a.pos_index + 0.5) / n * 100 if n else 0
    left = max(3, min(97, left))
    train = f'<div class="train" style="left:{left:.1f}%" aria-hidden="true">▶</div>' if a.pos_index >= 0 else ""
    return (f'<div class="track" style="--c:{color}" aria-label="지나온 역 {", ".join(names)}">'
            f'{cells}{train}</div>')


def board_html(board: dict, now_min: float, color: str, sample_key: bool) -> str:
    out = []
    for toward, trains in board.items():
        rows = []
        for i, a in enumerate(trains):
            left = a.eta - now_min
            here = a.pos_index >= len(a.path) - 1          # 우리 역에 있음
            next_is_me = not here and a.stops_away == 0     # 바로 전 역과 우리 역 사이
            eta_txt = "지금 이 역" if here else ("곧 도착" if left < 1 else f"{int(left)}분 후")
            away = "역에 도착" if here else ("다음이 이 역" if next_is_me else f"{a.stops_away}정거장 전")
            tags = []
            if a.live and a.delay >= 1:
                tags.append(f'<span class="tag" style="color:{BUSY}">{a.delay:.0f}분 늦음</span>')
            if a.last_train:
                tags.append(f'<span class="tag" style="color:{PACKED}">막차</span>')
            if a.live:
                age = f"{a.age_s:.0f}초 전" if a.age_s is not None and a.age_s >= 0 else "방금"
                src = f"실시간 ({age} 정보) · 열차 {html.escape(a.train_no)}"
            else:
                src = "시각표 기준 추정" + (" · 체험 키라 실시간은 노선당 5대만" if sample_key else "")
            rows.append(
                f'<div class="tr"><div class="tr-top"><span class="eta">{eta_txt}</span>'
                f'<span class="at">{fmt_time(a.eta)} 도착 · {html.escape(label(a.terminus))}행 · {away}</span>'
                f'{"".join(tags)}</div>'
                f'<div class="where">{html.escape(a.where)}</div><div class="src">{src}</div>'
                + (track_html(a, color) if i == 0 else "") + "</div>")
        out.append(f'<section class="dir"><h2>{html.escape(label(toward))} 방면</h2>{"".join(rows)}</section>')
    return "".join(out)


# ------------------------------------------------------------------ 화면
base_css()
st.markdown(CSS, unsafe_allow_html=True)

now = now_kst()
day = service_day_type(now)
net, _ = get_route_network(day)

ss = st.session_state
qp = st.query_params
if qp.get("line") in LINES:          # 처음 화면 노선도에서 누른 역
    ss["live_line"] = qp["line"]
    if qp.get("station"):
        ss["live_station"] = qp["station"]
    qp.clear()
if ss.get("live_line") not in LINES:
    ss["live_line"] = "7호선"
head = st.container()
c1, c2 = st.columns([2, 3])
line = c1.selectbox("노선", LINES, key="live_line")
names = line_order(net, line)
if ss.get("live_station") not in names:
    ss["live_station"] = TARGET_STATION if TARGET_STATION in names else names[0]
station = c2.selectbox("역", names, key="live_station", format_func=label)
color = LINE_COLORS.get(line, NAVY)
with st.expander("다른 시각으로 보기"):
    st.caption("발표·연습용이에요. 고른 시각의 시각표로 열차 위치를 추정해서 보여줘요 (실시간 정보는 쓰지 않아요).")
    other = st.toggle("지금 대신 이 시각으로 보기", key="live_use_other")
    other_t = st.time_input("시각", value=time(8, 0), step=300, key="live_other_t", disabled=not other)

with head:
    st.markdown(f'<span class="live-line" style="--c:{color}">{html.escape(line)}</span>'
                f'<h1 class="live-title">{html.escape(label(station))}</h1>', unsafe_allow_html=True)


@st.fragment(run_every=15)
def live_board():
    key, sample = api_key()
    t = now_kst()
    if other:  # 고른 시각, 시각표만
        t = t.replace(hour=other_t.hour, minute=other_t.minute, second=0)
        positions = []
    else:
        positions, _ = live_positions(line, key)
    now_min = minute_of(t)
    board = station_board(net, line, station, now_min, positions,
                          received_now=t.replace(tzinfo=None))
    status = ("고른 시각의 시각표로 추정" if other else
              f"실시간 열차 {len(positions)}대 받음" if positions else "실시간 정보를 받지 못해 시각표로 추정")
    st.markdown(f'<p class="live-meta">{t:%H:%M:%S} 기준 · {DAY_TYPES[day]} 운행표 · {status} · 15초마다 새로고침</p>',
                unsafe_allow_html=True)
    if not board:
        st.info("앞으로 40분 안에 이 역에 오는 열차가 없어요. 오늘 운행이 끝났거나 이 역이 종착역일 수 있어요. "
                "위 '다른 시각으로 보기'에서 낮 시간으로 바꿔 볼 수 있어요.")
        return
    st.markdown(board_html(board, now_min, color, sample and not positions and not other), unsafe_allow_html=True)


live_board()

st.markdown('<p class="note">문이 열렸는지·닫혔는지는 공공데이터에 없어요. "서 있어요"는 역에 도착해서 아직 떠나지 않은 '
            '상태예요. 도착 예정은 시각표 시각에 실시간 위치로 계산한 지연을 더한 값이에요.</p>', unsafe_allow_html=True)

df, _ = get_data()
c3, c4 = st.columns(2)
try:
    if station in set(df["station"]):
        if c3.button("이 역 붐비는 시간 보기", use_container_width=True):
            ss["station"] = station
            st.switch_page("views/0_홈.py")
    if c4.button("여기서 길찾기", use_container_width=True):
        ss["route_from"] = station
        st.switch_page("views/6_길찾기.py")
except StreamlitAPIException:  # app.py 없이 이 화면만 실행했을 때
    pass

st.markdown('<p class="note">데이터: 서울시 지하철 실시간 열차 위치정보(서울 열린데이터광장), '
            '서울교통공사 열차운행시각표·국가철도공단 도시철도 운행정보 (공공데이터)</p>', unsafe_allow_html=True)
