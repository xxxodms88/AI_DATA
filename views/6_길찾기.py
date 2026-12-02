"""역에서 역까지: 실제 시각표로 탈 열차, 갈아타는 곳과 시각, 그때 열차 혼잡도"""
import html
import math
from datetime import time

import streamlit as st
from streamlit.errors import StreamlitAPIException

from src.config import TARGET_STATION
from src.journey import Congestion, congestion_level, load_congestion, plan_journey
from src.transit import DAY_TYPES, Network, fmt_time, load_transfer_times, load_transit, parse_time, service_day_type
from src.ui import (BUSY, CARD, EASY, FONT, HAIRLINE, LINE_COLORS, MID, MUTED, NAVY, PACKED, SECONDARY,
                    base_css, now_kst)

LEVEL_COLOR = {"여유": EASY, "보통": MID, "붐빔": BUSY, "매우 붐빔": PACKED}

CSS = f"""
<style>
[data-testid="stMarkdownContainer"] h1.route-title {{ font-family: {FONT}; font-weight: 600; color: {NAVY};
     font-size: clamp(28px, 6.5vw, 36px); letter-spacing: -0.02em; margin: 0 0 8px; padding: 0; }}
.route-title a {{ display: none; }}
[data-testid="stMarkdownContainer"] p.route-sub {{ color: {SECONDARY}; margin: 0 0 20px; max-width: 34em; }}
[data-testid="stMarkdownContainer"] p.route-time {{ font-family: {FONT}; font-weight: 600; color: {NAVY};
     font-size: clamp(28px, 7.2vw, 36px); line-height: 1.2; letter-spacing: -0.02em; margin: 0 0 4px; }}
[data-testid="stMarkdownContainer"] p.route-meta {{ color: {SECONDARY}; margin: 0 0 16px; }}
.trip {{ background: {CARD}; border: 1px solid {HAIRLINE}; border-radius: 12px; padding: 20px 20px 8px;
        margin: 0 0 16px; }}
.trip ol {{ list-style: none; margin: 0; padding: 0; }}
.trip li {{ display: grid; grid-template-columns: 52px 20px 1fr; column-gap: 8px; margin: 0; padding: 0; }}
.trip .t {{ font-weight: 600; color: {NAVY}; font-size: 16px; line-height: 24px; }}
.trip .rail {{ position: relative; }}
.trip .rail::before {{ content: ""; position: absolute; left: 7px; top: 24px; bottom: 0; width: 6px;
                      background: var(--c, #C9CDD3); border-radius: 3px; }}
.trip li.walk .rail::before {{ background: none; border-left: 2px dashed #A7ADB8; left: 9px; width: 0; }}
.trip li.end .rail::before {{ display: none; }}
.trip .dot {{ position: absolute; left: 2px; top: 6px; width: 16px; height: 16px; border-radius: 50%;
             background: {CARD}; border: 4px solid var(--c, {NAVY}); box-sizing: border-box; }}
.trip .body {{ padding: 0 0 20px; }}
.trip .what {{ color: {NAVY}; font-weight: 600; font-size: 16px; line-height: 24px; }}
.trip .sub {{ color: {SECONDARY}; font-size: 14px; line-height: 1.5; margin-top: 2px; }}
.trip .badge {{ display: inline-block; color: {NAVY}; font-size: 13px; font-weight: 600; padding: 0 6px;
               border: 2px solid var(--c); border-radius: 4px; margin-right: 6px; vertical-align: 1px; }}
.trip .crowd {{ display: inline-flex; align-items: center; gap: 6px; color: {NAVY}; font-size: 14px;
               margin-top: 6px; }}
.trip .crowd i {{ width: 12px; height: 12px; border-radius: 2px; display: inline-block; }}
[data-testid="stMarkdownContainer"] p.next {{ color: {SECONDARY}; font-size: 15px; margin: 0 0 24px; }}
[data-testid="stMarkdownContainer"] p.next b {{ color: {NAVY}; font-weight: 600; }}
[data-testid="stMarkdownContainer"] p.note {{ font-size: 13px; color: {MUTED}; margin-top: 24px; }}
</style>
"""


