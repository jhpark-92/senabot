"""
guide_migrations/2026-12-deck-names.json 을 만들고, 운영 데이터 스냅샷에 미리 적용해 결과를 확인한다.

사용법:
    curl -s https://senabot-production.up.railway.app/guide -o /tmp/prod_guide.json
    python3 tools/build_guide_migration.py /tmp/prod_guide.json

출력:
    guide_migrations/2026-12-deck-names.json   (서버가 배포 후 1회 적용하는 마이그레이션 정의)
    guide_migrations/preview_after.json         (스냅샷에 적용한 결과 미리보기)
    guide_migrations/report.md                  (변경 내역 요약)
    guide_structured.json                       (배포 시드도 같은 이름으로 변환 — 옛 이름 덱이 되살아나지 않게)
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from guide_merge import apply_migration, build_canonical_map, canonical_heroes  # noqa: E402

MIGRATION_ID = "2026-12-deck-names"

# 영웅 구성만으로 이름을 만들면 안 되는 덱 (사람이 판단해서 지정)
OVERRIDES = {
    # 같은 영웅 구성 -> 하나로 합침
    "밀실스": "밀리아 스쿨드 실베스타",
    "여쁘칼": "여포 브란즈&브란셀 칼헤론",
    "여칼오": "여포 오르카 칼헤론",
    "여오칼": "여포 오르카 칼헤론",
    "오초린": "초선 린 오목",          # 오초린 = 오목 초선 린
    "라오엘": "오공 라드그리드 엘리시아",  # 라오엘의 '엘' = 엘리시아 (예전 데이터엔 엘리스로 잘못 들어가 있었음)
    "젠이츠": "젠이츠 + @",
    # 영웅이 3명 다 정해지지 않은 덱
    "선란덱": "선란 + @",
    "여포덱": "여포 + @",
    "선란 오르카덱": "선란 오르카 + @",
    "선란 초선 + @덱": "선란 초선 + @",
    "이브 젠이츠 덱": "이브 젠이츠 + @",
    "윤건 동영 시노부 + 하연": "윤건 동영 시노부 + 하연",
}

PATCHES = {
    "오공 라드그리드 엘리시아": {"heroes": ["오공", "라드그리드", "엘리시아"]},
}

# 예전 수정 화면이 쉼표로 잘라버린 카운터 목록 복구 ("선란, 클레, 여포" 가 3개로 쪼개져 있었음)
FIX_COUNTER_DECKS = {
    "선란 젠이츠 탄지로": ["선란 클레미스 여포"],
}


def build(snapshot: dict, canon: dict) -> dict:
    renames = {}
    # 같은 영웅 구성은 순서가 달라도 한 이름으로: 이미 풀네임 이름을 쓰는 덱이 있으면 그 이름, 없으면 처음 나온 덱 기준
    # ('윤바밀(윤건 바엘 밀리아)'와 사이트에서 새로 만든 '윤건 밀리아 바엘'이 따로 남지 않게)
    heroes_of = {old: canonical_heroes(deck.get("heroes") or [], canon) for old, deck in snapshot.items()}
    name_for_set: dict = {}
    for old, heroes in heroes_of.items():
        if old not in OVERRIDES and len(heroes) >= 3 and old == " ".join(heroes):
            name_for_set.setdefault(frozenset(heroes), old)
    for old, heroes in heroes_of.items():
        if len(heroes) >= 3:
            name_for_set.setdefault(frozenset(heroes), " ".join(heroes))
    for old, heroes in heroes_of.items():
        if old in OVERRIDES:
            new = OVERRIDES[old]
        elif len(heroes) >= 3:
            new = name_for_set[frozenset(heroes)]
        else:
            new = old
        if new != old:
            renames[old] = new
    return {
        "id": MIGRATION_ID,
        "description": "공격 가이드 덱 이름을 영웅 풀네임으로 통일하고, 영웅 구성이 같은 덱을 합침",
        "renames": renames,
        "patches": PATCHES,
        "fix_counter_decks": FIX_COUNTER_DECKS,
    }


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(sys.argv[1], encoding="utf-8") as f:
        raw = json.load(f)
    snapshot = raw.get("guide_data", raw)
    with open(os.path.join(root, "heroes.json"), encoding="utf-8") as f:
        heroes_dex = json.load(f)

    canon = build_canonical_map(heroes_dex)
    migration = build(snapshot, canon)
    after, log = apply_migration(snapshot, migration, heroes_dex)

    # 이름 충돌 검사: 서로 다른 영웅 구성이 같은 이름으로 합쳐지면 안 됨
    by_new: dict = {}
    for old, new in migration["renames"].items():
        by_new.setdefault(new, []).append(old)
    for new, olds in by_new.items():
        hs = lambda name: frozenset(canonical_heroes(snapshot[name].get("heroes") or [], canon))
        sets = {hs(o) for o in olds}
        if new in snapshot and new not in olds:
            sets.add(hs(new))
        if len(sets) > 1 and new not in PATCHES:
            raise SystemExit(f"[중단] 영웅 구성이 다른 덱이 같은 이름으로 합쳐짐: {new} <- {olds}")

    out_dir = os.path.join(root, "guide_migrations")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"{MIGRATION_ID}.json"), "w", encoding="utf-8") as f:
        json.dump(migration, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "preview_after.json"), "w", encoding="utf-8") as f:
        json.dump(after, f, ensure_ascii=False, indent=2)

    # 배포 시드도 같은 마이그레이션으로 변환
    seed_path = os.path.join(root, "guide_structured.json")
    with open(seed_path, encoding="utf-8") as f:
        seed = json.load(f)
    seed_after, _ = apply_migration(seed, migration, heroes_dex)
    keep = ("heroes", "difficulty", "avoid", "general_tips", "counters")
    seed_after = {k: {f: v[f] for f in keep if f in v} for k, v in seed_after.items()}
    with open(seed_path, "w", encoding="utf-8") as f:
        json.dump(seed_after, f, ensure_ascii=False, indent=2)

    cards_before = sum(len(d.get("counters") or []) for d in snapshot.values())
    cards_after = sum(len(d.get("counters") or []) for d in after.values())
    lines = [
        f"# 공격 가이드 정리 미리보기 ({MIGRATION_ID})",
        "",
        f"- 방어덱 {len(snapshot)}개 -> {len(after)}개",
        f"- 공격 조합 카드 {cards_before}장 -> {cards_after}장",
        "",
        "## 변경 내역",
        *[f"- {l}" for l in log],
    ]
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines[:5]))
    print(f"합침 {sum(1 for l in log if l.startswith('합침'))}건, 이름 변경 {sum(1 for l in log if l.startswith('이름'))}건")


if __name__ == "__main__":
    main()
