"""senareview 공개 영웅/펫 데이터에서 '게임 화면에 표시되는 텍스트'만 골라 우리 heroes.json에 합친다.
내부 계수·모션·숨은 확률(클라이언트 추출값)과 이미지는 가져오지 않는다.
이미 스킬이 들어 있는 영웅(길드에서 직접 입력한 것)은 덮어쓰지 않는다.

사용법 (새 영웅이 나왔을 때):
  mkdir -p /tmp/sr && cd /tmp/sr
  curl -sS -o data_heroes.json https://senareview.com/data/heroes.json
  curl -sS -o data_pets.json https://senareview.com/data/pets.json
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
    if not entry["skills"] and p.get("skillName"):
        desc = p.get("skillEffect", "") or "\n".join(f"- {k}성: {v}" for k, v in (p.get("skillLevels") or {}).items())
        entry["skills"] = [{"slot": "기타", "name": p["skillName"], "cooldown": "", "target": p.get("skillTarget", "") or "",
                            "desc": desc, "transcend": ""}]
        entry["notes"] = (entry["notes"] + "\n" if entry["notes"] else "") + SOURCE_NOTE
        pet_filled += 1

json.dump(ours, open(OUR_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"영웅 추가 {added}, 스킬 채움 {filled} / 펫 추가 {pet_added}, 스킬 채움 {pet_filled} / 전체 {len(ours)}")