@st.cache_resource(show_spinner="시각표 불러오는 중…")
def get_network(day: str):
    stations, timetable, state = load_transit(include_bus=False, day=day)
    return Network(stations, timetable, load_transfer_times()), state


@st.cache_resource(show_spinner=False)
def get_congestion():
    return Congestion(load_congestion())


def label(name: str) -> str:
    return "서울역" if name == "서울" else name


def crowd_html(pct, prefix: str) -> str:
    lv = congestion_level(pct)
    if lv is None:
        return ""
    long, short = lv
    return (f'<div class="crowd"><i style="background:{LEVEL_COLOR[short]}" aria-hidden="true"></i>'
            f'{html.escape(prefix)} {long} (혼잡도 {pct:.0f}%)</div>')


def timeline(result: dict, origin: str) -> str:
    items = []
    steps = result["legs"]
    for i, s in enumerate(steps):
        if s["kind"] == "ride":
            c = LINE_COLORS.get(s["line"], NAVY)
            badge = f'<span class="badge">{html.escape(s["line"])}</span>'
            sub = f'{html.escape(label(s["toward"]))} 방면 · {s["stops"]}개 역 · {round(s["alight"] - s["board"])}분'
            crowd = crowd_html(s["pct_board"], "탈 때")
            w = s["worst"]
            if w and s["pct_board"] is not None and w[2] - s["pct_board"] >= 10:
                crowd += crowd_html(w[2], f"{label(w[0])}부터")
            items.append(f'<li style="--c:{c}"><span class="t">{fmt_time(s["board"])}</span>'
                         f'<span class="rail"><span class="dot"></span></span>'
                         f'<div class="body"><div class="what">{badge}{html.escape(label(s["from"]))}에서 타기</div>'
                         f'<div class="sub">{sub}</div>{crowd}</div></li>')
            nxt = steps[i + 1] if i + 1 < len(steps) else None
            if nxt is None:
                items.append(f'<li class="end" style="--c:{c}"><span class="t">{fmt_time(s["alight"])}</span>'
                             f'<span class="rail"><span class="dot"></span></span>'
                             f'<div class="body"><div class="what">{html.escape(label(s["to"]))} 도착</div></div></li>')
        else:
            mins = math.ceil(s["minutes"])
            if s["same_name"]:
                what = f'{html.escape(label(s["from"]))}에서 {html.escape(s["to_line"])}으로 갈아타기'
            else:
                what = f'{html.escape(label(s["to"]))}역({html.escape(s["to_line"])})까지 걷기'
            start = fmt_time(s["start"]) if s["start"] is not None else ""
            items.append(f'<li class="walk"><span class="t">{start}</span>'
                         f'<span class="rail"><span class="dot" style="--c:#A7ADB8"></span></span>'
                         f'<div class="body"><div class="what">{what}</div>'
                         f'<div class="sub">걸어서 약 {mins}분 · {s["meters"]:,}m</div></div></li>')
    return f'<div class="trip"><ol aria-label="{html.escape(label(origin))}에서 가는 순서">{"".join(items)}</ol></div>'


# ------------------------------------------------------------------ 화면
base_css()
st.markdown(CSS, unsafe_allow_html=True)
st.markdown('<h1 class="route-title">역에서 역까지</h1>'
            '<p class="route-sub">실제 열차 시각표로 몇 시 몇 분 열차를 타고, 어디서 갈아타는지, '
            '그때 열차가 얼마나 붐비는지 알려줘요.</p>', unsafe_allow_html=True)

answer = st.container()

now = now_kst()
default_t = time(now.hour, now.minute - now.minute % 5)
day = st.session_state.get("route_day") or service_day_type(now)
net, state = get_network(day)
cong = get_congestion()
names = sorted({net.names[n] for n in net.coords})

for key, default in (("route_from", "홍대입구"), ("route_to", TARGET_STATION)):
    if st.session_state.get(key) not in names:
        st.session_state[key] = default if default in names else names[0]


