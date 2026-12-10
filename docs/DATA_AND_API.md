# 직접 받아야 하는 데이터 파일과 API 키

앱은 아래 파일이 없으면 샘플(가짜) 데이터로 돌아갑니다. 발표·배포 전에 **필수** 항목은 꼭 받아 주세요.

> 2026-12-02 기준: 승하차 데이터(2025 일별, 2025.01~2026.10 월별), 학사일정, 지하철 시간표·역 좌표·열차 혼잡도·환승 소요시간은 저장소에 반영되어 있습니다. 심야버스 첫차·막차·배차간격(B-2)도 2026-12-03에 API로 받아 반영했습니다. 빠른하차정보(B-6)도 2026-12-10에 받아 '앉아 갈 칸 찾기'에 반영했습니다. 남은 것은 요금 확인과 실시간 지하철 키(B-5)입니다.
> 매월 5일 이후 월별 파일을 다시 받아 `python -m src.monthly`를 돌리면 최근 달이 갱신됩니다.
> 월별 원본에는 같은 달·역이 두 번 들어간 행(예: 2026-03, 2026-07)이 있어서, 변환할 때 자동으로 한 줄만 남깁니다.

## A. 다운로드만 하면 되는 파일 (키 필요 없음)

| # | 필수 | 이름 (사이트에서 이 이름으로 검색) | 어디서 | 앱에서 쓰는 곳 | 저장 위치 |
|---|------|------------------------------------|--------|----------------|-----------|
| 1 | ✅ 반영됨 | 서울교통공사_역별 일별 시간대별 승하차인원 정보 (2025년 1~12월, 2026-10-30 등록) | 공공데이터포털 data.go.kr/data/15048032 (로그인 없이 다운로드) | 요일·시간대·학기 분석, 추천 | `data/raw/`에 넣고 `python -m src.preprocess data/raw` → `data/processed/subway_clean.csv` |
| 2 | ✅ 반영됨 | 서울시 지하철 호선별 역별 시간대별 승하차 인원 정보 (월별, 매월 5일에 지난달 추가) | 서울 열린데이터광장 OA-12252 → 내려받기(CSV) | 2025 vs 2026 비교, 첫 화면의 "최근 달" 한 줄 | `python -m src.monthly 받은파일.csv --since 202501` → `data/processed/subway_monthly.csv` |
| 3 | 선택 | 서울교통공사 일평균 승하차 순위 | 공공데이터포털 | 역 유형 분석 참고 (팀원 3) | 참고용 |
| 4 | ✅ 반영됨 | 서울교통공사_1_8호선 역사 좌표(위경도) 정보 | 공공데이터포털 data.go.kr/data/15099316 | 역 위치 (길찾기·막차 택시비) | `python -m src.timetable`이 `data/transit/stations.csv`로 변환 |
| 5 | ✅ 반영됨 | 서울교통공사_서울 도시철도 열차운행시각표 (2026-09-01 기준) | 공공데이터포털 data.go.kr/data/15098251 | 역에서 역까지·막차 택시비: 하루 전체 열차 (평일·토·일) | `python -m src.timetable 시각표.csv 좌표.csv` → `data/transit/timetable_*.csv.gz` |
| 8 | ✅ 반영됨 | 서울교통공사_지하철혼잡도정보 (30분 단위, 역·방향별 열차 혼잡도 %) | 공공데이터포털 data.go.kr/data/15071311 | 역에서 역까지: 탈 때·갈아탈 때 열차 혼잡도 | `--congestion 혼잡도.csv` → `data/transit/congestion.csv` |
| 9 | ✅ 반영됨 | 서울교통공사_환승역거리 소요시간 정보 | 공공데이터포털 data.go.kr/data/15044419 | 환승역별 걷는 거리·시간 | `--transfers 환승.csv` → `data/transit/transfer_times.csv` |
| 10 | ✅ 반영됨 | 열차이용정보표준데이터 운행정보(전체 기관) → `전체_도시철도운행정보_20260630.xlsx` | 철도데이터포털 data.kric.go.kr (파일데이터, 로그인 없이 다운로드) | 신분당선 시각표 (평일·토·휴일) | `python -m src.kric 파일.xlsx --line 신분당선 --coords 역위치.csv` |
| 11 | ✅ 반영됨 | 국가철도공단_신분당선_역위치 | 공공데이터포털 data.go.kr/data/15041337 | 신분당선 16개 역 좌표 | 위 명령의 `--coords` |
| 6 | ✅ 반영됨 | 서울시 버스 노선 정보 조회 → `서울시버스노선별정류소정보(20261102).xlsx` | 서울 열린데이터광장 OA-1095 | 심야버스 18개 노선 정류장·좌표 | `python -m src.bus convert 파일.xlsx --night` → `data/transit/bus_routes.csv` |
| 7 | ✅ 반영됨 | 숭실대 학사일정 (2025·2026 개강·종강일) | ssu.ac.kr 학사일정 | 학기/방학 구분 | `src/config.py`의 `SEMESTERS` |

