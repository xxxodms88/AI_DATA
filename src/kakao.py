"""카카오모빌리티 길찾기 API — 택시 구간의 실제 도로 거리·소요 시간 (막차 화면)

키: 카카오디벨로퍼스 → 앱 → 플랫폼 키 → REST API 키
    .streamlit/secrets.toml 의 KAKAO_REST_KEY (또는 환경변수 KAKAO_REST_KEY)
API: https://apis-navi.kakaomobility.com/v1/directions            (지금 출발)
     https://apis-navi.kakaomobility.com/v1/future/directions     (정한 시각에 출발, departure_time=YYYYMMDDHHMM)
응답의 summary.distance(m), summary.duration(초), summary.fare.taxi(원)를 쓴다.
키가 없거나 호출이 실패하면 None을 돌려주고, 화면은 직선거리 추정으로 계산한다.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

HOST = "https://apis-navi.kakaomobility.com"
_CACHE: dict = {}
last_error: str | None = None   # 마지막 실패 이유 (화면 안내용, 키는 담지 않음)


def api_key() -> str | None:
    key = os.environ.get("KAKAO_REST_KEY", "").strip()
    if not key:
        try:
            import streamlit as st
            key = str(st.secrets.get("KAKAO_REST_KEY", "")).strip()
        except Exception:  # noqa: BLE001 — secrets.toml이 없을 때
            key = ""
    return key or None


def departure_for(board_minute: float, now: datetime) -> datetime:
    """시각표 분(자정 넘으면 1440+)을 '지금 이후 가장 가까운 그 시각'으로."""
    m = int(round(board_minute)) % 1440
    when = now.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0)
    if when < now - timedelta(minutes=5):
        when += timedelta(days=1)
    return when


def route(origin: tuple[float, float], dest: tuple[float, float], key: str, when: datetime | None = None,
          now: datetime | None = None, opener=None, timeout: float = 6) -> dict | None:
    """(위도, 경도) → (위도, 경도) 자동차 길찾기. {km, min, kakao_fare, source} 또는 None."""
    o = (round(origin[0], 4), round(origin[1], 4))
    d = (round(dest[0], 4), round(dest[1], 4))
    future = when is not None and now is not None and when - now > timedelta(minutes=10)
    ck = (o, d, when.strftime("%Y%m%d%H") + str(when.minute // 10) if future else "now")
    if _CACHE.get(ck) is not None:
        return _CACHE[ck]
    params = {"origin": f"{o[1]},{o[0]}", "destination": f"{d[1]},{d[0]}", "summary": "true"}
    path = "/v1/directions"
    if future:
        path = "/v1/future/directions"
        params["departure_time"] = when.strftime("%Y%m%d%H%M")
    opener = opener or (lambda req: urllib.request.urlopen(req, timeout=timeout).read())
    out = None
    for p in ([path, "/v1/directions"] if future else [path]):   # 미래 길찾기가 안 되면 지금 기준으로
        q = dict(params)
        if p == "/v1/directions":
            q.pop("departure_time", None)
        # 좌표의 쉼표는 그대로 보낸다 (%2C로 바꾸면 카카오가 좌표를 못 읽는다)
        req = urllib.request.Request(f"{HOST}{p}?{urllib.parse.urlencode(q, safe=',')}",
                                     headers={"Authorization": f"KakaoAK {key}"})
        try:
            r = json.loads(opener(req))["routes"][0]
        except urllib.error.HTTPError as e:
            _fail(f"HTTP {e.code} {_body(e)}")
            continue
        except Exception as e:  # noqa: BLE001 — 네트워크·형식 오류는 '추정'으로
            _fail(type(e).__name__)
            continue
        if r.get("result_code") != 0:
            _fail(f"길찾기 결과 {r.get('result_code')} {r.get('result_msg', '')}")
            continue
        s = r["summary"]
        ref = when if p != "/v1/directions" else (now or datetime.now())
        out = {"km": s["distance"] / 1000, "min": s["duration"] / 60,
               "kakao_fare": int((s.get("fare") or {}).get("taxi") or 0) or None,
               "ref_minute": _service_minute(ref),     # 카카오 예상 요금이 몇 시 기준인지
               "source": "카카오 (출발 시각 기준)" if p != "/v1/directions" else "카카오 (지금 교통 기준)"}
        break
    if out is not None:          # 성공만 저장 (실패는 다음에 다시 시도)
        _CACHE[ck] = out
    return out


def _service_minute(t: datetime) -> float:
    m = t.hour * 60 + t.minute
    return m + 1440 if m < 240 else m


def _fail(msg: str):
    global last_error
    last_error = msg[:160]


def _body(e) -> str:
    try:
        d = json.loads(e.read().decode("utf-8"))
        return str(d.get("msg") or d.get("message") or d.get("code") or "")[:120]
    except Exception:  # noqa: BLE001
        return ""
