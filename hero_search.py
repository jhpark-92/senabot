"""
영웅 이름 기반 덱 검색 (순서 무관 + 축약어 자동 매핑).

영웅 도감(heroes.json)의 이름·줄임말(aliases)을 이용해서
  "선파이", "파선이", "이선파", "선란 파이 이브", "이브 선란"
같은 입력을 모두 '선란 파이 이브' 덱으로 찾아준다.

동작 방식
- 덱마다 들어있는 영웅 목록은 덱의 heroes 필드(없으면 덱 이름의 풀네임)를 쓴다.
- 검색어(공백 제거)를 "그 덱에 들어있는 영웅들의 별칭"만으로 앞에서부터 잘라 나갈 수
  있으면 매칭으로 본다. 덱마다 그 덱의 영웅으로만 해석하기 때문에 '아'(아리스/아일린),
  '오'(오공/오르카/오목) 같은 애매한 한 글자도 덱에 맞게 자동으로 풀린다.
- 마지막 조각은 별칭의 앞부분만 쳐도 매칭(입력 중 실시간 검색용, allow_prefix=True).

프론트엔드(static/index.html)에도 같은 알고리즘이 JS로 들어있다. 한쪽을 고치면 같이 고칠 것.
"""

import json
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_STRIP_RE = re.compile(r"[\s+·,/()\[\]@]|덱")
_PARTICLE_RE = re.compile(r"(으로|에게|이랑|하고|랑|로|은|는|을|를|가|도|의|이)$")


def load_heroes(path: str | None = None) -> dict[str, list[str]]:
    """영웅 도감 -> {영웅 이름: [이름, 줄임말...]} (펫 제외). 서버에서는 Volume(DATA_DIR)의 도감을 우선 사용."""
    if path is None:
        vol = os.path.join(os.environ.get("DATA_DIR", "."), "heroes.json")
        path = vol if os.path.exists(vol) else os.path.join(_HERE, "heroes.json")
    with open(path, "r", encoding="utf-8") as f:
        dex = json.load(f)
    return {
        name: list(dict.fromkeys([name, *h.get("aliases", [])]))
        for name, h in dex.items()
        if h.get("kind", "hero") == "hero"
    }


HEROES = load_heroes()


def normalize_query(text: str) -> str:
    return _STRIP_RE.sub("", text or "")


def deck_heroes(deck_name: str, heroes: dict = HEROES, deck: dict | None = None) -> list[str]:
    """덱의 heroes 필드, 없으면 덱 이름(풀네임 나열)에서 영웅 목록을 뽑는다. '+', '@' 등은 무시."""
    if deck and deck.get("heroes"):
        return [h for h in deck["heroes"] if h in heroes]
    tokens = re.split(r"[\s+,/()]+", deck_name)
    return [t for t in tokens if t in heroes]


def _segment(q: str, pool: list[str], heroes: dict, allow_prefix: bool, used: frozenset = frozenset()):
    """q 를 pool(덱 영웅) 별칭으로 끝까지 자를 수 있으면 사용된 영웅 집합을, 아니면 None."""
    if not q:
        return used
    for h in pool:
        if h in used:
            continue
        for alias in sorted(heroes[h], key=len, reverse=True):
            if q.startswith(alias):
                r = _segment(q[len(alias):], pool, heroes, allow_prefix, used | {h})
                if r is not None:
                    return r
            elif allow_prefix and alias.startswith(q):
                # 입력 중인 마지막 조각 (예: "윤건밀" 의 "밀"까지 치는 중)
                return used | {h}
    return None


def match_deck(query: str, deck_name: str, heroes: dict = HEROES, allow_prefix: bool = True, deck: dict | None = None):
    """검색어가 덱과 매칭되면 검색어가 가리킨 영웅 집합, 아니면 None."""
    q = normalize_query(query)
    if not q:
        return frozenset()
    pool = deck_heroes(deck_name, heroes, deck)
    if not pool:
        return None
    return _segment(q, pool, heroes, allow_prefix)


def search_decks(query: str, guide: dict, heroes: dict = HEROES) -> list[str]:
    """가이드 메뉴 검색과 동일한 결과. 덱 영웅을 전부 지정한(정확히 일치) 덱이 먼저 나온다."""
    raw = (query or "").strip()
    if not raw:
        return sorted(guide)
    scored = []
    for name, deck in guide.items():
        used = match_deck(raw, name, heroes, deck=deck)
        if used is not None:
            exact = len(used) == len(deck_heroes(name, heroes, deck))
            scored.append((0 if exact else 1, name))
        elif raw in name:
            scored.append((2, name))
    return [n for _, n in sorted(scored)]


def find_decks_in_message(message: str, guide: dict, heroes: dict = HEROES, max_window: int = 4) -> list[str]:
    """
    챗봇용: 자유로운 문장에서 언급된 방어덱을 찾는다.
    공백으로 나눈 연속 단어 1~4개를 붙여서, 덱의 영웅 '전부'를 정확히 가리키는 경우만 채택
    (예: "선란 파이 이브 잡는 법", "파선이로 뭐 잡아?", "아쥬하 카운터").
    정확히 일치하는 덱이 없으면 영웅 2명 이상을 포함하는 덱을 후보로 돌려준다(최대 5개).
    """
    words = [w for w in re.split(r"\s+", message or "") if w]
    exact, partial = [], []
    for i in range(len(words)):
        for n in range(1, max_window + 1):
            if i + n > len(words):
                break
            chunk = "".join(words[i:i + n])
            variants = [chunk]
            stripped = _PARTICLE_RE.sub("", chunk)
            if stripped != chunk:
                variants.append(stripped)
            for v in variants:
                for name, deck in guide.items():
                    used = match_deck(v, name, heroes, allow_prefix=False, deck=deck)
                    if not used:
                        continue
                    if len(used) == len(deck_heroes(name, heroes, deck)):
                        if name not in exact:
                            exact.append(name)
                    elif len(used) >= 2 and name not in partial:
                        partial.append(name)
    if exact:
        # "선란 파이 이브" 안의 "선란"이 '선란 + @' 덱으로도 잡히는 것처럼, 더 큰 덱에 포함되는 작은 덱은 뺀다
        sets = {n: set(deck_heroes(n, heroes, guide[n])) for n in exact}
        return [n for n in exact if not any(sets[n] < sets[m] for m in exact if m != n)]
    return partial[:5]