## B. 키(인증키)를 발급받아야 하는 API

| # | 필수 | API | 발급처 | 무엇에 쓰나 | 넣는 곳 |
|---|------|-----|--------|-------------|---------|
| 1 | 필요 없음 | 지하철 열차 시간표 API (OA-101, OA-109) | - | 파일(A-5)로 대신함 | - |
| 2 | **남은 일** | 서울특별시_노선정보조회 서비스 (data.go.kr 15000193, `getRouteInfo`) | 공공데이터포털 일반 인증키 (활용신청) | N버스 첫차·막차·배차간격 → `bus_schedule.csv` | 내 컴퓨터의 `.streamlit/secrets.toml`에 `DATA_GO_KR_SERVICE_KEY = "키"` → `python -m src.bus schedule` → 만들어진 `bus_schedule.csv`만 커밋 |
| 3 | 선택 | 카카오 로컬 API (주소 → 좌표) | Kakao Developers 앱의 REST API 키 | 목적지를 주소로 입력 | `.streamlit/secrets.toml` |
| 4 | ✅ 연결됨 | 카카오모빌리티 길찾기 API (`/v1/future/directions`, `/v1/directions`) | 카카오디벨로퍼스 → 앱 → 플랫폼 키 → REST API 키 (호출 허용 IP는 비워 둠) | 막차 화면 택시 구간의 실제 도로 거리·소요 시간, 카카오 예상 요금(참고) | `.streamlit/secrets.toml`의 `KAKAO_REST_KEY` (배포 앱은 Secrets) |
| 5 | 선택(권장) | 서울시 지하철 실시간 열차 위치정보 (열린데이터광장 OA-12601) | 서울 열린데이터광장 인증키 신청 → **실시간 지하철** 키 | 역 실시간: 열차 위치·지연 | `.streamlit/secrets.toml`의 `SEOUL_SUBWAY_KEY` (없으면 체험 키, 노선당 5대) |
| 6 | ✅ 반영됨 | 서울교통공사_빠른하차정보 (data.go.kr 15143840) + 국토교통부_철도역 빠른 환승 정보 (15151816, 파일) | 공공데이터포털 일반 인증키 (활용신청, 자동승인) | 앉아 갈 칸 찾기 | `python -m src.fastexit fetch` / `build` → `data/transit/fast_doors.csv` |

\* 2번은 키 대신 손으로 채워도 됩니다. N버스 첫차·막차·배차는 서울버스 앱에서 확인해 CSV에 직접 적으면 됩니다. 노선이 몇 개 안 되면 그 편이 빠릅니다.

## C. 계정

| 무엇 | 왜 |
|------|-----|
| GitHub 계정 | 코드 공유 (이미 있음) |
| Streamlit Community Cloud (share.streamlit.io, GitHub로 로그인) | 앱 배포 → 휴대폰에서 링크로 열기 |

## 키 보관 규칙

- 키는 **절대 GitHub에 올리지 마세요.** `.streamlit/secrets.toml`에 넣고, 이 파일은 `.gitignore`에 들어 있어야 합니다.
- 배포할 때는 Streamlit Cloud 앱 설정의 **Secrets** 칸에 같은 내용을 붙여 넣습니다.

```toml
# .streamlit/secrets.toml  (커밋 금지)
KAKAO_REST_API_KEY = "..."
SEOUL_OPEN_API_KEY = "..."
DATA_GO_KR_SERVICE_KEY = "..."
```
