"""역에서 역까지: 실제 시각표로 탈 열차, 갈아타는 곳과 시각, 그때 열차 혼잡도

결과는 열차 카드(DESIGN.md 4장): 다음 열차 10대를 옆으로 넘겨 고르면 바로 아래 순서가 바뀐다.
카드와 순서는 src/route_view.py + src/route_cards.html이 그린다.
"""
from datetime import time

import streamlit as st
from streamlit.errors import StreamlitAPIException

from src.config import TARGET_STATION
from src.journey import Congestion, load_congestion, plan_journey
from src.route_view import label, render
from src.transit import DAY_TYPES, parse_time, service_day_type
from src.ui import FONT, MUTED, NAVY, SECONDARY, base_css, get_route_network, now_kst

CSS = f"""
<style>
[data-testid="stMarkdownContainer"] h1.route-title {{ font-family: {FONT}; font-weight: 600; color: {NAVY};
     font-size: clamp(28px, 6.5vw, 36px); letter-spacing: -0.02em; margin: 0 0 8px; padding: 0; }}
.route-title a {{ display: none; }}
[data-testid="stMarkdownContainer"] p.route-sub {{ color: {SECONDARY}; margin: 0 0 8px; max-width: 34em; }}
[data-testid="stMarkdownContainer"] p.note {{ font-size: 13px; color: {MUTED}; margin-top: 24px; }}
[data-testid="stIFrame"] {{ border: 0; }}
</style>
"""


def get_network(day: str):
    return get_route_network(day)


@st.cache_resource(show_spinner="칸별 정보 준비 중…")
def get_seats(day: str):
    from src.carseat import CarSeat
    m = CarSeat(get_network(day)[0])
    return m if m else None


@st.cache_resource(show_spinner=False)
def get_congestion():
    return Congestion(load_congestion())


@st.cache_data(show_spinner="열차 찾는 중…", max_entries=64)
def find_trains(day: str, origin: str, dest: str, depart: float) -> list[dict]:
    """출발 시각 이후 탈 수 있는 열차 10대 (가장 빨리 도착하는 순)."""
    net, _ = get_network(day)
    return plan_journey(net, get_congestion(), origin, dest, depart, day, alternatives=9)


# ------------------------------------------------------------------ 화면
base_css()
st.markdown(CSS, unsafe_allow_html=True)
st.markdown('<h1 class="route-title">역에서 역까지</h1>'
            '<p class="route-sub">실제 열차 시각표로 다음 열차들을 보여줘요. 열차를 누르면 갈아타는 곳과 '
            '그때 열차가 얼마나 붐비는지 바로 바뀌어요.</p>', unsafe_allow_html=True)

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
results = find_trains(day, origin, dest, depart) if origin != dest else []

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
        st.iframe(render(results, get_seats(day)), height="content")
        if not cong:
            st.caption("열차 혼잡도 파일(data/transit/congestion.csv)이 없어서 혼잡도는 빼고 보여줘요.")

with st.expander("계산 방법 보기"):
    st.markdown(f"""
- **시각:** 서울교통공사 열차운행시각표({DAY_TYPES[day]})의 실제 출발·도착 시각이에요. 지연은 반영하지 못해요.
- **갈아타기:** 환승역마다 서울교통공사가 잰 환승 거리와 걷는 시간에 1분을 더했어요. 이름이 다른 역끼리는 400m 이내면 걸어서 갈아타요.
- **혼잡도:** 서울교통공사 지하철혼잡도정보의 30분 단위 값이에요. 그 역을 그 방향으로 떠나는 열차 한 칸에 정원의 몇 %가 탔는지예요.
  34% 이하는 앉을 수 있고, 80% 이하는 서서 여유 있게, 130% 이하는 붐비고, 그 위는 매우 붐벼요.
- **앉아 갈 칸 (추정):** 사람들은 내릴 역의 계단·환승 통로 바로 앞 칸으로 타고 내린다고 보고, 서울교통공사 빠른하차정보와
  국토교통부 빠른 환승 정보로 역·방향마다 그 칸을 찾았어요. 중간역의 하차 인원(최근 12개월 하루 평균 ÷ 그 시간 열차 수) 중
  앉아 있던 사람 몫이 그 칸에서 내리면, 서 있는 사람 수에 비해 자리가 얼마나 나는지 칸마다 더했어요. 일찍 나는 자리일수록 더 쳐요.
  실제 칸별 인원은 공개되지 않아서 '확률'이 아니라 칸끼리 비교한 높음·보통·낮음으로만 보여줘요.
- **요금:** 역 사이 직선거리를 더한 값으로 계산한 교통카드 요금이라 실제와 100~200원 다를 수 있어요.
- **신분당선:** 국가철도공단 도시철도 운행정보(2026년 6월 기준)의 시각표예요. 열차 혼잡도 자료가 없어서 혼잡도는 나오지 않고,
  요금에는 신분당선 별도 운임이 빠져 있어요.
- 9호선과 코레일 구간은 아직 시각표를 넣지 않아서 빠져 있어요.
""")

st.markdown('<p class="note">데이터: 서울교통공사 열차운행시각표(2026.09.01 기준), 지하철혼잡도정보, '
            '환승역거리 소요시간 정보, 국가철도공단 도시철도 운행정보·신분당선 역위치 (공공데이터)</p>', unsafe_allow_html=True)
