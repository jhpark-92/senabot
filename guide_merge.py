"""
공격 가이드 덱 이름 정리 + 중복 덱 합치기.

- 덱 이름을 영웅 풀네임 나열로 통일 (예: '선파이(선란 파이 이브)' -> '선란 파이 이브')
- 영웅 구성이 같은 덱(예: '밀실스'와 '밀리아 스쿨드 실베스타')은 하나로 합치고,
  같은 공격 조합 카드는 한 장으로 합치면서 겹치는 TIP·장비 문구는 하나만 남긴다.

서버(main.py)가 배포 후 처음 켜질 때 guide_migrations/ 의 마이그레이션을 1회 적용하며,
그 순간의 실제 데이터(Volume)에 대해 아래 함수를 돌리므로 배포 직전에 사이트에서
수정된 내용도 함께 합쳐진다. guide_structured.json(배포 시드)도 같은 함수로 변환해 둔다.
"""

import copy
import difflib
import json
import re

TEXT_FIELDS = ("priority_note", "equipment", "notes")
CARD_TEXT_FIELDS = ("pet", "formation", "skill_order", "speed")


# ---------------------------------------------------------------- 문자열 중복 판정
def _norm(s: str) -> str:
    return re.sub(r"[\s.,·:;!/()\-~>]+", "", str(s or ""))


