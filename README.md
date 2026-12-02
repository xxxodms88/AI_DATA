# 🚇 숭실대입구역 혼잡 패턴 분석 앱

서울교통공사 공공데이터로 숭실대입구역(7호선)의 시간대·요일·학기별 승하차 패턴을 분석하고, **덜 붐비는 등하교 시간대**를 추천하는 Streamlit 앱입니다.

## 실행 방법

```bash
pip install -r requirements.txt
streamlit run app.py
```


## 화면 구성과 디자인

- **언제 탈까**(첫 화면): 역명판 → 혼잡 판정 한 문장 → 추천 → 05~24시 혼잡 막대. 휴대폰 우선.
- **역에서 역까지**: 출발역·도착역·출발 시각을 고르면 다음 열차 10대를 카드로 보여줍니다. 카드를 누르면 "08:31 타면 09:02 도착", 갈아타는 역과 시각, 탈 때 열차 혼잡도가 바로 바뀌고, 덜 붐비는 열차를 따로 표시합니다.
- **막차 놓쳤을 때**: 밤 화면(남색) + '막차 안내' 전광판 형태의 추천 경로.
- **분석 근거**: 히트맵·피크·비교·역 유형 (발표용).
- **디자인 규칙: `DESIGN.md`** (화면을 고치기 전에 읽기, PR 전 체크리스트 포함)
- 처음 디자인을 정한 기록: `docs/superpowers/specs/2026-11-26-ui-redesign-design.md`
- 글꼴(Paperlogy 페이퍼로지, SIL OFL 1.1)은 `static/fonts/`에 내장되어 있어 인터넷 글꼴 서버 없이도 보입니다.
- 받아야 하는 데이터·API 키 목록: `docs/DATA_AND_API.md`


## 실제 데이터 (2025~2026)

저장소에 정제된 실제 데이터가 들어 있습니다(비교 대상 14개 역).

| 파일 | 내용 | 출처 |
|------|------|------|
| `data/processed/subway_clean.csv` | 2025년 1~12월, 하루·시간대별 승하차 | 서울교통공사 역별 일별 시간대별 승하차인원 (data.go.kr 15048032) |
| `data/processed/subway_monthly.csv` | 2025년 1월~2026년 10월, 달별·시간대별 합계 | 서울시 지하철 호선별 역별 시간대별 승하차 인원 (열린데이터광장 OA-12252) |

- 요일·학기 분석과 추천은 2025년 일별 데이터, "2025 vs 2026" 비교와 첫 화면의 최근 달 한 줄은 월별 데이터를 씁니다.
- 학기·방학 구분은 숭실대 공식 학사일정(2025·2026)입니다.

**최근 달로 갱신하기** (매월 5일 이후): 열린데이터광장 OA-12252에서 CSV를 받아

```bash
python -m src.monthly 받은파일.csv --since 202501
```

**2026년 일별 데이터가 나오면**(2027년 가을 예정): data.go.kr 15048032에서 받아 `data/raw/`에 2025년 파일과 함께 두고

```bash
python -m src.preprocess data/raw
```

원본 CSV(25~30MB)는 `.gitignore`로 저장소에 올리지 않습니다.

## 폴더 구조와 담당

```
app.py                   # 앱 시작 파일 (메뉴 목록)
static/fonts/            # 내장 글꼴 (라이선스는 static/fonts/README.md)
docs/                    # 데이터·API 목록, 디자인 문서
views/                   # 각 화면 (app.py 목록에 등록)
  0_홈.py                # 오늘의 추천 (요일·학기 자동 판단 → 덜 붐비는 시간대)
  1_혼잡도_히트맵.py      # 요일 × 시간대 히트맵
  2_시간대_피크.py        # 시간대별 승하차 그래프 + 피크 탐지
  3_조건_비교.py          # 학기/방학 · 평일/주말 · 2025 vs 2026 + t-검정
  4_역_유형_분석.py       # K-means 역 유형 분류 + 엘보우
  5_막차_택시비.py        # 막차 끊겼을 때 지하철+택시 최저 요금 경로
  6_길찾기.py            # 역에서 역까지: 탈 열차, 환승 시각, 열차 혼잡도
src/
  config.py              # 대상 역, 학사일정(2025·2026), 비교 연도
  preprocess.py          # [팀원 1] 수집·병합·정제
  data_loader.py         # 정제 데이터 로드 + 요일/학기 변수, 월별 데이터 로드
  monthly.py             # 월별 시간대별 데이터 정제 (중복 행 제거)
  analysis.py            # [팀원 2] 피크 탐지, 조건 비교, 통계 검정
  clustering.py          # [팀원 3] 비율 벡터, 엘보우, K-means
  recommend.py           # [팀원 4] 상대 혼잡도, 추천 로직
  taxi.py                # 택시·지하철 요금 계산
  transit.py             # 노선·심야 시간표 + 막차 반영 경로 탐색
  night_route.py         # 택시비 최소 하차 위치 찾기
  journey.py             # 역 → 역 경로, 환승, 열차 혼잡도
  route_view.py          # 역에서 역까지 열차 카드 데이터 (그리기는 route_cards.html)
  timetable.py           # 열차 시각표·혼잡도·환승시간 원본 → data/transit/ 변환
  bus.py                 # 심야버스 노선·배차 -> 시간표 변환
  sample_data.py         # 개발용 가짜 데이터
  ui.py                  # 디자인 토큰, 역명판·혼잡 막대, 공통 사이드바
tests/test_core.py       # python -m pytest -q
```

