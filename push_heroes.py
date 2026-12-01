"""
heroes.json(영웅 도감)을 배포된 사이트에 반영하는 스크립트.

사이트에 없는 영웅·펫은 추가하고, 사이트에 있더라도 스킬이 비어 있으면 채운다.
수치 데이터(raw)는 로컬 값과 다르면 항상 갱신한다.
길드원이 사이트에서 직접 입력·수정한 스킬 설명·칭호·사진 등은 건드리지 않는다.

사용법: python push_heroes.py          (실제 반영)
        python push_heroes.py --dry-run (무엇이 바뀌는지만 출력)
"""

import getpass
import json
import sys
from urllib.parse import quote

import requests

SITE_URL = "https://senabot-production.up.railway.app"
FIELDS = ("kind", "title", "grade", "type", "aliases", "skills", "notes", "image", "raw")


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    with open("heroes.json", "r", encoding="utf-8") as f:
        local: dict = json.load(f)
    current: dict = requests.get(f"{SITE_URL}/heroes", timeout=30).json().get("heroes", {})

    def label(name: str, h: dict) -> str:
        if name not in current:
            return "추가"
        if not current[name].get("skills") and h.get("skills"):
            return "스킬 채움"
        if h.get("raw") and current[name].get("raw") != h.get("raw"):
            return "수치 갱신"
        return ""

    targets = [(name, label(name, h)) for name, h in local.items() if label(name, h)]
    print(f"반영 대상 {len(targets)}개 (사이트 {len(current)}개 / 로컬 {len(local)}개)")
    if dry_run:
        for name, label in targets:
            print(f"[{label}] {name}")
        return

    username = input("아이디: ")
    password = getpass.getpass("비밀번호: ")
    ok = fail = 0
    for name, label in targets:
        h = dict(local[name])
        if name in current:  # 사이트 쪽 스킬·칭호·줄임말·사진 등 기존 값은 살린다
            if current[name].get("skills"):
                h["skills"] = current[name]["skills"]
            for key in ("title", "grade", "type", "notes", "image"):
                h[key] = current[name].get(key) or h.get(key, "")
            h["aliases"] = sorted(set(current[name].get("aliases", [])) | set(h.get("aliases", [])))
        payload = {k: h.get(k) for k in FIELDS if h.get(k) is not None}
        payload.update({"username": username, "password": password})
        res = requests.put(f"{SITE_URL}/heroes/{quote(name, safe='')}", json=payload, timeout=30)
        if res.ok:
            ok += 1
        else:
            fail += 1
            print(f"[실패] {name} - {res.status_code}: {res.text}")
            if res.status_code == 403:
                print("로그인 정보가 올바르지 않아 중단합니다.")
                break
    print(f"완료: 성공 {ok}개, 실패 {fail}개")


if __name__ == "__main__":
    main()