def _same_text(a: str, b: str) -> bool:
    """공백/문장부호를 무시하고 같거나, 한쪽이 다른 쪽에 포함되거나, 매우 비슷하면 같은 내용으로 본다."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return na == nb
    if na == nb or na in nb or nb in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.85


def dedupe_texts(items) -> list:
    """겹치는 문장은 하나만, 더 자세한(긴) 쪽을 남긴다. 처음 등장한 순서는 유지."""
    out: list[str] = []
    for item in items:
        item = str(item or "").strip()
        if not item:
            continue
        for i, kept in enumerate(out):
            if _same_text(item, kept):
                if len(_norm(item)) > len(_norm(kept)):
                    out[i] = item
                break
        else:
            out.append(item)
    return out


def _merge_field(a: str, b: str) -> str:
    parts = dedupe_texts([x.strip() for s in (a, b) for x in str(s or "").split(" / ")])
    return " / ".join(parts)


def _merge_text_block(a: str, b: str) -> str:
    """예전 글 필드(우선순위/장비/메모): 줄 단위로 합치고 겹치는 줄은 하나만."""
    lines = [l for s in (a, b) for l in str(s or "").split("\n")]
    kept: list[str] = []
    for line in lines:
        if not line.strip():
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if not any(k and _same_text(line, k) for k in kept):
            kept.append(line.rstrip())
    while kept and kept[-1] == "":
        kept.pop()
    return "\n".join(kept)


# ---------------------------------------------------------------- 영웅 이름 정규화
def build_canonical_map(heroes_dex: dict) -> dict:
    """영웅 도감(heroes.json)에서 '별칭 -> 정식 이름' 표. 한 영웅만 가리키는 별칭만 사용."""
    owners: dict[str, set] = {}
    for name, h in heroes_dex.items():
        if h.get("kind", "hero") != "hero":
            continue
        for alias in [name, *h.get("aliases", [])]:
            owners.setdefault(alias, set()).add(name)
    canon = {a: next(iter(ns)) for a, ns in owners.items() if len(ns) == 1}
    for name, h in heroes_dex.items():
        if h.get("kind", "hero") == "hero":
            canon[name] = name
    return canon


def _split_hero_string(h: str, canon: dict) -> list:
    """
    사이트 수정 화면에서 '윤건 밀리아 바엘' 처럼 영웅 여러 명을 한 칸에 적은 경우를 나눈다.
    '기유 겔리 하연 ( 기유전열 )' 처럼 괄호 메모는 떼고, 각 단어를 정식 이름으로 바꾼다.
    알 수 없는 단어가 하나라도 있으면 원래 문자열을 그대로 둔다.
    """
    if h in canon:
        return [canon[h]]
    words = re.sub(r"\(.*?\)", " ", str(h)).split()
    if len(words) >= 2 and all(w in canon for w in words):
        return [canon[w] for w in words]
    return [h]


def canonical_heroes(heroes, canon: dict) -> list:
    out = []
    for raw in heroes or []:
        for h in _split_hero_string(raw, canon):
            if h not in out:
                out.append(h)
    return out


# ---------------------------------------------------------------- 카드 합치기
def _hero_key(card: dict):
    hs = card.get("heroes") or []
    return frozenset(hs) if hs else ("name", card.get("name") or card.get("short"))


def _equip_key(e: dict, card_heroes) -> str:
    """'라드그리드(헬레니아)' 같은 표기는 카드에 실제로 있는 영웅 쪽으로 묶는다."""
    label = e.get("hero") or ""
    base = re.sub(r"\(.*?\)", "", label).strip()
    if card_heroes and base not in card_heroes:
        for inner in re.findall(r"\((.*?)\)", label):
            if inner.strip() in card_heroes:
                return inner.strip()
    return base


def _merge_equipment(a: list, b: list, card_heroes=()) -> list:
    out: list[dict] = []
    for e in [*(a or []), *(b or [])]:
        if not (e.get("hero") or e.get("setting")):
            continue
        for kept in out:
            if _equip_key(kept, card_heroes) == _equip_key(e, card_heroes):
                kept["setting"] = _merge_field(kept.get("setting", ""), e.get("setting", ""))
                break
        else:
            out.append({"hero": e.get("hero", ""), "setting": e.get("setting", "")})
    return out


def _merge_cards(a: dict, b: dict) -> dict:
    """같은 영웅 조합의 카드 두 장을 한 장으로. a(먼저 온 덱)의 이름·순위 표기를 우선한다."""
    m = copy.deepcopy(a)
    # 줄임말은 '여쁘칼'과 '속딴 여쁘칼'처럼 포함 관계여도 다른 표기이므로 완전히 같은 것만 합친다
    shorts = [x.strip() for s in (a.get("short"), b.get("short")) for x in str(s or "").split(" / ") if x.strip()]
    m["short"] = " / ".join(dict.fromkeys(shorts))
    if not m.get("name"):
        m["name"] = b.get("name", "")
    la, lb = bool(a.get("rank_label")), bool(b.get("rank_label"))
    if (lb and not la) or (la == lb and (b.get("rank") or 99) < (a.get("rank") or 99)):
        m["rank"], m["rank_label"] = b.get("rank"), b.get("rank_label", "")
    for f in CARD_TEXT_FIELDS:
        m[f] = _merge_field(a.get(f, ""), b.get(f, ""))
    m["equipment"] = _merge_equipment(a.get("equipment"), b.get("equipment"), a.get("heroes") or [])
    m["tips"] = dedupe_texts([*(a.get("tips") or []), *(b.get("tips") or [])])
    return m


def merge_counter_lists(lists: list[list]) -> list:
    """
    여러 덱의 카드 목록을 합친다.
    - 영웅 구성이 같은 카드는 한 장으로
    - 순위: '1순위'처럼 순위 표기가 있는 카드의 순위를 쓰고, 표기 없이 나열만 돼 있던 카드는
      표기 있는 카드들 뒤로(+1) 보내 '기타'로 표시 (나열 순서는 유지)
    """
    merged: dict = {}
    order: list = []
    ranked_in_source: set = set()  # 기준 덱(첫 목록)이 순위 표기를 쓰는 덱이면, 그 덱의 나열 순서가 곧 순위
    for i, cards in enumerate(lists):
        list_has_labels = i == 0 and any(c.get("rank_label") for c in cards or [])
        for c in cards or []:
            key = _hero_key(c)
            if key in merged:
                merged[key] = _merge_cards(merged[key], c)
            else:
                merged[key] = copy.deepcopy(c)
                order.append(key)
            if list_has_labels:
                ranked_in_source.add(key)
    cards = [merged[k] for k in order]
    labeled = [c for c in cards if c.get("rank_label")]
    if labeled and len(labeled) < len(cards):
        extra = max(c.get("rank") or 1 for c in cards if c.get("rank_label") or _hero_key(c) in ranked_in_source) + 1
        for c in cards:
            if not c.get("rank_label") and _hero_key(c) not in ranked_in_source:
                c["rank"], c["rank_label"] = extra, "기타"
    cards.sort(key=lambda c: c.get("rank") or 99)  # 안정 정렬이라 같은 순위는 원래 순서 유지
    return cards


def merge_decks(decks: list[dict]) -> dict:
    """영웅 구성이 같은 덱 여러 개를 하나로 합친다. 첫 번째 덱을 기준으로 한다."""
    base = copy.deepcopy(decks[0])
    for d in decks[1:]:
        for f in TEXT_FIELDS:
            base[f] = _merge_text_block(base.get(f, ""), d.get(f, ""))
        base["counter_decks"] = dedupe_texts([*(base.get("counter_decks") or []), *(d.get("counter_decks") or [])])
        base["images"] = list(dict.fromkeys([*(base.get("images") or []), *(d.get("images") or [])]))
        base["avoid"] = dedupe_texts([*(base.get("avoid") or []), *(d.get("avoid") or [])])
        base["general_tips"] = dedupe_texts([*(base.get("general_tips") or []), *(d.get("general_tips") or [])])
        if not base.get("difficulty"):
            base["difficulty"] = d.get("difficulty", "")
    base["counters"] = merge_counter_lists([d.get("counters") or [] for d in decks])
    if base["counters"]:
        base["counter_decks"] = [c.get("short") or c.get("name") for c in base["counters"]]
    return base


# ---------------------------------------------------------------- 마이그레이션 적용
def apply_migration(guide: dict, migration: dict, heroes_dex: dict) -> tuple[dict, list[str]]:
    """
    migration = {
      "renames": {"옛 이름": "새 이름", ...},       # 같은 새 이름으로 가는 덱이 여럿이면 합침
      "patches": {"새 이름": {필드: 값}, ...},       # 덱 영웅 정정 등
      "fix_counter_decks": {"새 이름": [...]},       # 쉼표로 깨진 예전 카운터 목록 복구
      "add_counters": [{"deck": 이름, "heroes": [3명], "counters": [카드...], "general_tips": [...], "avoid": [...]}]  # 공략 추가
    }
    반환: (새 가이드 데이터, 적용 내역 로그)
    """
    canon = build_canonical_map(heroes_dex)
    renames = migration.get("renames", {})
    log: list[str] = []

    # 1) 영웅 이름 표기 통일 (예: 첸슬러 -> 챈슬러, 스파 -> 스파이크) — 합치기 전에 해야 같은 조합으로 인식됨
    guide = copy.deepcopy(guide)
    for name, deck in guide.items():
        if deck.get("heroes"):
            deck["heroes"] = canonical_heroes(deck["heroes"], canon)
        for c in deck.get("counters") or []:
            fixed = canonical_heroes(c.get("heroes"), canon)
            if fixed != c.get("heroes"):
                log.append(f"영웅 표기 통일: {name} / {c.get('name')} {c.get('heroes')} -> {fixed}")
                c["heroes"] = fixed
            for e in c.get("equipment") or []:
                if e.get("hero") in canon:
                    e["hero"] = canon[e["hero"]]
            # 카드 안에서 같은 말을 반복한 TIP 정리
            tips = dedupe_texts(c.get("tips") or [])
            if len(tips) != len(c.get("tips") or []):
                removed = [t for t in c["tips"] if t not in tips]
                log.append(f"TIP 중복 정리: {name} / {c.get('name')} — 뺀 문장: {removed}")
                c["tips"] = tips
        for key in ("general_tips", "avoid"):
            items = dedupe_texts(deck.get(key) or [])
            if len(items) != len(deck.get(key) or []):
                log.append(f"공통 TIP 중복 정리: {name} — 뺀 문장: {[t for t in deck[key] if t not in items]}")
                deck[key] = items

    # 2) 이름 변경 + 같은 이름으로 모이는 덱 합치기
    groups: dict[str, list[str]] = {}
    for old in guide:
        new = renames.get(old, old)
        groups.setdefault(new, []).append(old)

    def base_priority(old: str, new: str):
        """기준 덱: 순위 표기('1순위' 등)가 달린 카드가 많은 덱 > 카드가 많은 덱 > 이미 새 이름인 덱 > 원래 순서"""
        cards = guide[old].get("counters") or []
        labeled = sum(1 for c in cards if c.get("rank_label"))
        return (-labeled, -len(cards), old != new, list(guide).index(old))

    out: dict = {}
    for new, olds in groups.items():
        olds.sort(key=lambda o: base_priority(o, new))
        decks = [guide[o] for o in olds]
        deck = merge_decks(decks) if len(decks) > 1 else copy.deepcopy(decks[0])
        if len(olds) > 1:
            log.append(f"합침: {' + '.join(olds)} -> {new}")
        elif olds[0] != new:
            log.append(f"이름 변경: {olds[0]} -> {new}")
        out[new] = deck

    for name, patch in migration.get("patches", {}).items():
        if name in out:
            out[name].update(copy.deepcopy(patch))
            log.append(f"정정: {name} {json.dumps(patch, ensure_ascii=False)}")
    for name, fixed in migration.get("fix_counter_decks", {}).items():
        if name in out:
            out[name]["counter_decks"] = list(fixed)
            log.append(f"카운터 목록 복구: {name}")

    # 3) 공략 추가: 방어덱(이름 또는 영웅 3명 조합으로 찾음)에 카운터 카드를 더하고, 없으면 방어덱을 새로 만든다.
    #    같은 공격 조합 카드가 이미 있으면 한 장으로 합치고(TIP·장비 중복 정리), 공통 TIP·사용 금지도 더한다.
    def find_deck(name, heroes):
        if name in out:
            return name
        if heroes:
            key = tuple(sorted(canonical_heroes(heroes, canon)))
            for n, d in out.items():
                if d.get("heroes") and tuple(sorted(d["heroes"])) == key:
                    return n
        return None

    for item in migration.get("add_counters", []):
        deck_heroes = canonical_heroes(item.get("heroes") or [], canon)
        n = find_deck(item["deck"], deck_heroes)
        if n is None:
            n = item["deck"]
            out[n] = {"counter_decks": [], "priority_note": "", "equipment": "", "notes": "", "heroes": deck_heroes,
                      "difficulty": item.get("difficulty", ""), "avoid": [], "general_tips": [], "counters": [], "images": []}
            log.append(f"새 방어덱: {n}")
        d = out[n]
        cards = []
        for c in item.get("counters", []):
            c = copy.deepcopy(c)
            c["heroes"] = canonical_heroes(c.get("heroes"), canon)
            for f, v in (("name", " ".join(c["heroes"])), ("short", ""), ("rank_label", ""), ("pet", ""), ("formation", ""),
                         ("skill_order", ""), ("speed", ""), ("equipment", []), ("tips", [])):
                c.setdefault(f, v)
            cards.append(c)
        before = {_hero_key(c) for c in d.get("counters") or []}
        d["counters"] = merge_counter_lists([d.get("counters") or [], cards])
        d["counter_decks"] = [c.get("short") or c.get("name") for c in d["counters"]]
        for key in ("general_tips", "avoid"):
            if item.get(key):
                d[key] = dedupe_texts([*(d.get(key) or []), *item[key]])
        if item.get("difficulty") and not d.get("difficulty"):
            d["difficulty"] = item["difficulty"]
        added = [c["name"] for c in cards if _hero_key(c) not in before]
        merged = [c["name"] for c in cards if _hero_key(c) in before]
        log.append(f"공략 추가: {n} — 새 카드 {added}, 기존 카드에 합침 {merged}")
    return out, log
