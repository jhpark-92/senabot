"""senareview 공개 영웅/펫 데이터에서 '게임 화면에 표시되는 텍스트'만 골라 우리 heroes.json에 합친다.
게임 표기 텍스트는 skills 에, 스탯·스킬 계수·효과 확률 같은 수치 데이터는 raw 에 넣는다(이미지는 제외).
이미 스킬이 들어 있는 영웅(길드에서 직접 입력한 것)의 skills 는 덮어쓰지 않고, raw 는 항상 최신 값으로 바꾼다.
반지 데이터는 rings_data.json 으로 따로 저장한다.

사용법 (새 영웅이 나왔을 때):
  mkdir -p /tmp/sr && cd /tmp/sr
  curl -sS -o data_heroes.json https://senareview.com/data/heroes.json
  curl -sS -o data_pets.json https://senareview.com/data/pets.json
  curl -sS -o data_rings.json https://senareview.com/data/rings.json
  python tools/import_senareview_heroes.py /tmp/sr heroes.json
  python push_heroes.py
"""
import json
import os
import sys

SRC_DIR, OUR_PATH = sys.argv[1], sys.argv[2]
SOURCE_NOTE = "스킬 설명 출처: senareview.com 공개 영웅 데이터의 게임 내 표기 텍스트 (2026-12-01 기준)"
TYPE_KO = {"Attacker": "공격", "Magic": "마법", "Hybrid": "만능", "Supporter": "지원", "Defender": "방어"}
TARGET_KO = {"SingleEnemy": "단일 적군", "AllEnemies": "모든 적군", "AllAllies": "모든 아군", "Self": "자신"}
NAME_MAP = {"토미오카 기유": "기유", "코쵸우 시노부": "시노부", "손오공": "오공", "아가츠마 젠이츠": "젠이츠",
            "칼 헤론": "칼헤론", "카마도 탄지로": "탄지로", "멜패로": "맬페로"}
PET_GRADE = {"legendary": "전설", "rare": "희귀", "uncommon": "고급", "common": "일반"}


def split_base_text(text: str) -> tuple[str, str, str]:
    """'이름\n[쿨타임] : 70\n적군 3명\n- ...' → (cooldown, target, desc)"""
    lines = [l for l in (text or "").split("\n")]
    if lines:
        lines = lines[1:]  # 첫 줄은 스킬 이름
    cooldown = target = ""
    if lines and lines[0].startswith("[쿨타임]"):
        cooldown = lines[0].split(":", 1)[-1].strip()
        lines = lines[1:]
    if lines and not lines[0].startswith(("-", "※", "[")):
        target = lines[0].strip()
        lines = lines[1:]
    return cooldown, target, "\n".join(lines).strip()


def to_skill(raw: dict, slot: str) -> dict:
    cd, target, desc = split_base_text(raw.get("baseText", ""))
    if not cd and raw.get("cooldownSeconds"):
        cd = str(raw["cooldownSeconds"])
    if not target:
        n = raw.get("multiTargetCount")
        target = f"적군 {n}명" if n and n > 1 else TARGET_KO.get(raw.get("target", ""), "")
    extra = []
    if raw.get("enhancementText"):
        extra.append("[각성·강화 시]\n" + raw["enhancementText"].strip())
    if raw.get("transcendenceText"):
        extra.append(raw["transcendenceText"].strip())
    return {"slot": slot, "name": raw.get("name", ""), "cooldown": cd if slot != "패시브" else "",
            "target": target, "desc": desc or raw.get("baseText", ""), "transcend": "\n".join(extra)}


TEXT_KEYS = {"baseText", "enhancementText", "transcendenceText", "imagePath", "awakenedImagePath"}


def strip_text(obj):
    """수치 데이터만 남긴다 (설명 텍스트·이미지 경로 제거)."""
    if isinstance(obj, dict):
        return {k: strip_text(v) for k, v in obj.items() if k not in TEXT_KEYS}
    if isinstance(obj, list):
        return [strip_text(v) for v in obj]
    return obj


STAT_KEYS = ("maxHp", "attack", "defense", "speed", "critRate", "critDamage", "weakpointRate", "blockRate",
             "damageReduction", "effectAccuracy", "effectResistance")