## 막차 택시비 절약 기능

막차가 끊겼거나 곧 끊길 때, 지하철·심야버스로 갈 수 있는 모든 역·정류장을 후보로 두고
`대중교통 요금 + 거기서 목적지까지 택시 요금`이 가장 싼 곳을 찾습니다.
'시간 가치(원/분)'를 올리면 조금 비싸도 빨리 도착하는 경로를 추천합니다.

- 탐색: Connection Scan 알고리즘. 시간표에 남은 열차만 쓰니까 중간역에서 끝나는 막차, 이미 끊긴 환승 열차가 자동으로 반영됩니다.
- 택시 요금: 서울 중형택시 요금표 (심야 22~23시·02~04시 20%, 23~02시 40%, 시계외 20%). `src/config.py`에서 수정.
- 거리: 직선거리 × 1.3 추정.
- 심야버스: 첫차·막차·배차간격으로 운행 시각을 만들어 지하철과 같이 탐색합니다. 400m 이내 역·정류장은 걸어서 환승.

지하철은 **실제 시간표(2026년 9월 1일 기준)와 실제 역 좌표**가 `data/transit/`에 들어 있습니다(1~8호선 276개 역).
출발하는 날에 맞춰 평일·토요일·일요일·공휴일 운행표를 고릅니다. 새벽 4시 전에 출발하면 전날 운행표를 씁니다.

| 파일 | 컬럼 | 출처 |
|------|------|------|
| `stations.csv` | line, station, seq, lat, lon | 서울교통공사_1_8호선 역사 좌표(위경도) 정보 (data.go.kr 15099316) |
| `timetable_DAY.csv.gz`, `timetable_SAT.csv.gz`, `timetable_END.csv.gz` | trip_id, line, station, time | 서울교통공사_서울 도시철도 열차운행시각표 (data.go.kr 15098251), 하루 전체 |
| `congestion.csv` | day, line, code, direction, slot, pct | 서울교통공사_지하철혼잡도정보 (data.go.kr 15071311), 30분 단위 |
| `transfer_times.csv` | line, station, to_line, seconds, meters | 서울교통공사_환승역거리 소요시간 정보 (data.go.kr 15044419) |
| `bus_routes.csv` | route, seq, stop_id, stop_name, lat, lon | 서울 열린데이터광장 '서울시 버스 노선 정보 조회'(OA-1095) xlsx에서 변환 (아래 명령) |
| `bus_schedule.csv` | route, first, last, headway_min | N버스 노선별 첫차·막차·배차간격 (서울버스 앱·버스정보 사이트에서 확인해 입력) |

시간표가 바뀌면 파일을 다시 받아 변환합니다 (키 필요 없음).

```bash
python -m src.timetable 열차운행시각표.csv 역사좌표.csv --congestion 지하철혼잡도.csv --transfers 환승역거리소요시간.csv
```

**역에서 역까지** 화면은 같은 시각표로 가장 빨리 도착하는 열차를 찾고, 같은 시각에 도착한다면 출발역에서 가장 늦게 떠나는 열차를 권합니다. 환승 시간은 환승역마다 잰 값(+1분)을 쓰고, 열차 혼잡도는 그 역을 그 방향으로 떠나는 30분 단위 값(정원 대비 %)입니다.

9호선과 코레일 구간(1호선 일부 등)은 좌표 파일에 없어서 빠집니다.

**심야버스:** N버스 18개 노선의 정류장·좌표(서울시버스노선별정류소정보 2026-11-02, 열린데이터광장 OA-1095)는
`data/transit/bus_routes.csv`에 들어 있습니다. 첫차·막차·배차간격은 파일로 공개되지 않아서 아직 비어 있고,
그동안 앱은 지하철만 계산합니다. 둘 중 하나로 `data/transit/bus_schedule.csv`를 만들면 바로 반영됩니다.

1. API (권장): 공공데이터포털에서 **서울특별시_노선정보조회 서비스**(data.go.kr 15000193) 활용신청 → 일반 인증키(Decoding)를 받습니다.
   내 컴퓨터에서 `.streamlit/secrets.toml.example`을 복사해 `.streamlit/secrets.toml`로 저장하고, `DATA_GO_KR_SERVICE_KEY = "발급받은키"`를 채운 뒤
   ```bash
   python -m src.bus schedule
   ```
   만들어진 `data/transit/bus_schedule.csv`만 커밋합니다. 키는 `secrets.toml`에만 두고 저장소·단톡방·채팅에 올리지 마세요
   (`secrets.toml`은 `.gitignore`에 들어 있습니다).
2. 손으로: `data/transit/bus_schedule_template.csv`를 서울버스 앱에서 본 값으로 채워 `bus_schedule.csv`로 저장
   (`first`, `last`는 기점 기준 `HH:MM`, `headway_min`은 분).

정류장 목록이 바뀌면:

```bash
python -m src.bus convert 서울시버스노선별정류소정보.xlsx --night
```

숭실대입구역 바로 앞(24m)에 서는 N버스는 **N64**입니다.


## 한계

- 승하차 인원은 **역 혼잡도**이며 열차 칸 내부 혼잡도와는 다를 수 있습니다.
- 일 단위 데이터는 2025년까지, 월 단위는 2026년 10월까지입니다. 화면 맨 아래에 데이터 기간이 표시됩니다.
