"""앉아 갈 칸 찾기: 어느 칸에 서 있으면 중간역에서 앞사람이 내려 앉을 기회가 많은지 (칸끼리 비교한 추정)

설계: docs/superpowers/specs/2026-12-02-seat-chance-design.md
- 사람은 쓸 계단·환승 통로 바로 앞 칸으로 타고 내린다고 본다 (빠른하차·빠른환승 정보, data/transit/fast_doors.csv).
- 역마다 하차 인원(data/transit/station_hourly.csv, 하루 평균)을 그 시간 열차 수로 나눠 열차 1대분으로 만든다.
- 그중 앉아 있던 사람 몫(혼잡도 34% = 좌석이 다 찬 상태)이 내리면 그 칸에 서 있던 사람이 앉을 기회를 얻는다.
- 일찍 빌수록 오래 앉으므로 남은 탑승 시간으로 가중한다.
결과는 '확률'이 아니라 칸끼리 비교한 높음/보통/낮음이다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.fastexit import CARS
from src.transit import TRANSIT_DIR, Network

ALPHA = 0.4            # 아무 칸에나 타고 내리는 사람 비율
TRANSFER_SHARE = 0.4   # 환승역에서 내린 사람 중 갈아타는 사람 비율 (시작값)
SEATED_PCT = 34.0      # 혼잡도 34% = 좌석이 다 찬 상태
CAR_CAPACITY = 160     # 칸 정원
KIND_WEIGHT = {"계단": 1.0, "에스컬레이터": 1.0, "엘리베이터": 0.3}


def _spread(n: int, car: int) -> np.ndarray:
    """문 앞 칸에 1, 바로 옆 칸에 0.5 (사람이 조금 퍼진다)."""
    v = np.zeros(n)
    for c, w in ((car - 1, 1.0), (car - 2, 0.5), (car, 0.5)):
        if 0 <= c < n:
            v[c] += w
    return v / v.sum()


@dataclass
class CarSeat:
    net: Network
    doors: pd.DataFrame | None = None
    hourly: pd.DataFrame | None = None
    _doors: dict = field(init=False, default_factory=dict)
    _alight: dict = field(init=False, default_factory=dict)
    _trains: dict = field(init=False, default_factory=dict)

    def __post_init__(self):
        if self.doors is None and (TRANSIT_DIR / "fast_doors.csv").exists():
            self.doors = pd.read_csv(TRANSIT_DIR / "fast_doors.csv")
        if self.hourly is None and (TRANSIT_DIR / "station_hourly.csv").exists():
            self.hourly = pd.read_csv(TRANSIT_DIR / "station_hourly.csv")
        if self.doors is not None:
            for r in self.doors.itertuples():
                self._doors.setdefault((r.line, r.station, r.toward), []).append(
                    (r.kind, "" if pd.isna(r.target) else str(r.target), int(r.car), int(r.door)))
        if self.hourly is not None:
            self._alight = {(r.line, r.station, int(r.hour)): float(r.alight) for r in self.hourly.itertuples()}
        for stops in self.net.trip_stops.values():
            for n, t in stops:
                k = (n[0], self.net.names[n], int(t // 60) % 24)
                self._trains[k] = self._trains.get(k, 0) + 1

    def __bool__(self):
        return bool(self._doors) and bool(self._alight)

    # -------------------------------------------------------------- 칸별 하차 비율
    def weights(self, line: str, station: str, toward: str) -> np.ndarray:
        n = CARS.get(line, 8)
        rows = self._doors.get((line, station, toward), [])
        uniform = np.full(n, 1 / n)
        exits = [(KIND_WEIGHT.get(k, 1.0), c) for k, _, c, _ in rows if k != "환승" and c <= n]
        xfers = [c for k, _, c, _ in rows if k == "환승" and c <= n]
        if not exits and not xfers:
            return uniform
        tf = TRANSFER_SHARE if xfers else 0.0
        w = ALPHA * uniform
        if exits:
            tot = sum(x for x, _ in exits)
            for x, c in exits:
                w = w + (1 - ALPHA) * (1 - tf) * x / tot * _spread(n, c)
        else:
            w = w + (1 - ALPHA) * (1 - tf) * uniform
        for c in xfers:
            w = w + (1 - ALPHA) * tf / len(xfers) * _spread(n, c)
        return w / w.sum()

    def door_at(self, line: str, station: str, toward: str, car: int, prefer: str | None = None):
        """그 칸에서 내릴 역의 계단(또는 prefer 노선 환승)과 가장 가까운 문 번호."""
        rows = self._doors.get((line, station, toward), [])
        for k, tgt, c, d in rows:
            if c == car and (prefer is None or (k == "환승" and tgt == prefer)):
                return d
        return None

    # -------------------------------------------------------------- 탑승 구간 하나
    def plan(self, leg: dict, next_line: str | None = None) -> dict | None:
        """leg: journey._leg_details 의 탑승 구간 (path, line, after 포함)."""
        line, path = leg["line"], leg["path"]
        n = CARS.get(line)
        if n is None or len(path) < 2:
            return None
        names = [p[0] for p in path]
        t_board, t_end = path[0][1], path[-1][1]
        span = max(t_end - t_board, 1e-6)
        board_pct = path[0][2]
        score = np.zeros(n)
        contrib = np.zeros((n, len(path)))
        known = False
        for k in range(1, len(path) - 1):
            name, t, _ = path[k]
            pct = path[k - 1][2]  # 그 역에 들어올 때의 혼잡도 = 앞 역을 떠날 때
            if pct is None:
                continue
            hour = int(t // 60) % 24
            alight = self._alight.get((line, name, hour))
            trains = self._trains.get((line, name, hour), 0)
            if alight is None or trains == 0:
                continue
            known = True
            off = alight / trains                                  # 열차 1대에서 내리는 사람
            seated = min(1.0, SEATED_PCT / max(pct, 1e-6))
            standing = max(1.0, (pct - SEATED_PCT) / 100 * CAR_CAPACITY)
            w = self.weights(line, name, names[k + 1])
            chance = np.minimum(1.0, off * w * seated / standing)
            gain = chance * (t_end - t) / span                       # 일찍 앉을수록 이득
            score += gain
            contrib[:, k] = gain
        exit_car = self._exit_car(line, names[-1], leg.get("after"), next_line)
        out = {"cars": n, "exit": exit_car, "board_seat": board_pct is not None and board_pct <= SEATED_PCT,
               "board_pct": board_pct, "levels": None, "best": None, "reason": [], "stops_until": None}
        if not known or score.max() <= 0:
            return out
        best = int(score.argmax())
        lo, hi = score.min(), score.max()
        if hi / max(lo, 1e-9) < 1.3:
            out["levels"] = ["보통"] * n
            out["similar"] = True
            return out
        ratio = score / hi
        out["levels"] = ["높음" if r >= 0.75 else "보통" if r >= 0.45 else "낮음" for r in ratio]
        top = sorted(range(1, len(path) - 1), key=lambda k: -contrib[best, k])[:2]
        out["reason"] = [names[k] for k in sorted(top) if contrib[best, k] > 0]
        cum, until = 0.0, None          # 그 칸 기회의 절반이 모이는 역까지 몇 정거장
        for k in range(1, len(path) - 1):
            cum += contrib[best, k]
            if cum >= 0.5 * score[best]:
                until = k
                break
        out["stops_until"] = until
        door = None
        for k in top:
            door = self.door_at(line, names[k], names[k + 1], best + 1)
            if door:
                break
        out["best"] = {"car": best + 1, "door": door}
        return out

    def _exit_car(self, line, station, after, next_line):
        if not after:
            return None
        rows = self._doors.get((line, station, after), [])
        if next_line:
            for k, tgt, c, d in rows:
                if k == "환승" and tgt == next_line:
                    return {"car": c, "door": d, "what": f"{next_line} 갈아타기"}
        for want in ("에스컬레이터", "계단"):
            for k, _, c, d in rows:
                if k == want:
                    return {"car": c, "door": d, "what": f"{want}"}
        return None