def swap():
    st.session_state.route_from, st.session_state.route_to = st.session_state.route_to, st.session_state.route_from


c1, c2 = st.columns(2)
origin = c1.selectbox("출발역", names, key="route_from", format_func=label)
dest = c2.selectbox("도착역", names, key="route_to", format_func=label)
c3, c4 = st.columns([3, 2], vertical_alignment="bottom")
dep_time = c3.time_input("출발 시각", value=default_t, step=300)
c4.button("출발·도착 서로 바꾸기", on_click=swap, use_container_width=True)

with st.expander("운행표 바꾸기"):
    st.segmented_control("운행표", list(DAY_TYPES), format_func=DAY_TYPES.get, default=service_day_type(now),
                         key="route_day", help="새벽 4시 전은 전날 운행표예요 (금요일 밤 0시 30분 → 평일)")

depart = parse_time(dep_time.strftime("%H:%M"))
results = plan_journey(net, cong, origin, dest, depart, day) if origin != dest else []

with answer:
    if origin == dest:
        st.info("출발역과 도착역이 같아요. 아래에서 도착역을 바꿔 보세요.")
    elif not results:
        st.warning(f"{dep_time:%H:%M} 이후에는 {label(dest)}까지 가는 열차가 없어요. 막차가 끊겼으면 "
                   "'막차 놓쳤을 때'에서 택시비를 줄이는 방법을 찾아보세요.")
        try:
            st.page_link("views/5_막차_택시비.py", label="막차 놓쳤을 때 열기")
        except StreamlitAPIException:  # app.py 없이 이 화면만 실행했을 때
            pass
    else:
        best = results[0]
        xfer = "갈아타지 않아요" if best["transfers"] == 0 else f"{best['transfers']}번 갈아타요"
        st.markdown(f'<p class="route-time">{fmt_time(best["board"])} 타면 {fmt_time(best["arrive"])} 도착</p>'
                    f'<p class="route-meta">{round(best["minutes"])}분 · {xfer} · {best["fare"]:,}원 (교통카드)</p>',
                    unsafe_allow_html=True)
        st.markdown(timeline(best, origin), unsafe_allow_html=True)
        if len(results) > 1:
            n = results[1]
            st.markdown(f'<p class="next">이 열차를 놓치면 <b>{fmt_time(n["board"])}</b>에 타서 '
                        f'<b>{fmt_time(n["arrive"])}</b>에 도착해요 ({round(n["arrive"] - best["arrive"])}분 늦게).</p>',
                        unsafe_allow_html=True)
        if not cong:
            st.caption("열차 혼잡도 파일(data/transit/congestion.csv)이 없어서 혼잡도는 빼고 보여줘요.")

with st.expander("계산 방법 보기"):
    st.markdown(f"""
- **시각:** 서울교통공사 열차운행시각표({DAY_TYPES[day]})의 실제 출발·도착 시각이에요. 지연은 반영하지 못해요.
- **갈아타기:** 환승역마다 서울교통공사가 잰 환승 거리와 걷는 시간에 1분을 더했어요. 이름이 다른 역끼리는 400m 이내면 걸어서 갈아타요.
- **혼잡도:** 서울교통공사 지하철혼잡도정보의 30분 단위 값이에요. 그 역을 그 방향으로 떠나는 열차 한 칸에 정원의 몇 %가 탔는지예요.
  34% 이하는 앉을 수 있고, 80% 이하는 서서 여유 있게, 130% 이하는 붐비고, 그 위는 매우 붐벼요.
- **요금:** 역 사이 직선거리를 더한 값으로 계산한 교통카드 요금이라 실제와 100~200원 다를 수 있어요.
- 9호선, 신분당선, 코레일 구간은 시각표가 없어서 빠져 있어요.
""")

st.markdown('<p class="note">데이터: 서울교통공사 열차운행시각표(2026.09.01 기준), 지하철혼잡도정보, '
            '환승역거리 소요시간 정보 (공공데이터)</p>', unsafe_allow_html=True)
