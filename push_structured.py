"""
guide_structured.json의 카운터 카드 데이터(heroes, difficulty, avoid, general_tips, counters)를
배포된 사이트의 공격 가이드에 반영하는 스크립트.

사이트의 현재 덱 내용(기존 글 필드)을 먼저 받아온 뒤 카드 필드만 더해서 PUT 하므로,
그 사이 사이트에서 수정된 글 내용을 덮어쓰지 않는다. 사이트에 없는 덱은 새로 만든다.

사용법: python push_structured.py          (실제 반영)
        python push_structured.py --dry-run (무엇이 바뀌는지만 출력)
"""

import getpass
import json
import sys
from urllib.parse import quote

import requests

SITE_URL = "https://senabot-production.up.railway.app"
LEGACY_FIELDS = ("counter_decks", "priority_note", "equipment", "notes", "images")
STRUCTURED_FIELDS = ("heroes", "difficulty", "avoid", "general_tips", "counters")


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    with open("guide_structured.json", "r", encoding="utf-8") as f:
        structured: dict = json.load(f)

    current: dict = requests.get(f"{SITE_URL}/guide", timeout=30).json()["guide_data"]

    username = password = ""
    if not dry_run:
        username = input("아이디: ")
        password = getpass.getpass("비밀번호: ")

    ok = fail = 0
    for deck_name, cards in structured.items():
        base = current.get(deck_name)
        is_new = base is None
        if is_new:
            base = {f: cards.get(f) for f in LEGACY_FIELDS if cards.get(f) is not None}
        payload = {
            "counter_decks": base.get("counter_decks") or [],
            "priority_note": base.get("priority_note", ""),
            "equipment": base.get("equipment", ""),
            "notes": base.get("notes", ""),
            "images": base.get("images") or [],
        }
        payload.update({f: cards.get(f) for f in STRUCTURED_FIELDS if cards.get(f) is not None})

        label = "새 덱" if is_new else "카드 추가"
        if dry_run:
            print(f"[{label}] {deck_name} - 카운터 {len(payload.get('counters', []))}개")
            continue

        payload.update({"username": username, "password": password})
        res = requests.put(f"{SITE_URL}/guide/{quote(deck_name, safe='')}", json=payload, timeout=30)
        if res.ok:
            ok += 1
            print(f"[성공·{label}] {deck_name}")
        else:
            fail += 1
            print(f"[실패] {deck_name} - {res.status_code}: {res.text}")
            if res.status_code == 403:
                print("로그인 정보가 올바르지 않아 중단합니다.")
                break

    if not dry_run:
        print(f"\n완료: 성공 {ok}개, 실패 {fail}개")


if __name__ == "__main__":
    main()