def hero_raw(h: dict) -> dict:
    return {
        "id": h.get("id"), "tier": h.get("tier"), "type": h.get("type"), "special_grade": h.get("specialGrade"),
        "stats": {k: h.get(k) for k in STAT_KEYS},
        "base_range": {k: h.get(k) for k in ("baseAttackLow", "baseAttackHigh", "baseDefenseLow", "baseDefenseHigh",
                                              "baseMaxHpLow", "baseMaxHpHigh")},
        "basic_motion_sec": h.get("basicMotionSec"),
        "transcendence": h.get("transcendenceBonuses"),
        "skills": strip_text(h.get("skills", [])),
        "passive": strip_text(h.get("passive", {})),
        "exclusive_gear": (h.get("exclusiveGear") or {}).get("name", ""),
        "release_date": h.get("releaseDate"), "release_order": h.get("releaseOrder"),
    }


def empty(kind: str) -> dict:
    return {"kind": kind, "title": "", "grade": "", "type": "", "aliases": [], "skills": [], "notes": "",
            "image": "", "updated_by": "", "updated_at": ""}


ours = json.load(open(OUR_PATH, encoding="utf-8"))
heroes = json.load(open(os.path.join(SRC_DIR, "data_heroes.json"), encoding="utf-8"))["heroes"]
pets = json.load(open(os.path.join(SRC_DIR, "data_pets.json"), encoding="utf-8"))

added = filled = 0
for h in heroes:
    full = h["name"]
    key = NAME_MAP.get(full, full)
    entry = ours.get(key)
    if entry is None:
        entry = ours[key] = empty("hero")
        added += 1
    if key != full and full not in entry["aliases"]:
        entry["aliases"].append(full)
    entry["raw"] = hero_raw(h)
    entry["title"] = entry["title"] or h.get("title", "")
    entry["type"] = entry["type"] or TYPE_KO.get(h.get("type", ""), "")
    if not entry["grade"]:
        entry["grade"] = "구 세븐나이츠" if h.get("specialGrade") == "gusena" else ("전설" if h.get("tier") == "Legendary" else "")
    if entry["skills"]:
        continue  # 길드에서 직접 넣은 스킬(각성 후 수치 등)은 유지
    skills, n = [], 0
    for s in h.get("skills", []):
        if s.get("name") == "기본 공격":
            skills.insert(0, to_skill(s, "기본 공격"))
        else:
            n += 1
            skills.append(to_skill(s, {1: "1스킬(아래)", 2: "2스킬(위)"}.get(n, "기타")))
    if h.get("passive", {}).get("name"):
        skills.append(to_skill(h["passive"], "패시브"))
    if skills:
        entry["skills"] = skills
        entry["notes"] = (entry["notes"] + "\n" if entry["notes"] else "") + SOURCE_NOTE
        filled += 1

pet_added = pet_filled = 0
for p in pets:
    key = NAME_MAP.get(p["name"], p["name"])
    entry = ours.get(key)
    if entry is None:
        entry = ours[key] = empty("pet")
        pet_added += 1
    if key != p["name"] and p["name"] not in entry["aliases"]:
        entry["aliases"].append(p["name"])
    entry["grade"] = entry["grade"] or PET_GRADE.get(p.get("grade", ""), "")
    entry["raw"] = strip_text({k: v for k, v in p.items() if k not in ("name",)})
    if not entry["skills"] and p.get("skillName"):
        desc = p.get("skillEffect", "") or "\n".join(f"- {k}성: {v}" for k, v in (p.get("skillLevels") or {}).items())
        entry["skills"] = [{"slot": "기타", "name": p["skillName"], "cooldown": "", "target": p.get("skillTarget", "") or "",
                            "desc": desc, "transcend": ""}]
        entry["notes"] = (entry["notes"] + "\n" if entry["notes"] else "") + SOURCE_NOTE
        pet_filled += 1

json.dump(ours, open(OUR_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

rings_path = os.path.join(SRC_DIR, "data_rings.json")
if os.path.exists(rings_path):
    rings = strip_text(json.load(open(rings_path, encoding="utf-8")))
    out = os.path.join(os.path.dirname(os.path.abspath(OUR_PATH)), "rings_data.json")
    json.dump(rings, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"반지 {len(rings)}개 -> {out}")
print(f"영웅 추가 {added}, 스킬 채움 {filled} / 펫 추가 {pet_added}, 스킬 채움 {pet_filled} / 전체 {len(ours)}")
