"""길드전 전투 기록 자동 캡처 (맥 + 블루스택). Windows용 GuildCapture.exe와 같은 방식.

사용: Sena_Bot 폴더에서  git pull && python3 tools/gw_capture.py
  - 처음 한 번은 필요한 부품(numpy, pillow, pyobjc)을 ~/.sena_capture 에 자동 설치합니다.
  - 맥 권한: 시스템 설정 > 개인정보 보호 및 보안 > '화면 기록'과 '손쉬운 사용'에 터미널을 켜 주세요.
  - 블루스택에서 길드전 '전투 기록' 목록을 열어 둔 채 실행 → 안내에 따라 블루스택 창을 한 번 클릭.
  - 멈추기: 마우스를 움직이면 즉시 멈춥니다. 다시 실행하면 저장된 사진을 대조하고 빠진 것부터 이어갑니다.
  - 결과: data/길드전/{N라운드 공격|방어}/001_공격승리.png ... (사이트 '이미지·영상으로 입력'에 폴더째 올리면 됨)
  - 점검: python3 tools/gw_capture.py --check 화면.png  (사진 한 장으로 인식 결과만 확인)
"""
from __future__ import annotations

import argparse
import base64
import glob
import math
import os
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

VENV = Path.home() / ".sena_capture"
NEEDS = ["numpy", "pillow", "pyobjc-framework-Quartz"]


def bootstrap() -> None:
    """필요한 부품이 없으면 전용 가상환경에 설치하고 그 파이썬으로 다시 실행한다."""
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
        if sys.platform == "darwin":
            import Quartz  # noqa: F401
        return
    except ImportError:
        pass
    py = VENV / "bin" / "python3"
    if py.exists() and Path(sys.executable).resolve() == py.resolve():
        sys.exit("부품 설치에 실패했습니다. 터미널에 나온 오류를 알려 주세요.")
    if not py.exists():
        print("처음 실행: 필요한 부품을 설치합니다 (1~2분)...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "-q", *NEEDS], check=True)
    os.execv(str(py), [str(py), os.path.abspath(__file__), *sys.argv[1:]])


if __name__ == "__main__":
    bootstrap()

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

BW, BH = 2560, 1400          # exe 기준 화면 크기
ROW_GAP = 187.45             # 목록 행 간격
TAB_Y = (278, 380, 482, 584)  # 공격 기록 / 방어 기록 / 이전 라운드 공격 / 이전 라운드 방어
TAB_X = 530
MODES = (("공격", 0, "현재 라운드 공격"), ("방어", 1, "현재 라운드 방어"),
         ("공격", 2, "이전 라운드 공격"), ("방어", 3, "이전 라운드 방어"))
# exe 내장 견본(제목 215×77, 체크박스 55×55 영역을 4px 간격으로 뽑은 RGB)
TPL = np.frombuffer(zlib.decompress(base64.b64decode(
    "eNrtVutLFFEUn51dd3bcWqOiQKOi3HErX2m1rom9rLTV1LWi+iSV+Lb6H6IiKhRtpehLRH2J+ty7IOiTUFBYUWhq7nOeu+s7o9/sXQZJC7cHRDn8GO7ce+65v3N+51xGEnnpd0CWBMHX39l6NnudNcOWfuNmRyjiESVF+k3+fx2CIChC4FXX8/KdBZXF2169eCbxYVEW/h6GgCKIctB71X3u9rV23jcoCuG/ih5BWA72vn/J978bUiC7LIn+P6gaHwgGfKIQDIdkPugP+L04sq31Ykd72+TncYwx7/MOYhBLoCIJKp8AtA7xaj6DAU8oHISB1/NJkcW+jz2fBvqwi9hv21q4e1cRQamzBBgdGdK8zbLyGaMhkWUMeh2Az6FISEdRa2xcJKzgUNZkxKeepmidCkpHhSMiGCJ1oqo4b2aMmMTe6CIFbgkGOskyj/g/dPDArp07KsrLgL1lTvhBNn4ik18mJ65c7qQoyu/39vR80Ot1aVwq2IYUCayqKl2le5wVe8v3uaqczhKkXd0liKLmQQBnPjcnGwyxBW/sIkvUlIeEIAR5WZTiZQh9sdfhsLvdHaAHb4QhVMNZLGPClJlNTDSxGMzoAdphadHCBcSVxtBoNCYnJ9dGnz3FJQZaX+YsHRsZjYveu7fd8Ll0yWIQMxjoSCSEwYrly/w+D1Yt8816HZGXgn+8oT7Ik1VgZDiCin1w/64xQQ+JERRhCBsUZFdXV0pKisViYVk2Mz3j4vkLiiRPjI3Pnh5aAyXU6e6AdmJUlOvXrzFMwupVK9FBJL2PHz66f/fe08dPAj61lcANS1CTeBjo//im+zVYuS+1Dw+pNw9hiHqDZ4Zh4JOmaZPJRMIk8carcsFmx5nTp8gYnnXRHEI4FDYQ80zH3oBncEDrx4z0tZjZv89FItIYxnpfFrVYkFLkv7+vV5uZPeDz6JFqMkaKcL0gV2Ojw9HLTr1w0O/mRBM8k5mpNwZORPvH2mcaQy0oLVgcBP/xMsT9cLyliZyOHIIJPhEvWcWdA4ZqG06h8QOgIGfUEQ6h+8kTLUhsvAwRMq5EoiYhAyAzZBXVhckFSfNJmc2m9Xp7PkyfR+DzzOyd27c0z3OYwxz+PeSsz9q4IZsgz55rz835BvmbNgKOvA2wrDlWvaUw374pByjIs3+DwnzHAVdlSXERLLMy062pq/CbocLKzYgTxxthuda2hku1khmOs80ErqW5nlha8aRxwPceXNf/rWVLc2NclkXbd9g46GO1rk7Fezog4uFD+2FZ5aqoq61pbmrAxubGphiaGggaG+oa6mtRIV8BhieLPg=="
)), np.uint8).astype(np.int16)
TPL_RECTS = ((1170, 120, 215, 77), (1775, 129, 55, 55))


class Stop(Exception):
    """사용자가 멈췄거나 계속할 수 없는 상황."""


class LostFocus(Exception):
    """블루스택이 아닌 다른 창이 앞에 왔다."""


def need(ok: bool, why: str) -> None:
    if not ok:
        raise Stop(why)


# ───────────────────────── 화면 인식 (exe Vision/Layout 포팅) ─────────────────────────

def paper(a: np.ndarray) -> np.ndarray:
    r, g, b = a[..., 0].astype(int), a[..., 1].astype(int), a[..., 2].astype(int)
    return (r > 222) & (g > 222) & (b > 222) & (np.abs(r - b) < 16)


@dataclass
class Layout:
    sx: float
    sy: float
    ox: float
    oy: float

    def map(self, x: float, y: float) -> Tuple[float, float]:
        return self.ox + (x + 0.5) * self.sx - 0.5, self.oy + (y + 0.5) * self.sy - 0.5

    def normalize(self, img: Image.Image) -> np.ndarray:
        box = (self.ox, self.oy, self.ox + BW * self.sx, self.oy + BH * self.sy)
        out = img.transform((BW, BH), Image.EXTENT, box, resample=Image.BILINEAR)
        return np.asarray(out, dtype=np.int16)

    def distance(self, o: "Layout") -> float:
        d = 0.0
        for px, py in ((349, 100), (2211, 1234)):
            d = max(d, abs(self.ox - o.ox + px * (self.sx - o.sx)), abs(self.oy - o.oy + py * (self.sy - o.sy)))
        return d

    def __str__(self) -> str:
        return f"가로 {self.sx:.1%}, 세로 {self.sy:.1%}"


def longest_run(col: np.ndarray) -> Tuple[int, int]:
    """True가 가장 길게 이어진 구간의 (길이, 시작)."""
    padded = np.concatenate(([False], col, [False])).astype(np.int8)
    d = np.diff(padded)
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    if len(starts) == 0:
        return 0, 0
    lens = ends - starts
    k = int(np.argmax(lens))
    return int(lens[k]), int(starts[k])


def measure(a: np.ndarray) -> Optional[Layout]:
    h, w, _ = a.shape
    P = paper(a)
    n, i, top = 0, 0, 0
    for x in range(w - 1, w // 2 - 1, -max(1, w // 700)):
        ln, st = longest_run(P[:, x])
        if ln > n:
            n, i, top = ln, x, st
    if n < 100:
        return None
    mid = top + n // 2
    while i + 1 < w and P[mid, i + 1]:
        i += 1
    best7, left = 0, i
    for y in range(top + int(n * 0.083), top + int(n * 0.097) + 1):
        x = i
        while x >= 0 and P[y, x]:
            x -= 1
        if i - x > best7:
            best7, left = i - x, x + 1
    if best7 < 200:
        return None
    sx, sy = best7 / 1862.0, n / 1134.0
    return Layout(sx, sy, left - 349 * sx, top - 100 * sy)


def template_ok(b: np.ndarray) -> bool:
    """전투 기록 제목과 오른쪽 위 체크박스가 견본과 같은지 (exe MatchesTab의 탭 외 부분)."""
    n = 0
    for (L, T, W, H) in TPL_RECTS:
        ys, xs = np.arange(T, T + H, 4), np.arange(L, L + W, 4)
        cnt = len(ys) * len(xs)
        c = TPL[n:n + cnt * 3].reshape(len(ys), len(xs), 3)
        n += cnt * 3
        gap = np.abs(b[np.ix_(ys, xs)] - c).sum(-1)
        bad = gap > 105
        near = np.zeros_like(bad)
        for dy in (-2, 0, 2):
            for dx in (-2, 0, 2):
                near |= np.abs(b[np.ix_(ys + dy, xs + dx)] - c).sum(-1) <= 105
        hard = bad & ~near
        if bad.sum() > cnt * 0.3 or hard.sum() > cnt * 0.105:
            return False
    return True


def selected_tab(b: np.ndarray) -> int:
    """왼쪽 탭 4개 중 밝게 선택된 탭 번호. 판단 불가면 -1."""
    v = [float(b[c - 30:c + 30, 390:450].mean()) for c in TAB_Y]
    k = int(np.argmax(v))
    if v[k] > 120 and all(x < 100 for i, x in enumerate(v) if i != k):
        return k
    return -1


def read_result(b: np.ndarray, y: int) -> str:
    p = b[y + 2:y + 44:2, 1255:1408:2]
    r, g, bb = p[..., 0], p[..., 1], p[..., 2]
    win = int(((r > 204) & (g > 167) & (r - bb > 50) & (g - bb > 21)).sum())
    blue = (bb > 151) & (bb >= r - 1) & (bb - g > 10)
    nb = int(blue.sum())
    cols = np.where(blue.any(0))[0]
    span = int((cols.max() - cols.min()) * 2) if len(cols) else 0
    if win > 85:
        return "승리"
    if win < 35 and 90 < nb < 650 and span >= 92:
        return "패배"
    return "확인필요"


@dataclass
class Row:
    y: int
    result: str
    strip: np.ndarray
    _ink: Optional[List[np.ndarray]] = field(default=None, repr=False)

    def ink(self) -> List[np.ndarray]:
        if self._ink is None:
            out = []
            for x0, y0 in ((916 - 764, 61), (1503 - 764, 84)):
                out.append((self.strip[y0:y0 + 58, x0:x0 + 242].astype(int).sum(-1) < 414).ravel())
            self._ink = out
        return self._ink


def side_diff(a: np.ndarray, b: np.ndarray) -> float:
    best = 1.0
    A = a[968:13068]
    for i in range(-4, 5):
        B = b[968 + i * 242:13068 + i * 242]
        tot = int(A.sum() + B.sum())
        if tot > 35:
            best = min(best, int((A != B).sum()) / tot)
    return best


def diff(a: Row, b: Row) -> float:
    if a.result != b.result and "확인필요" not in (a.result, b.result):
        return 1.0
    ia, ib = a.ink(), b.ink()
    return max(side_diff(ia[0], ib[0]), side_diff(ia[1], ib[1]))


def rows(b: np.ndarray) -> List[Row]:
    ys: List[int] = []
    for x in (1989, 1993, 1997, 2033, 2037, 2041):
        dark = b[228:1230, x].sum(-1) < 314
        s = e = -1
        for j in range(228, 1230):
            if j < 1223 and dark[j - 228]:
                if s < 0:
                    s = j
                e = j
            elif s >= 0 and j - e > 5:
                if 52 <= e - s <= 89:
                    ys.append((s + e + 1) // 2)
                s = -1
    ys.sort()
    out: List[Row] = []
    i = 0
    while i < len(ys):
        k = i + 1
        while k < len(ys) and ys[k] - ys[i] <= 7:
            k += 1
        c, cnt = ys[(i + k) // 2], k - i
        i = k
        if cnt < 2 or c < 286 or c > 1125:
            continue
        if sum(int(b[c, x, 0] > 142) for x in (1962, 2065, 2013)) >= 2:
            out.append(Row(c, read_result(b, c), b[c - 68:c + 112, 764:2138].astype(np.uint8).copy()))
    return out


def rows_ok(rs: List[Row], lo: int = 3, hi: int = 99) -> bool:
    return (lo <= len(rs) <= hi and all(r.result != "확인필요" for r in rs)
            and all(abs(rs[i + 1].y - rs[i].y - ROW_GAP) < 6 for i in range(len(rs) - 1)))


def thumb(b: np.ndarray, y: int) -> bool:
    return int((b[y, 2150:2155, 0] > 218).sum()) >= 2


def _hsl(p: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    mx, mn = p.max(-1).astype(float), p.min(-1).astype(float)
    light = (mx + mn) / 510.0
    with np.errstate(divide="ignore", invalid="ignore"):
        sat = np.where(mx == mn, 0.0, np.where(light <= 0.5, (mx - mn) / (mx + mn), (mx - mn) / (510.0 - mx - mn)))
    return light, sat


def find_panel(b: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    """리플레이 편성 창 위치 (x, y, w, h). exe Find 포팅."""
    def near(v: int, tol: int) -> np.ndarray:
        return (np.abs(b - v) < tol).all(-1)
    n14, n15, n16 = near(205, 14), near(205, 15), near(205, 16)
    g13, g15 = near(238, 13), near(238, 15)
    I = np.arange(120, 900)
    xs = [960, 1040, 1090, 1420, 1560, 1690]
    hit = (n14[np.ix_(I + 212, xs)] & n15[np.ix_(I + 3, xs)] & n16[np.ix_(I + 424, xs)]).sum(1)
    K = np.arange(610, 665)
    best, by, bx = 0, 0, 0
    for i in I[hit >= 5]:
        s = np.zeros(len(K), int)
        for d in (65, 93, 135, 155, 275, 310, 340, 363):
            s += n14[i + d, K + 5] + n14[i + d, K + 1280] + g13[i + d, K - 6] + g13[i + d, K + 1292]
        for dx in (330, 385, 415, 435):
            for d in (-5, 19, 188, 233, 396, 433):
                s += g15[i + d, K + dx]
            for d in (1, 7, 211, 217, 420, 426):
                s += n16[i + d, K + dx]
        k = int(np.argmax(s))
        if s[k] > best:
            best, by, bx = int(s[k]), int(i), int(K[k])
    if best < 66:
        return None
    for off in (0, 209):
        yy = np.arange(by + off + 30, by + off + 188, 6)
        light, _ = _hsl(b[np.ix_(yy, np.arange(bx + 41, bx + 175, 6))])
        _, sat = _hsl(b[np.ix_(yy, np.arange(bx + 475, bx + 1030, 6))])
        if (light < 0.65).sum() < 38 or (sat > 0.29).sum() < 65:
            return None
    return bx - 10, by - 9, 1306, 447


def detect(img: Image.Image) -> Layout:
    """전투 기록 목록이 보이는 배율·위치를 찾는다 (exe Layout.Detect)."""
    a = np.asarray(img)
    w, h = img.size
    sx0, sy0 = w / 2560.0, h / 1377.0
    cands: List[Layout] = [Layout(sx0, sy0, 0.0, -23.0 * sy0)]
    for s in (min(sx0, sy0), max(sx0, sy0), w / 2560.0, h / 1440.0, w / 2448.0):
        cands.append(Layout(s, s, w / 2.0 - 1280.0 * s, h / 2.0 - 711.5 * s))
    m = measure(a)
    if m is not None:
        cands.sort(key=lambda p: p.distance(m))
        j = 0
        while j < len(cands) and cands[j].distance(m) <= 1.05:
            j += 1
        cands.insert(j, m)
    for L in cands:
        x0, y0 = L.map(360, 105)
        x1, y1 = L.map(2200, 1230)
        if not (0 <= x0 < w and 0 <= y0 < h and 0 <= x1 < w and 0 <= y1 < h):
            continue
        b = L.normalize(img)
        if template_ok(b) and selected_tab(b) >= 0 and rows_ok(rows(b), 3, 5):
            return L
    raise Stop("전투 기록 창을 찾지 못했습니다. 공격 또는 방어 목록을 열고 블루스택 창을 가리지 않게 해 주세요.")


# ───────────────────────── 맥 입력·캡처 ─────────────────────────

class Mac:
    def __init__(self) -> None:
        import Quartz  # noqa: WPS433
        self.Q = Quartz
        self.wid = 0
        self.pid = 0
        self.bounds: Tuple[float, float, float, float] = (0, 0, 0, 0)
        self.last: Optional[Tuple[float, float]] = None
        self.tmp = Path(tempfile.mkdtemp(prefix="sena_cap_"))

    # 창 ---------------------------------------------------------------
    def windows(self, onscreen: bool = True) -> list:
        Q = self.Q
        opt = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements if onscreen else Q.kCGWindowListOptionAll
        return list(Q.CGWindowListCopyWindowInfo(opt, Q.kCGNullWindowID) or [])

    def find_game(self) -> None:
        best = None
        for w in self.windows():
            if "bluestacks" not in str(w.get("kCGWindowOwnerName", "")).lower() or w.get("kCGWindowLayer", 1) != 0:
                continue
            bd = w["kCGWindowBounds"]
            area = float(bd["Width"]) * float(bd["Height"])
            if best is None or area > best[0]:
                best = (area, w)
        need(best is not None, "블루스택 창을 찾지 못했습니다. 블루스택을 켜고 길드전 전투 기록을 열어 주세요.")
        w = best[1]
        bd = w["kCGWindowBounds"]
        self.wid, self.pid = int(w["kCGWindowNumber"]), int(w["kCGWindowOwnerPID"])
        self.bounds = (float(bd["X"]), float(bd["Y"]), float(bd["Width"]), float(bd["Height"]))

    def front_pid(self) -> int:
        for w in self.windows():
            if w.get("kCGWindowLayer", 1) == 0 and float(w["kCGWindowBounds"]["Width"]) > 50:
                return int(w["kCGWindowOwnerPID"])
        return 0

    def current_bounds(self) -> Tuple[float, float, float, float]:
        for w in self.windows(False):
            if int(w["kCGWindowNumber"]) == self.wid:
                bd = w["kCGWindowBounds"]
                return float(bd["X"]), float(bd["Y"]), float(bd["Width"]), float(bd["Height"])
        raise Stop("블루스택 창이 닫혔습니다.")

    # 캡처 -------------------------------------------------------------
    def capture(self) -> Image.Image:
        p = self.tmp / "shot.png"
        r = subprocess.run(["screencapture", "-x", "-o", "-t", "png", f"-l{self.wid}", str(p)], capture_output=True)
        need(r.returncode == 0 and p.exists(), "화면을 캡처하지 못했습니다. '화면 기록' 권한에 터미널을 켜 주세요.")
        with Image.open(p) as im:
            img = im.convert("RGB")
        p.unlink(missing_ok=True)
        return img

    def scale(self, img: Image.Image) -> float:
        return img.size[0] / self.bounds[2]

    # 입력 -------------------------------------------------------------
    def cursor(self) -> Tuple[float, float]:
        p = self.Q.CGEventGetLocation(self.Q.CGEventCreate(None))
        return float(p.x), float(p.y)

    def user_moved(self) -> bool:
        if self.last is None:
            return False
        x, y = self.cursor()
        return math.hypot(x - self.last[0], y - self.last[1]) > 4

    def f8(self) -> bool:
        try:
            return bool(self.Q.CGEventSourceKeyState(self.Q.kCGEventSourceStateCombinedSessionState, 100))
        except Exception:
            return False

    def _mouse(self, kind: int, x: float, y: float) -> None:
        Q = self.Q
        e = Q.CGEventCreateMouseEvent(None, kind, (x, y), Q.kCGMouseButtonLeft)
        if kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, 1)
        Q.CGEventPost(Q.kCGHIDEventTap, e)
        self.last = (x, y)

    def move(self, x: float, y: float) -> None:
        self._mouse(self.Q.kCGEventMouseMoved, x, y)

    def down(self) -> None:
        assert self.last is not None
        self._mouse(self.Q.kCGEventLeftMouseDown, *self.last)

    def drag(self, x: float, y: float) -> None:
        self._mouse(self.Q.kCGEventLeftMouseDragged, x, y)

    def up(self) -> None:
        if self.last is not None:
            self._mouse(self.Q.kCGEventLeftMouseUp, *self.last)

    def escape(self) -> None:
        Q = self.Q
        for down in (True, False):
            Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateKeyboardEvent(None, 53, down))
            time.sleep(0.08)


def accessibility_ok() -> bool:
    try:
        import ctypes
        lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception:
        return True


# ───────────────────────── 수집 (exe Collector 포팅) ─────────────────────────

def font(size: int) -> ImageFont.ImageFont:
    for path in ("/System/Library/Fonts/AppleSDGothicNeo.ttc", "/System/Library/Fonts/Supplemental/AppleGothic.ttf"):
        if not os.path.exists(path):
            continue
        fallback = None
        for idx in range(12):
            try:
                f = ImageFont.truetype(path, size, index=idx)
            except Exception:
                break
            fallback = fallback or f
            if f.getname()[1].lower() == "bold":
                return f
        if fallback:
            return fallback
    return ImageFont.load_default()


class Collector:
    def __init__(self, mac: Mac, mode: str, tab: int, folder: Path, log: Callable[[str], None]) -> None:
        self.m, self.mode, self.tab, self.dir, self.note = mac, mode, tab, folder, log
        self.layout: Optional[Layout] = None
        self.count = 0
        self.unknown = 0
        self.drag_loss = 8
        self.font = font(33)

    # 안전장치 -----------------------------------------------------------
    def guard(self) -> None:
        if self.m.user_moved() or self.m.f8():
            raise Stop("마우스를 움직여(또는 F8) 멈췄습니다.")
        if self.m.front_pid() != self.m.pid:
            raise LostFocus()
        need(self.m.current_bounds() == self.m.bounds, "블루스택 창 위치나 크기가 바뀌었습니다. 다시 실행하면 새로 인식합니다.")

    def wait(self, ms: int) -> None:
        while ms > 0:
            self.guard()
            t = min(ms, 45)
            time.sleep(t / 1000)
            ms -= t

    def point(self, x: int, y: int, img_scale: float) -> Tuple[float, float]:
        assert self.layout is not None
        px, py = self.layout.map(x, y)
        bx, by, bw, bh = self.m.bounds
        need(0 <= px < bw * img_scale and 0 <= py < bh * img_scale, "게임 영역 밖이라 멈췄습니다.")
        return bx + px / img_scale, by + py / img_scale

    # 화면 -------------------------------------------------------------
    def shot(self) -> np.ndarray:
        self.guard()
        img = self.m.capture()
        self._scale = self.m.scale(img)
        assert self.layout is not None
        b = self.layout.normalize(img)
        self.guard()
        return b

    def is_list(self, b: np.ndarray) -> bool:
        return template_ok(b) and selected_tab(b) == self.tab

    def is_detail(self, b: np.ndarray) -> bool:
        return not self.is_list(b) and find_panel(b) is not None

    # 마우스 -----------------------------------------------------------
    def move(self, x: int, y: int) -> None:
        self.guard()
        p = self.point(x, y, self._scale)
        for _ in range(3):
            self.m.move(*p)
            self.wait(100)
            c = self.m.cursor()
            if abs(c[0] - p[0]) <= 2 and abs(c[1] - p[1]) <= 2:
                return
            self.wait(160)
        raise Stop("마우스 위치가 바뀌어 멈췄습니다.")

    def click(self, x: int, y: int) -> None:
        self.move(x, y)
        if x == 2014:
            need(self.is_list(self.shot()), "기록 목록을 벗어났습니다.")
        self.guard()
        self.m.down()
        try:
            time.sleep(0.085)
        finally:
            self.m.up()
        self.wait(300)

    def press_list(self) -> None:
        need(self.is_list(self.shot()), "기록 목록을 벗어났습니다.")
        self.guard()
        self.m.down()

    def stroke(self, y0: int, y1: int) -> None:
        n = max(4, abs(y1 - y0) // 32)
        for i in range(1, n + 1):
            self.guard()
            self.m.drag(*self.point(1920, y0 + (y1 - y0) * i // n, self._scale))
            time.sleep(0.012)
        self.wait(115)

    # 목록 -------------------------------------------------------------
    def read_list(self) -> List[Row]:
        for j in range(12):
            b = self.shot()
            if self.is_list(b):
                rs = rows(b)
                if rows_ok(rs):
                    return rs
            if j == 0:
                self.note("기록과 승패 표시가 로딩 중인지 다시 확인합니다.")
            self.wait(250)
        raise Stop("목록의 리플레이 버튼과 승패를 확인하지 못했습니다. 전체 목록이 보이는지 확인해 주세요.")

    @staticmethod
    def same(a: List[Row], b: List[Row]) -> bool:
        return len(a) == len(b) and all(abs(x.y - y.y) <= 4 and diff(x, y) < 0.18 for x, y in zip(a, b))

    def at_top(self) -> bool:
        b = self.shot()
        need(self.is_list(b), "기록 목록을 벗어났습니다.")
        return thumb(b, 240)

    def at_bottom(self) -> bool:
        b = self.shot()
        need(self.is_list(b), "기록 목록을 벗어났습니다.")
        return thumb(b, 1211)

    @staticmethod
    def check_rows(rs: List[Row]) -> None:
        need(len(rs) >= 3, "목록을 읽지 못했습니다.")
        for i in range(1, len(rs)):
            need(abs(rs[i].y - rs[i - 1].y - ROW_GAP) < 6, "기록 간격이 달라 중지했습니다.")

    def shift(self, a: List[Row], b: List[Row], expected: int) -> int:
        self.check_rows(a)
        self.check_rows(b)
        best, pick = 9999, 999
        for i in range(1 - len(b), len(a)):
            matched, dy, ok = 0, 0, True
            for j in range(len(b)):
                k = j + i
                if 0 <= k < len(a):
                    if diff(a[k], b[j]) >= 0.18:
                        ok = False
                        break
                    matched += 1
                    dy = a[k].y - b[j].y
            if ok and matched >= 1:
                score = abs(dy - expected) + (18 if matched == 1 else 0)
                if score < best:
                    best, pick = score, i
        need(pick != 999, "이동 중 앞뒤 기록이 연결되지 않아 저장을 멈췄습니다.")
        return pick

    def slide(self, page: List[Row], target: int) -> Tuple[List[Row], int]:
        dist = min(970, max(-970, target + (1 if target > 0 else -1 if target < 0 else 0) * self.drag_loss))
        y0 = 1212 if dist > 0 else 239
        y1, y2 = y0 - dist // 2, y0 - dist
        self.move(1920, y0)
        self.press_list()
        try:
            self.wait(50)
            self.stroke(y0, y1)
            mid = self.read_list()
            self.stroke(y1, y2)
            self.wait(165)
            end = self.read_list()
        finally:
            self.m.up()
        self.wait(340)
        fin = self.read_list()
        a = self.shift(page, mid, y0 - y1)
        b = self.shift(mid, end, y1 - y2)
        c = self.shift(end, fin, 0)
        moved = a + b + c
        real = page[0].y + moved * ROW_GAP - fin[0].y
        if target > 700 and abs(real - target) < 65:
            self.drag_loss = max(-15, min(35, int(round(dist - real))))
        self.note(f"이동 {moved}행 / 첫 위치 {fin[0].y} / 표시 {len(fin)}")
        return fin, moved

    def files(self, pattern: str) -> List[str]:
        return sorted(glob.glob(str(self.dir / pattern)))

    def exists(self, row: Row, index: int) -> bool:
        fs = self.files(f"{index:03d}_{self.mode}*.png")
        if not fs:
            return False
        need(len(fs) == 1, "같은 번호의 파일이 여러 개 있습니다.")
        with Image.open(fs[0]) as im:
            a = np.asarray(im.convert("RGB"))
        x0 = (a.shape[1] - 1374) // 2
        old = Row(row.y, row.result, a[75:255, x0:x0 + 1374].copy())
        need(fs[0].endswith(row.result + ".png") and old.strip.shape == (180, 1374, 3) and diff(row, old) < 0.18,
             f"기존 파일과 목록 순서 또는 승패가 다릅니다. {index}")
        return True

    def anchor(self, page: List[Row], saved: int) -> Optional[int]:
        if saved < 2:
            return None
        for i in range(1, len(page)):
            try:
                if self.exists(page[i - 1], saved - 1) and self.exists(page[i], saved):
                    self.note(f"저장 기록 대조 {saved - 1}~{saved}")
                    return i + 1
            except Stop:
                pass
        return None

    def recover(self, saved: int) -> Tuple[Optional[List[Row]], int]:
        page: List[Row] = []
        for _ in range(6):
            page = self.read_list()
            skip = self.anchor(page, saved)
            if skip is not None:
                return page, skip
            if self.at_top():
                break
            self.move(1920, 360)
            self.press_list()
            try:
                self.wait(60)
                self.stroke(360, 735)
                self.wait(240)
            finally:
                self.m.up()
            self.wait(430)
        return None, 0

    def advance(self, page: List[Row], skip: int) -> Tuple[Optional[List[Row]], int]:
        stuck = 0
        for _ in range(12):
            bottom = self.at_bottom()
            if 0 <= skip < len(page) and (len(page) - skip >= 5 or bottom):
                return page, skip
            target = int(round(page[0].y + skip * ROW_GAP - 314.0))
            if bottom and skip == len(page):
                target = 360
            if abs(target) < 15 and 0 <= skip < len(page):
                return page, skip
            try:
                page, moved = self.slide(page, target)
            except Stop as e:
                if not str(e).startswith(("이동 중", "기록 간격", "목록의 리플레이")):
                    raise
                self.note(f"경계 재확인 {self.count}")
                self.wait(550)
                p, skip = self.recover(self.count)
                need(p is not None, "마지막 저장 기록을 찾지 못했습니다.")
                page = p  # type: ignore[assignment]
                continue
            skip -= moved
            if moved == 0 and bottom and self.at_bottom() and skip == len(page):
                stuck += 1
                if stuck >= 2:
                    return None, skip
            else:
                stuck = 0
        raise Stop("다음 다섯 기록의 위치를 확정하지 못했습니다.")

    # 상세 창 ----------------------------------------------------------
    def read_panel(self) -> np.ndarray:
        for _ in range(8):
            self.wait(110)
            b = self.shot()
            if not self.is_list(b):
                r = find_panel(b)
                if r:
                    x, y, w, h = r
                    return b[y:y + h, x:x + w].astype(np.uint8).copy()
        raise Stop("편성 화면을 확인하지 못했습니다. 현재 화면을 그대로 두고 알려 주세요.")

    def close_detail(self) -> None:
        need(self.is_detail(self.shot()), "편성 창이 바뀌어 중지했습니다.")
        self.guard()
        self.m.escape()
        self.wait(300)
        b = self.shot()
        if self.is_list(b):
            return
        need(self.is_detail(b), "목록 복귀를 확인하지 못했습니다.")
        self.click(460, 703)
        need(self.is_list(self.shot()), "편성 창이 닫히지 않았습니다.")

    def save(self, row: Row, panel: np.ndarray, index: int) -> None:
        name = f"{index:03d}_{self.mode}{row.result}.png"
        path = self.dir / name
        sw, ph = row.strip.shape[1], panel.shape[0]
        w = max(sw, panel.shape[1]) + 40
        img = Image.new("RGB", (w, 100 + row.strip.shape[0] + ph), (239, 238, 236))
        color = {"승리": (184, 134, 11), "패배": (178, 34, 34)}.get(row.result, (47, 79, 79))
        ImageDraw.Draw(img).text((25, 12), f"{index:03d}    길드전 {self.mode} {row.result}", fill=color, font=self.font)
        img.paste(Image.fromarray(row.strip), ((w - sw) // 2, 75))
        img.paste(Image.fromarray(panel), ((w - panel.shape[1]) // 2, 85 + row.strip.shape[0]))
        need(not self.files(f"{index:03d}_*.png"), f"기존 사진을 보존했습니다. {index}")
        tmp = path.with_name(name + "." + uuid.uuid4().hex + ".tmp")
        img.save(tmp, "PNG")
        os.replace(tmp, path)
        self.note(name)

    # 전체 흐름 --------------------------------------------------------
    def connect(self) -> None:
        self.m.find_game()
        need(self.m.front_pid() == self.m.pid, "블루스택 창이 맨 앞에 있지 않습니다.")
        self.layout = None
        for i in range(9):
            img = self.m.capture()
            self._scale = self.m.scale(img)
            try:
                self.layout = detect(img)
                break
            except Stop:
                if i == 8:
                    raise
                self.note(f"목록이 표시되기를 기다립니다. {i + 1}")
                time.sleep(0.32)
        self.note(f"블루스택 창 {int(self.m.bounds[2])}×{int(self.m.bounds[3])} · {self.layout}")

    def run(self) -> None:
        self.connect()
        self.move(1910, 830)
        b = self.shot()
        if not self.is_list(b):
            need(template_ok(b) and selected_tab(b) >= 0, "전투 기록의 공격·방어 탭을 확인할 수 없습니다.")
            self.click(TAB_X, TAB_Y[self.tab])
        self.move(1910, 830)
        ok = False
        for _ in range(8):
            self.wait(180)
            ok = self.is_list(self.shot())
            if ok:
                break
        need(ok, f"{MODES[self.tab][2]} 탭이 선택되지 않았습니다.")
        self.note(f"{MODES[self.tab][2]} 탭 확인")
        page = self.read_list()
        stable = False
        for _ in range(6):
            self.wait(220)
            nxt = self.read_list()
            stable = self.same(page, nxt)
            page = nxt
            if stable:
                break
        need(stable, "목록이 계속 변경됩니다. 로딩이 끝난 뒤 다시 실행하세요.")
        self.check_rows(page)
        skip = 0
        tries = 0
        while not self.at_top():
            need(tries < 120, "목록 맨 위로 이동하지 못했습니다.")
            self.move(1920, 246)
            self.press_list()
            try:
                self.wait(55)
                self.stroke(246, 1204)
                self.wait(210)
            finally:
                self.m.up()
            self.wait(350)
            nxt = self.read_list()
            unchanged = self.same(page, nxt)
            page = nxt
            need(not unchanged or self.at_top(), "목록을 맨 위로 올린 뒤 다시 실행해 주세요.")
            tries += 1
        while True:
            for k in range(skip, len(page)):
                row = page[k]
                idx = self.count + 1
                need(idx <= 500, "500건에 도달했습니다.")
                if not self.exists(row, idx):
                    need(self.same(page, self.read_list()), "목록이 바뀌어 멈췄습니다.")
                    self.click(2014, row.y)
                    self.save(row, self.read_panel(), idx)
                    self.close_detail()
                self.count = idx
                if row.result == "확인필요":
                    self.unknown += 1
            self.note(f"목록 대조 완료 {self.count}")
            nxt_page, skip = self.advance(page, len(page))
            if nxt_page is None:
                break
            page = nxt_page

    def scan(self) -> None:
        best, repeat = -1, 0
        while True:
            self.count = self.unknown = 0
            self.drag_loss = 8
            try:
                self.run()
                break
            except LostFocus:
                if self.count > best:
                    best, repeat = self.count, 0
                need(repeat < 4, "같은 위치에서 복귀가 반복됩니다. 저장된 사진은 유지됩니다.")
                repeat += 1
                self.m.up()
                self.m.last = None
                print("\n다른 창이 선택되어 멈췄습니다. 블루스택 창의 '제목 표시줄'을 클릭하면 이어서 진행합니다 (2분 대기).")
                t0 = time.time()
                while self.m.front_pid() != self.m.pid:
                    need(time.time() - t0 < 120, "블루스택으로 돌아오지 않아 멈췄습니다. 다시 실행하면 이어서 진행합니다.")
                    time.sleep(0.3)
                time.sleep(0.8)
                if self.layout is not None:
                    try:
                        img = self.m.capture()
                        self._scale = self.m.scale(img)
                        if self.is_detail(self.layout.normalize(img)):
                            self.close_detail()
                    except (Stop, LostFocus):
                        pass
                self.note(f"{self.mode} 기록으로 복귀 · 저장된 사진을 대조하고 빠진 사진부터 계속합니다.")
        need(self.count > 0, "수집된 기록이 없습니다.")
        self.note(f"목록 끝까지 확인했습니다. 총 {self.count}건" + (f" (승패 확인필요 {self.unknown}건)" if self.unknown else ""))


# ───────────────────────── 실행 ─────────────────────────

def check_image(path: str) -> None:
    img = Image.open(path).convert("RGB")
    L = measure(np.asarray(img))
    print("측정:", L)
    L = detect(img)
    b = L.normalize(img)
    tab = selected_tab(b)
    print("인식:", L, "| 선택된 탭:", MODES[tab][2] if tab >= 0 else "모름", "| 맨 위:", thumb(b, 240), "| 맨 아래:", thumb(b, 1211))
    for r in rows(b):
        print(f"  행 y={r.y} {r.result}")
    print("편성 창:", find_panel(b))


def ask(prompt: str, choices: Dict[str, str]) -> str:
    while True:
        v = input(prompt).strip()
        if v in choices:
            return choices[v]
        print("다시 입력해 주세요.")


def main() -> None:
    ap = argparse.ArgumentParser(description="길드전 전투 기록 자동 캡처 (맥 블루스택)")
    ap.add_argument("--check", metavar="PNG", help="사진 한 장으로 인식 결과만 확인")
    ap.add_argument("--tab", type=int, choices=[1, 2, 3, 4], help="1 현재 공격, 2 현재 방어, 3 이전 라운드 공격, 4 이전 라운드 방어")
    ap.add_argument("--round", default=None, help="라운드 번호 (폴더 이름에 사용)")
    ap.add_argument("--out", default=None, help="저장 위치 (기본: Sena_Bot/data/길드전)")
    args = ap.parse_args()
    if args.check:
        check_image(args.check)
        return
    need(sys.platform == "darwin", "맥에서 실행해 주세요.")
    if not accessibility_ok():
        print("※ '손쉬운 사용' 권한이 꺼져 있어 클릭이 전달되지 않습니다.\n"
              "  시스템 설정 > 개인정보 보호 및 보안 > 손쉬운 사용 에서 터미널을 켠 뒤 터미널을 다시 열어 실행해 주세요.")
        sys.exit(1)
    if args.tab:
        t = args.tab
    else:
        print("어느 기록을 저장할까요?\n  1) 현재 라운드 공격\n  2) 현재 라운드 방어\n  3) 이전 라운드 공격\n  4) 이전 라운드 방어")
        t = int(ask("번호: ", {k: k for k in "1234"}))
    mode, tab, label = MODES[t - 1]
    rnd = args.round if args.round is not None else input("라운드 번호 (모르면 그냥 Enter): ").strip()
    need(rnd == "" or (rnd.isdigit() and 1 <= int(rnd) <= 9999), "라운드는 1~9999 사이의 숫자로 입력해 주세요.")
    repo = Path(__file__).resolve().parents[1]
    root = Path(args.out).expanduser() if args.out else (repo / "data" / "길드전" if (repo / ".git").exists() else Path.home() / "Desktop" / "길드전")
    folder = root / (f"{int(rnd)}라운드 {mode}" if rnd else f"길드전 {mode} {time.strftime('%Y%m%d')}")
    if folder.exists() and glob.glob(str(folder / "*.png")):
        a = ask(f"{folder} 에 이미 사진이 있습니다.\n  같은 경기면 1 (기존 사진 대조 후 빠진 것만 저장), 다른 경기면 2 (새 폴더): ", {"1": "1", "2": "2"})
        if a == "2":
            folder = folder.with_name(folder.name + "_" + time.strftime("%Y%m%d_%H%M%S"))
    folder.mkdir(parents=True, exist_ok=True)
    logf = folder / "capture_log.txt"

    def note(s: str) -> None:
        line = time.strftime("%H:%M:%S") + "  " + s
        print(line)
        with open(logf, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    mac = Mac()
    mac.find_game()
    print(f"\n[{label}] 저장 위치: {folder}")
    print("블루스택에서 전투 기록 목록을 연 상태로, 5초 안에 블루스택 창의 제목 표시줄을 한 번 클릭해 주세요.")
    print("진행 중 마우스를 움직이면 즉시 멈춥니다.")
    t0 = time.time()
    while mac.front_pid() != mac.pid:
        need(time.time() - t0 < 30, "블루스택 창이 선택되지 않았습니다.")
        time.sleep(0.2)
    time.sleep(1.0)
    col = Collector(mac, mode, tab, folder, note)
    try:
        col.scan()
        print(f"\n완료. 사이트 길드전 기록 탭의 '이미지·영상으로 입력'에서 이 폴더를 올려 주세요:\n  {folder}")
        subprocess.run(["open", str(folder)])
    except Stop as e:
        mac.up()
        print(f"\n멈춤: {e}\n지금까지 저장 {col.count}건 · 다시 실행하면 이어서 진행합니다.")
        note(f"멈춤: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        mac.up()
        print("\n중지했습니다.")
        sys.exit(1)


if __name__ == "__main__":
    main()
