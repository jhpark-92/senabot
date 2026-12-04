"""
세나봇(길드전 가이드 챗봇) 백엔드 서버

주요 기능:
1. 정적 파일(index.html) 제공
2. 가이드 데이터 조회 / 수정 / 추가 / 삭제 (공격 가이드 / 방어 가이드)
3. 챗봇 대화 (Gemini + MCP 연동은 chat_logic.py에서 처리)
4. 회원가입 / 로그인 / 관리자 승인
5. 관리자용 회원 관리 (전체 조회, 삭제)
6. 공유 메모장
7. 레이드 공략 (강림 / 파괴신 / 돌발레이드)
8. 통합 수정 이력 ("정정 내역" 탭) — 덱 수정/추가/삭제, 메모, 레이드 저장을 전부 기록
9. 활동 로그 ("사용자 관리" 탭) — 로그인/챗봇 질문/저장 작업 전부 기록, 60일 지난 로그는 자동 정리
10. Railway Volume(영구 저장소) 대응
11. 공지사항 및 첨부파일 업로드 지원
"""

import os
import json
import shutil
import hashlib
import secrets
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, File, UploadFile, Form, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from chat_logic import ask
from guide_merge import apply_migration

app = FastAPI()

KST = ZoneInfo("Asia/Seoul")


def now_kst() -> str:
    """한국 시간(KST) 기준 현재 시각 문자열. Railway 서버는 기본 UTC라 명시적으로 변환해야 함."""
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


# =========================================================
# 영구 저장 경로 설정 (Railway Volume 대응)
#
# 로컬 개발 환경: DATA_DIR 환경변수가 없으므로 현재 폴더(".")를 그대로 사용
# 배포 환경(Railway): DATA_DIR=/data 로 설정해서, 재배포해도 안 사라지는
#                      Volume 경로에 사용자 데이터를 저장
#
# 주의: Volume 연결 이후에는 git push로 데이터 파일(guide_data.json 등)을
#       바꿔도 서비스에 자동 반영되지 않는다 (ensure_data_files가 최초 1회만
#       복사하기 때문). 데이터 갱신은 반드시 API(POST/PUT/DELETE 엔드포인트)를
#       통해 반영해야 한다.
# =========================================================

DATA_DIR = os.environ.get("DATA_DIR", ".")


def path(filename: str) -> str:
    """데이터 파일명을 실제 저장 경로(DATA_DIR 기준)로 변환"""
    return os.path.join(DATA_DIR, filename)


def merge_hero_seed():
    """
    저장소의 heroes.json(영웅 도감 원천 데이터)을 Volume의 heroes.json에 합친다.
    Volume에 이미 파일이 있으면 위의 복사가 건너뛰어지므로, 배포마다 여기서 채운다.
    - Volume에 없는 영웅·펫은 추가
    - 스킬이 비어 있으면 저장소 스킬로 채움
    - 수치 데이터(raw)는 저장소 값으로 갱신
    - 사이트에서 직접 고친 스킬·칭호·사진·메모는 유지, 줄임말은 합침
    """
    seed_path, dest = "heroes.json", path("heroes.json")
    if not os.path.exists(seed_path) or os.path.abspath(seed_path) == os.path.abspath(dest):
        return
    with open(seed_path, "r", encoding="utf-8") as f:
        seed = json.load(f)
    with open(dest, "r", encoding="utf-8") as f:
        current = json.load(f)
    changed = False
    for name, hero in seed.items():
        cur = current.get(name)
        if cur is None:
            current[name] = hero
            changed = True
            continue
        if not cur.get("skills") and hero.get("skills"):
            cur["skills"] = hero["skills"]
            changed = True
        if hero.get("raw") and cur.get("raw") != hero["raw"]:
            cur["raw"] = hero["raw"]
            changed = True
        if "senareview" in (cur.get("notes") or ""):   # 예전에 붙인 출처 메모 제거
            cur["notes"] = hero.get("notes", "")
            changed = True
        for key in ("title", "grade", "type", "kind"):
            if not cur.get(key) and hero.get(key):
                cur[key] = hero[key]
                changed = True
        aliases = sorted(set(cur.get("aliases", [])) | set(hero.get("aliases", [])))
        if aliases != cur.get("aliases", []):
            cur["aliases"] = aliases
            changed = True
    if changed:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)


def merge_gw_seed():
    """
    git에 넣어 둔 길드전 전적·아이콘 사전 시드(영상 분석 결과)를 Volume 데이터에 합친다.
    전적은 vkey(영상·판 표시), 아이콘은 id가 이미 있으면 건너뛰어서 여러 번 배포해도 한 번만 들어간다.
    """
    for seed_name, dest_name, key in (("gw_records_seed.json", "gw_records.json", "vkey"), ("gw_icons_seed.json", "gw_icons.json", "id")):
        if not os.path.exists(seed_name):
            continue
        try:
            with open(seed_name, "r", encoding="utf-8") as f:
                seed = json.load(f)
            dest = path(dest_name)
            data = []
            if os.path.exists(dest):
                with open(dest, "r", encoding="utf-8") as f:
                    data = json.load(f)
            have = {x.get(key) for x in data if x.get(key)}
            new = [x for x in seed if x.get(key) and x[key] not in have]
            if new:
                data.extend(new)
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                print(f"[gw seed] {dest_name}: {len(new)}개 추가")
        except Exception as e:
            print(f"[gw seed] {seed_name} 합치기 실패: {e}")


def apply_gw_fixes():
    """
    잘못 붙인 아이콘 이름 바로잡기(gw_fixes_seed.json): 지정한 판(vkey)의 해당 칸 영웅과,
    사전에서 같은 아이콘(특징값이 가까운 것)의 이름을 바꾼다. 적용한 수정 id는 기록해서 한 번만.
    """
    if not os.path.exists("gw_fixes_seed.json"):
        return
    try:
        with open("gw_fixes_seed.json", "r", encoding="utf-8") as f:
            fixes = json.load(f)
        done_path = path("gw_fixes_applied.json")
        done = json.load(open(done_path, encoding="utf-8")) if os.path.exists(done_path) else []
        todo = [x for x in fixes if x.get("id") not in done]
        if not todo:
            return
        def _load(name):   # 서버 시작 중이라 아래쪽 load_gw_* 함수가 아직 없음 → 파일 직접
            fp = path(name)
            return json.load(open(fp, encoding="utf-8")) if os.path.exists(fp) else []
        recs = _load("gw_records.json")
        icons = _load("gw_icons.json")
        by_vkey = {r.get("vkey"): r for r in recs if r.get("vkey")}
        for fx in todo:
            n_rec = n_ic = 0
            for rf in fx.get("records", []):
                r = by_vkey.get(rf["vkey"])
                if r and rf["side"] in ("attack", "defense") and rf["idx"] < len(r[rf["side"]]) and r[rf["side"]][rf["idx"]] == rf["from"]:
                    r[rf["side"]][rf["idx"]] = rf["to"]
                    n_rec += 1
            for st in fx.get("set", []):     # 판에 항목 채우기 (예: 우리 쪽·라운드). 이미 값이 있으면 그대로
                for r in recs:
                    if st["vkey_has"] in (r.get("vkey") or "") and any(not r.get(k) for k in st["fields"]):
                        for k, v in st["fields"].items():
                            if not r.get(k):
                                r[k] = v
                        n_rec += 1
            for icf in fx.get("icons", []):
                refs = [[v / 25 for v in vec] for vec in icf["vecs"]]
                for ic in icons:
                    if ic.get("hero") != icf["from"] or len(ic.get("vec", [])) != len(refs[0]):
                        continue
                    v = [x / 25 for x in ic["vec"]]
                    if min(sum((a - b) ** 2 for a, b in zip(v, ref)) / len(v) for ref in refs) < icf.get("th", 0.35):
                        ic["hero"] = icf["to"]
                        n_ic += 1
            for ad in fx.get("add_icons", []):     # 아이콘 사전에 새 아이콘 추가 (같은 특징이 이미 있으면 건너뜀)
                if not any(ic.get("vec") == ad["vec"] for ic in icons):
                    icons.append({"id": ad.get("id") or secrets.token_hex(6), "hero": ad["hero"], "vec": ad["vec"], "thumb": ad.get("thumb", ""),
                                  "created_by": "fix", "created_at": now_kst()})
                    n_ic += 1
            print(f"[gw fix] {fx['id']}: 전적 {n_rec}칸, 아이콘 {n_ic}개 수정")
            done.append(fx["id"])
        with open(path("gw_records.json"), "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=1)
        with open(path("gw_icons.json"), "w", encoding="utf-8") as f:
            json.dump(icons, f, ensure_ascii=False)
        with open(done_path, "w", encoding="utf-8") as f:
            json.dump(done, f)
    except Exception as e:
        print(f"[gw fix] 실패: {e}")


def merge_guide_seed():
    """
    저장소의 guide_structured.json(카운터 카드 데이터)을 Volume의 guide_data.json에 합친다.
    - Volume에 없는 덱은 새로 만듦(글 필드는 빈 값 또는 시드 값)
    - 덱이 있어도 카운터 카드가 아직 없으면 카드 필드(heroes·difficulty·avoid·general_tips·counters)만 채움
    - 이미 카드가 있는 덱(사이트에서 편집했을 수 있음)과 기존 글 필드는 건드리지 않음
    """
    seed_path, dest = "guide_structured.json", path("guide_data.json")
    if not os.path.exists(seed_path) or not os.path.exists(dest):
        return
    with open(seed_path, "r", encoding="utf-8") as f:
        seed = json.load(f)
    with open(dest, "r", encoding="utf-8") as f:
        current = json.load(f)
    legacy = {"counter_decks": [], "priority_note": "", "equipment": "", "notes": "", "images": []}
    structured = ("heroes", "difficulty", "avoid", "general_tips", "counters")
    changed = False
    for deck_name, cards in seed.items():
        deck = current.get(deck_name)
        if deck is None:
            deck = {k: cards.get(k, v) for k, v in legacy.items()}
            current[deck_name] = deck
            changed = True
        if deck.get("counters"):
            continue
        for key in structured:
            if cards.get(key) is not None:
                deck[key] = cards[key]
                changed = True
    if changed:
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)


def run_guide_migrations():
    """
    guide_migrations/*.json 에 정의된 공격 가이드 정리(덱 이름 통일, 같은 덱 합치기)를
    Volume의 guide_data.json 에 1회만 적용한다.
    - 적용 기록: guide_migrations_applied.json (같은 마이그레이션은 다시 적용하지 않음)
    - 적용 직전 원본을 guide_data_backup_<마이그레이션id>.json 으로 백업
    - 실제 합치기 로직은 guide_merge.py (배포 순간의 최신 데이터에 그대로 적용됨)
    """
    mig_dir = "guide_migrations"
    dest = path("guide_data.json")
    if not os.path.isdir(mig_dir) or not os.path.exists(dest):
        return
    applied_path = path("guide_migrations_applied.json")
    applied = {}
    if os.path.exists(applied_path):
        with open(applied_path, "r", encoding="utf-8") as f:
            applied = json.load(f)
    heroes_path = path("heroes.json") if os.path.exists(path("heroes.json")) else "heroes.json"
    with open(heroes_path, "r", encoding="utf-8") as f:
        heroes_dex = json.load(f)

    for fname in sorted(os.listdir(mig_dir)):
        if not fname.endswith(".json") or fname.startswith("preview"):
            continue
        with open(os.path.join(mig_dir, fname), "r", encoding="utf-8") as f:
            migration = json.load(f)
        mig_id = migration.get("id")
        if not mig_id or mig_id in applied:
            continue
        with open(dest, "r", encoding="utf-8") as f:
            guide = json.load(f)
        shutil.copy(dest, path(f"guide_data_backup_{mig_id}.json"))
        new_guide, log = apply_migration(guide, migration, heroes_dex)
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(new_guide, f, ensure_ascii=False, indent=2)
        applied[mig_id] = {"applied_at": now_kst(), "decks_before": len(guide), "decks_after": len(new_guide), "log": log}
        with open(applied_path, "w", encoding="utf-8") as f:
            json.dump(applied, f, ensure_ascii=False, indent=2)
        print(f"[가이드 정리] {mig_id}: 방어덱 {len(guide)}개 -> {len(new_guide)}개, 변경 {len(log)}건")


def ensure_data_files():
    """
    서버 시작 시 1회 실행.
    Volume이 비어있는 첫 배포라면, git에 커밋되어 있던 루트의 초기 데이터를
    Volume 경로로 복사해서 채워준다. 이미 파일이 있으면 건드리지 않는다.
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(path("uploads"), exist_ok=True)  # 업로드된 파일을 저장할 폴더 추가
    
    defaults = {
        "guide_data.json": {},
        "defense_data.json": {},  # 방어 가이드 데이터 추가
        "history.json": [],
        "users.json": {},
        "memo.json": {"content": ""},
        "activity_log.json": [],
        "raid_data.json": {
            "강림": {
                "type": "list",
                "bosses": {"태오": "", "카일": "", "연희": "", "카르마": ""},
            },
            "파괴신": {
                "type": "single",
                "content": "",
            },
            "돌발레이드": {
                "type": "list",
                "bosses": {"칼리스트라": "", "아스트레아": "", "레오니드": ""},
            },
        },
        "notices.json": [],
        "heroes.json": {},
        "calculator_data.json": {},
        "gw_records.json": [],
        "gw_icons.json": [],
    }
    for filename, empty_value in defaults.items():
        dest = path(filename)
        if not os.path.exists(dest):
            if os.path.exists(filename):
                # 루트에 기존 파일(git으로 배포된 초기 데이터)이 있으면 그대로 복사
                shutil.copy(filename, dest)
            else:
                # 아무 데이터도 없으면 빈 값으로 새로 생성
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump(empty_value, f, ensure_ascii=False, indent=2)

    merge_hero_seed()
    merge_gw_seed()
    apply_gw_fixes()
    run_guide_migrations()   # 덱 이름 정리/중복 합치기 (시드 병합보다 먼저 — 옛 이름 덱이 되살아나지 않게)
    merge_guide_seed()

    # ---- 1회성 마이그레이션: 예전 deck_history.json -> 새 history.json ----
    # history.json이 비어있는 상태에서, 예전 형식의 deck_history.json이
    # 남아있으면(Volume 안에 예전 데이터가 있으면) 새 통합 형식으로 변환해서 합친다.
    old_deck_history_path = path("deck_history.json")
    history_path = path("history.json")

    if os.path.exists(old_deck_history_path):
        with open(history_path, "r", encoding="utf-8") as f:
            current_history = json.load(f)

        if not current_history:  # 아직 새 이력이 하나도 안 쌓인 상태일 때만 마이그레이션
            with open(old_deck_history_path, "r", encoding="utf-8") as f:
                old_entries = json.load(f)

            migrated = []
            for entry in old_entries:
                migrated.append({
                    "type": "deck",
                    "target": entry.get("deck_name", "알 수 없음"),
                    "username": entry.get("username", ""),
                    "timestamp": entry.get("timestamp", ""),
                    "before": entry.get("before"),
                    "after": entry.get("after"),
                })

            with open(history_path, "w", encoding="utf-8") as f:
                json.dump(migrated, f, ensure_ascii=False, indent=2)

            print(f"[마이그레이션] deck_history.json {len(migrated)}건을 history.json으로 이전 완료")


ensure_data_files()


# =========================================================
# 비밀번호 / 로그인 관련 유틸리티
# =========================================================

# 회원 승인/관리 기능에 쓰이는 "관리자 비밀번호" (일반 로그인 비밀번호와는 별개)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "changeme_admin")


USERNAME_RE = re.compile(r"[0-9A-Za-z가-힣_\-]{2,20}")
LOGIN_FAILS: dict[str, list[float]] = {}    # 아이디 → 최근 로그인 실패 시각 (서버 메모리, 재시작하면 비움)
LOGIN_MAX_FAILS, LOGIN_LOCK_SEC = 5, 600     # 10분 안에 5번 틀리면 10분 잠금


def hash_password(password: str, salt: str = None):
    """
    비밀번호를 평문으로 저장하지 않기 위한 해시 처리.
    salt(솔트)를 랜덤하게 생성해서 같은 비밀번호라도 저장값이 서로 다르게 만든다.
    """
    if salt is None:
        salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000).hex()
    return hashed, salt


def verify_password_hash(password: str, salt: str, hashed: str) -> bool:
    """로그인 시 입력한 비밀번호가 저장된 해시와 일치하는지 확인"""
    check, _ = hash_password(password, salt)
    return check == hashed


def check_login(username: str, password: str):
    """
    아이디+비밀번호가 실제 승인된 회원 계정인지 확인.
    덱 수정/추가/삭제, 메모 저장, 레이드 저장 등
    "로그인한 회원이면 누구나 가능한" 작업에 공통으로 사용.
    """
    fails = [t for t in LOGIN_FAILS.get(username, []) if time.time() - t < LOGIN_LOCK_SEC]
    if len(fails) >= LOGIN_MAX_FAILS:
        raise HTTPException(status_code=429, detail="비밀번호를 여러 번 틀려서 잠시 잠겼습니다. 10분 뒤에 다시 시도해주세요.")
    users = load_users()
    user = users.get(username)
    if not user or not verify_password_hash(password, user["salt"], user["hashed"]):
        LOGIN_FAILS[username] = fails + [time.time()]      # 다른 기능으로 비밀번호를 맞춰 보는 것도 같은 횟수로 막음
        raise HTTPException(status_code=403, detail="로그인 정보가 올바르지 않습니다.")
    if not user.get("approved"):
        raise HTTPException(status_code=403, detail="승인되지 않은 계정입니다.")

def check_admin_login(username: str, password: str):
    """로그인 정보가 유효하고, 그 계정이 admin인지 확인 (관리자 전용 기능 보호용)"""
    check_login(username, password)
    if username != "admin":
        raise HTTPException(status_code=403, detail="관리자 권한이 없습니다.")

# =========================================================
# 데이터 로드/저장 유틸 (가이드 데이터, 방어 데이터)
# =========================================================

def load_guide_data():
    with open(path("guide_data.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def save_guide_data(data):
    with open(path("guide_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_defense_data():
    with open(path("defense_data.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def save_defense_data(data):
    with open(path("defense_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# =========================================================
# 통합 수정 이력 (history.json) — "정정 내역" 탭에 표시됨
#
# 덱 수정 / 덱 추가 / 덱 삭제 / 메모 저장 / 레이드 저장 등
# "실제 데이터가 바뀐" 저장 동작만 기록한다. (활동 전체 로그는 activity_log.json 참고)
# =========================================================

def load_history():
    try:
        with open(path("history.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_history(history):
    with open(path("history.json"), "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)

def add_history_entry(entry_type: str, target: str, username: str, before, after):
    """모든 저장 동작(덱 수정/추가/삭제, 메모, 레이드)에서 공통으로 호출하는 이력 기록 함수"""
    history = load_history()
    history.append({
        "type": entry_type,
        "target": target,
        "username": username,
        "timestamp": now_kst(),
        "before": before,
        "after": after,
    })
    save_history(history)

# =========================================================
# 활동 로그 (activity_log.json) — "사용자 관리" 탭에서 admin이 조회
#
# 로그인 / 챗봇 질문 / 저장 작업(덱·메모·레이드) 등 "누가 언제 무엇을 했는지"를
# history.json보다 더 넓은 범위로 기록한다 (로그인, 챗봇 질문까지 포함).
# 60일이 지난 로그는 새 로그가 추가될 때마다 자동으로 정리된다.
# =========================================================

LOG_RETENTION_DAYS = 60

def load_activity_log():
    try:
        with open(path("activity_log.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_activity_log(logs):
    with open(path("activity_log.json"), "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)

def cleanup_old_logs(logs, days: int = LOG_RETENTION_DAYS):
    """timestamp가 days일보다 오래된 로그를 제거. 형식이 깨진 로그는 안전하게 유지."""
    cutoff = datetime.now(KST) - timedelta(days=days)
    kept = []
    for log in logs:
        try:
            log_time = datetime.strptime(log["timestamp"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
            if log_time >= cutoff:
                kept.append(log)
        except (ValueError, KeyError):
            kept.append(log)
    return kept

def add_activity_log(log_type: str, username: str, detail: str = ""):
    """로그인/챗봇 질문/저장 작업 등 모든 활동을 기록. 기록할 때마다 60일 지난 로그를 함께 정리."""
    logs = load_activity_log()
    logs.append({
        "type": log_type,
        "username": username,
        "timestamp": now_kst(),
        "detail": detail,
    })
    logs = cleanup_old_logs(logs)
    save_activity_log(logs)

# =========================================================
# 회원 정보, 공유 메모장, 레이드 공략 로드/저장
# =========================================================

def load_users():
    with open(path("users.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def save_users(users):
    with open(path("users.json"), "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False, indent=2)

def load_memo():
    try:
        with open(path("memo.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"content": ""}

def save_memo(data):
    with open(path("memo.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# =========================================================
# 레이드 공략 (raid_data.json) — 강림 / 파괴신 / 돌발레이드
#
# 구조 예시:
# {
#   "강림": {"type": "list", "bosses": {"태오": "내용...", "카일": "", ...}},
#   "파괴신": {"type": "single", "content": "내용..."},
#   "돌발레이드": {"type": "list", "bosses": {"칼리스트라": "", ...}}
# }
#
# type이 "list"면 보스별로 따로 관리, "single"이면 카테고리 전체가 텍스트 하나
# =========================================================

def load_raid_data():
    with open(path("raid_data.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def save_raid_data(data):
    with open(path("raid_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# =========================================================
# 요청/응답 형태 정의 (Pydantic 모델)
# =========================================================

class ChatRequest(BaseModel):
    message: str
    username: str = ""  # 활동 로그에 "누가 물어봤는지" 기록하기 위해 사용 (없어도 동작은 함)

# ---- 공격 덱 ----
class CounterEquipment(BaseModel):
    """카운터 조합 안의 영웅 한 명의 장비 세팅"""
    hero: str = ""
    setting: str = ""
    ring: str = ""

class SkillStep(BaseModel):
    hero: str = ""
    slot: str = ""                # "1" / "2" / "3"

class CounterDeck(BaseModel):
    """방어덱 하나를 잡는 공격 조합(카운터) 한 개. 화면에서는 순위 카드 하나로 표시"""
    name: str = ""
    short: str = ""
    heroes: list[str] = []
    rank: int = 1
    rank_label: str = ""
    pet: str = ""
    formation: str = ""
    skill_order: str = ""
    speed: str = ""
    equipment: list[CounterEquipment] = []
    tips: list[str] = []
    formation_type: str = ""                  # 기본/공격/방어/보호/밸런스 진형
    positions: dict[str, str] = {}            # 영웅 → "F"(전열) / "B"(후열)
    speeds: dict[str, str] = {}               # 영웅 → 추천 속공
    speed_order: list[str] = []               # 속공 순서
    skill_seq: list[list[SkillStep]] = []     # 스킬 순서 (여러 줄이면 '또는')

# 구조화 필드(heroes ~ general_tips)는 None이면 기존 값을 유지한다.
# (구조화 필드를 모르는 예전 화면/스크립트가 저장해도 카드 데이터가 지워지지 않도록)
STRUCTURED_FIELDS = ("heroes", "difficulty", "avoid", "counters", "general_tips")

class DeckUpdate(BaseModel):
    """기존 덱 하나를 통째로 수정할 때 사용"""
    counter_decks: list[str]
    priority_note: str = ""
    equipment: str = ""
    notes: str = ""
    images: list[str] = []
    heroes: list[str] | None = None
    difficulty: str | None = None
    avoid: list[str] | None = None
    counters: list[CounterDeck] | None = None
    general_tips: list[str] | None = None
    username: str
    password: str

class DeckCreate(BaseModel):
    """새 덱을 처음부터 등록할 때 사용 (덱 이름을 body에 포함)"""
    deck_name: str
    counter_decks: list[str] = []
    priority_note: str = ""
    equipment: str = ""
    notes: str = ""
    images: list[str] = []
    heroes: list[str] | None = None
    difficulty: str | None = None
    avoid: list[str] | None = None
    counters: list[CounterDeck] | None = None
    general_tips: list[str] | None = None
    username: str
    password: str

def merge_structured_fields(body: BaseModel, before: dict, after: dict) -> None:
    """요청에 들어온 구조화 필드는 반영하고, 빠진 필드는 기존 값을 그대로 둔다."""
    data = body.model_dump()
    for key in STRUCTURED_FIELDS:
        if data.get(key) is not None:
            after[key] = data[key]
        elif key in before:
            after[key] = before[key]

class DeckDelete(BaseModel):
    """덱 삭제 시 인증 정보만 필요 (덱 이름은 URL 경로에 포함)"""
    username: str
    password: str

# ---- 방어 덱 (카운터 조합 없음) ----
class DefenseUpdate(BaseModel):
    priority_note: str = ""
    equipment: str = ""
    notes: str = ""
    username: str
    password: str

class DefenseCreate(BaseModel):
    deck_name: str
    priority_note: str = ""
    equipment: str = ""
    notes: str = ""
    username: str
    password: str

# ---- 기타 공통 ----
class SignupRequest(BaseModel):
    username: str
    password: str

class LoginRequest(BaseModel):
    username: str
    password: str
    auto: bool = False          # 저장된 정보로 자동 로그인(새로고침 등) — 로그인 기록은 남기지 않고 마지막 접속만 갱신

class PasswordChange(BaseModel):
    username: str
    password: str
    new_password: str

class UserAction(BaseModel):
    admin_username: str
    password: str
    username: str
    action: str                 # approve / reject / suspend / unsuspend / reset_password / note / delete
    value: str = ""             # note 내용

class ApproveRequest(BaseModel):
    username: str
    password: str
    admin_username: str

class RevokeRequest(BaseModel):
    username: str
    password: str
    admin_username: str

class MemoUpdate(BaseModel):
    content: str
    username: str
    password: str

class RaidUpdate(BaseModel):
    boss: str | None = None   # "list" 타입 카테고리일 때만 사용 (예: "태오")
    content: str
    images: list[str] | None = None  # 사진 URL 목록 (single: 파괴신 / list: 해당 보스). None이면 기존 사진 유지
    username: str
    password: str


# =========================================================
# 정적 파일 / 메인 페이지
# =========================================================

@app.get("/")
def read_index():
    """루트 접속 시 프론트엔드(index.html) 반환"""
    return FileResponse("static/index.html")

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory=path("uploads")), name="uploads")

# 영웅 일러스트(네이버 라운지 아카이브): assets/naver_lounge/<영웅|각성|펫|장신구>/<이름>/thumbnail.jpg·illust.jpg
HERO_ART_DIR = "assets/naver_lounge"
if os.path.isdir(HERO_ART_DIR):
    app.mount("/hero-art-files", StaticFiles(directory=HERO_ART_DIR), name="hero_art")
HERO_ART_ALIASES = {"오공": "손오공"}   # 도감·덱 이름과 폴더 이름이 다른 경우


def build_hero_art_index() -> dict:
    """이름 → {thumb, illust, awakened_thumb, awakened_illust}. 띄어쓰기 없는 이름·마지막 단어로도 찾을 수 있게 등록."""
    from urllib.parse import quote
    index: dict = {}

    def url(cat: str, name: str, file: str) -> str | None:
        f = os.path.join(HERO_ART_DIR, cat, name, file)
        return f"/hero-art-files/{quote(cat)}/{quote(name)}/{file}" if os.path.exists(f) else None

    for cat, prefix in (("영웅", ""), ("펫", ""), ("각성", "awakened_")):
        base = os.path.join(HERO_ART_DIR, cat)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if not os.path.isdir(os.path.join(base, name)):
                continue
            entry = {f"{prefix}thumb": url(cat, name, "thumbnail.jpg"), f"{prefix}illust": url(cat, name, "illust.jpg")}
            keys = {name, name.replace(" ", ""), name.split(" ")[-1]}
            keys |= {k for k, v in HERO_ART_ALIASES.items() if v == name}
            for k in keys:
                index.setdefault(k, {}).update({kk: vv for kk, vv in entry.items() if vv})
    return index


HERO_ART_INDEX = build_hero_art_index()


@app.get("/hero-art")
def get_hero_art():
    """영웅·펫 이름별 일러스트 경로."""
    return HERO_ART_INDEX


# =========================================================
# 공격 가이드 조회 / 수정 / 추가 / 삭제
# =========================================================

@app.get("/guide")
def get_guide():
    """전체 공격 가이드 데이터를 반환. 인증 불필요 (조회는 누구나 가능)."""
    return {"guide_data": load_guide_data()}

@app.put("/guide/{deck_name}")
def update_deck(deck_name: str, update: DeckUpdate):
    """기존 공격 덱 하나의 정보를 통째로 덮어씀."""
    check_login(update.username, update.password)
    guide_data = load_guide_data()
    before = guide_data.get(deck_name, {})

    after = {
        "counter_decks": update.counter_decks,
        "priority_note": update.priority_note,
        "equipment": update.equipment,
        "notes": update.notes,
        "images": update.images,
    }
    merge_structured_fields(update, before, after)
    guide_data[deck_name] = after
    save_guide_data(guide_data)

    add_history_entry("deck", deck_name, update.username, before, after)
    add_activity_log("save", update.username, f"공격 덱 수정: {deck_name}")
    return {"message": f"{deck_name} 정보가 수정되었습니다."}

@app.post("/guide")
def create_deck(body: DeckCreate):
    """완전히 새로운 공격 덱을 목록에 처음 등록."""
    check_login(body.username, body.password)
    guide_data = load_guide_data()
    if body.deck_name in guide_data:
        raise HTTPException(status_code=400, detail="이미 존재하는 덱 이름입니다.")
    if body.heroes and len(body.heroes) >= 3:
        same = [n for n, d in guide_data.items() if set(d.get("heroes") or []) == set(body.heroes)]
        if same:
            raise HTTPException(status_code=400, detail=f"같은 영웅 구성의 덱이 이미 있습니다: {same[0]} (그 덱에 카운터를 추가해주세요)")

    after = {
        "counter_decks": body.counter_decks,
        "priority_note": body.priority_note,
        "equipment": body.equipment,
        "notes": body.notes,
        "images": body.images,
    }
    merge_structured_fields(body, {}, after)
    guide_data[body.deck_name] = after
    save_guide_data(guide_data)

    add_history_entry("deck_create", body.deck_name, body.username, None, after)
    add_activity_log("save", body.username, f"공격 덱 추가: {body.deck_name}")
    return {"message": f"{body.deck_name} 덱이 추가되었습니다."}

ALLOWED_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024

@app.post("/guide-image")
async def upload_guide_image(
    username: str = Form(...),
    password: str = Form(...),
    file: UploadFile = File(...),
):
    """공격 가이드에 첨부할 이미지 업로드. 저장된 URL을 반환 (덱 저장 시 images에 포함)."""
    check_login(username, password)
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="이미지 파일(jpg, png, gif, webp)만 업로드할 수 있습니다.")
    data = await file.read()
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="이미지는 10MB 이하만 업로드할 수 있습니다.")
    filename = f"guide_{secrets.token_hex(8)}.{ext}"
    with open(path(os.path.join("uploads", filename)), "wb") as f:
        f.write(data)
    return {"url": f"/uploads/{filename}"}

@app.delete("/guide/{deck_name}")
def delete_deck(deck_name: str, body: DeckDelete):
    """공격 덱을 완전히 삭제."""
    check_login(body.username, body.password)
    guide_data = load_guide_data()
    if deck_name not in guide_data:
        raise HTTPException(status_code=404, detail="존재하지 않는 덱입니다.")

    before = guide_data[deck_name]
    del guide_data[deck_name]
    save_guide_data(guide_data)

    add_history_entry("deck_delete", deck_name, body.username, before, None)
    add_activity_log("save", body.username, f"공격 덱 삭제: {deck_name}")
    return {"message": f"{deck_name} 덱이 삭제되었습니다."}


# =========================================================
# 방어 가이드 조회 / 수정 / 추가 / 삭제
# =========================================================

@app.get("/defense")
def get_defense():
    """방어 가이드 데이터를 반환."""
    return {"defense_data": load_defense_data()}

@app.put("/defense/{deck_name}")
def update_defense(deck_name: str, update: DefenseUpdate):
    """방어 덱 하나를 통째로 덮어씀."""
    check_login(update.username, update.password)
    defense_data = load_defense_data()
    before = defense_data.get(deck_name, {})

    after = {
        "priority_note": update.priority_note,
        "equipment": update.equipment,
        "notes": update.notes,
    }
    defense_data[deck_name] = after
    save_defense_data(defense_data)

    add_history_entry("defense", deck_name, update.username, before, after)
    add_activity_log("save", update.username, f"방어 덱 수정: {deck_name}")
    return {"message": f"{deck_name} 방어 배치가 수정되었습니다."}

@app.post("/defense")
def create_defense(body: DefenseCreate):
    """새로운 방어 덱 등록."""
    check_login(body.username, body.password)
    defense_data = load_defense_data()
    if body.deck_name in defense_data:
        raise HTTPException(status_code=400, detail="이미 존재하는 방어 덱 이름입니다.")

    after = {
        "priority_note": body.priority_note,
        "equipment": body.equipment,
        "notes": body.notes,
    }
    defense_data[body.deck_name] = after
    save_defense_data(defense_data)

    add_history_entry("defense_create", body.deck_name, body.username, None, after)
    add_activity_log("save", body.username, f"방어 덱 추가: {body.deck_name}")
    return {"message": f"{body.deck_name} 방어 배치가 추가되었습니다."}

@app.delete("/defense/{deck_name}")
def delete_defense(deck_name: str, body: DeckDelete):
    """방어 덱 완전 삭제."""
    check_login(body.username, body.password)
    defense_data = load_defense_data()
    if deck_name not in defense_data:
        raise HTTPException(status_code=404, detail="존재하지 않는 덱입니다.")

    before = defense_data[deck_name]
    del defense_data[deck_name]
    save_defense_data(defense_data)

    add_history_entry("defense_delete", deck_name, body.username, before, None)
    add_activity_log("save", body.username, f"방어 덱 삭제: {deck_name}")
    return {"message": f"{deck_name} 방어 배치가 삭제되었습니다."}


# =========================================================
# 길드전 전적: 공격덱 vs 방어덱 승패 기록
# =========================================================

class GwRecordIn(BaseModel):
    attack: list[str]             # 공격덱 영웅 3명
    defense: list[str]            # 방어덱 영웅 3명
    result: str                   # "win" | "lose" (공격 기준)
    date: str = ""                # YYYY-MM-DD, 비우면 오늘
    vkey: str = ""                # 영상 입력: 같은 영상의 같은 판을 두 번 넣지 않게 하는 표시
    attack_pos: list[str] = []    # 영웅별 위치 "F"(전열) / "B"(후열), attack 순서와 같음 (영상 입력)
    defense_pos: list[str] = []
    ours: str = ""                # 우리 길드 쪽: "attack"(우리 공격 기록) / "defense"(우리 방어 기록) / ""(모름)
    round: str = ""               # 라운드 이름 (예: 8라운드)

class GwRecordsCreate(BaseModel):
    records: list[GwRecordIn]
    source: str = "manual"        # manual | video
    username: str
    password: str

def load_gw_records():
    try:
        with open(path("gw_records.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_gw_records(data):
    with open(path("gw_records.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

def clean_deck(heroes: list[str]) -> list[str]:
    names = [h.strip() for h in heroes if h and h.strip()]
    if len(names) != 3 or len(set(names)) != 3:
        raise HTTPException(status_code=400, detail="덱은 서로 다른 영웅 3명이어야 합니다.")
    return names

@app.get("/gw-records")
def get_gw_records():
    """길드전 전적 전체. 조회는 누구나 가능."""
    return {"records": load_gw_records()}

@app.post("/gw-records")
def add_gw_records(body: GwRecordsCreate):
    """전적 여러 판을 한 번에 추가."""
    check_login(body.username, body.password)
    if not body.records:
        raise HTTPException(status_code=400, detail="추가할 전적이 없습니다.")
    today = datetime.now(KST).strftime("%Y-%m-%d")
    data = load_gw_records()
    have = {r.get("vkey") for r in data if r.get("vkey")}
    added, skipped = [], 0
    for r in body.records:
        if r.vkey and r.vkey in have:
            skipped += 1
            continue
        if r.result not in ("win", "lose"):
            raise HTTPException(status_code=400, detail="결과는 win 또는 lose 입니다.")
        rec = {
            "id": secrets.token_hex(6),
            "attack": clean_deck(r.attack),
            "defense": clean_deck(r.defense),
            "result": r.result,
            "date": r.date or today,
            "source": body.source,
            "created_by": body.username,
            "created_at": now_kst(),
        }
        for key, heroes, pos in (("attack_pos", rec["attack"], r.attack_pos), ("defense_pos", rec["defense"], r.defense_pos)):
            if len(pos) == len(heroes) and all(x in ("F", "B") for x in pos):
                rec[key] = pos
        if r.ours in ("attack", "defense"):
            rec["ours"] = r.ours
        if r.round.strip():
            rec["round"] = r.round.strip()[:30]
        if r.vkey:
            rec["vkey"] = r.vkey
            have.add(r.vkey)
        data.append(rec)
        added.append(rec)
    save_gw_records(data)
    add_activity_log("save", body.username, f"길드전 전적 {len(added)}판 추가" + (" (영상)" if body.source == "video" else ""))
    msg = f"{len(added)}판을 추가했습니다." + (f" 이미 들어간 {skipped}판은 건너뛰었습니다." if skipped else "")
    return {"message": msg, "records": added}

# ---- 영상 입력용 게임 아이콘 사전: 아이콘 특징값 → 영웅 ----
class GwIconIn(BaseModel):
    hero: str
    vec: list[int]                # 아이콘 얼굴 부분 18×14 RGB 정규화 값(×25 정수)
    thumb: str = ""               # 작은 아이콘 이미지 (data:image/jpeg;base64,...)

class GwIconsCreate(BaseModel):
    icons: list[GwIconIn]
    username: str
    password: str

def load_gw_icons():
    try:
        with open(path("gw_icons.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_gw_icons(data):
    with open(path("gw_icons.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

# ---- 길드전 닉네임: 저장소(git)에는 올리지 않고 서버(Volume)에만. 로그인한 회원만 보고 올림 ----
def load_gw_names() -> dict:
    try:
        with open(path("gw_names.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

class GwNamesIn(BaseModel):
    username: str
    password: str
    names: dict[str, dict[str, str]] = {}     # vkey → {"att": 공격한 사람, "def": 방어한 사람}

@app.post("/gw-names/list")
def list_gw_names(body: GwNamesIn):
    """전적 판(vkey)별 닉네임. 관리자만."""
    check_admin_login(body.username, body.password)
    return {"names": load_gw_names()}

class GwRankIn(BaseModel):
    username: str
    password: str
    round: str = ""

@app.post("/gw-ranking")
def gw_ranking(body: GwRankIn):
    """길드원 공격·방어 성공률 상위 5명(3판 이상). 닉네임 전체는 관리자만 보므로 순위만 따로. 로그인한 회원."""
    check_login(body.username, body.password)
    names = load_gw_names()
    att: dict[str, list[dict]] = {}
    de: dict[str, list[dict]] = {}
    for r in load_gw_records():
        if body.round and r.get("round", "") != body.round:
            continue
        nm = names.get(r.get("vkey") or "")
        if not nm:
            continue
        if r.get("ours") == "attack":
            who, d, ok = nm.get("att"), att, r.get("result") == "win"
        elif r.get("ours") == "defense":
            who, d, ok = nm.get("def"), de, r.get("result") != "win"     # 공격 기준 결과: 상대 공격이 지면 우리 방어 성공
        else:
            continue
        if who:
            vk = str(r.get("vkey") or "").rsplit("|", 1)
            d.setdefault(who, []).append({"round": r.get("round", ""), "attack": r.get("attack", []), "defense": r.get("defense", []), "ok": ok,
                                          "t": int(vk[1]) if len(vk) == 2 and vk[1].isdigit() else 0})
    def top(d: dict[str, list[dict]]) -> list[dict]:
        rows = []
        for k, fs in d.items():
            w = sum(f["ok"] for f in fs)
            if len(fs) >= 3:
                fs.sort(key=lambda f: (int("".join(c for c in f["round"] if c.isdigit()) or 0), f["t"]))
                rows.append({"name": k, "w": w, "l": len(fs) - w, "n": len(fs), "rate": w / len(fs), "fights": fs})
        rows.sort(key=lambda x: (-x["rate"], -x["n"], x["name"]))
        return rows[:5]
    return {"attack": top(att), "defense": top(de)}

@app.post("/gw-names")
def add_gw_names(body: GwNamesIn):
    """Mac 도구(tools/gw_names.py)가 만든 닉네임 파일을 올려 합침. 관리자만."""
    check_admin_login(body.username, body.password)
    data = load_gw_names()
    n = 0
    for k, v in body.names.items():
        att, de = str(v.get("att", "")).strip()[:30], str(v.get("def", "")).strip()[:30]
        if k and (att or de):
            data[k] = {"att": att, "def": de}
            n += 1
    with open(path("gw_names.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    add_activity_log("save", body.username, f"길드전 닉네임 올림: {n}판")
    return {"ok": True, "count": n, "total": len(data)}

@app.get("/gw-icons")
def get_gw_icons():
    """영상 입력용 아이콘 사전."""
    return {"icons": load_gw_icons()}

@app.post("/gw-icons")
def add_gw_icons(body: GwIconsCreate):
    """영웅 이름을 붙인 게임 아이콘을 사전에 추가."""
    check_login(body.username, body.password)
    heroes = load_heroes()
    data = load_gw_icons()
    for ic in body.icons:
        if ic.hero not in heroes:
            raise HTTPException(status_code=400, detail=f"도감에 없는 영웅입니다: {ic.hero}")
        if len(ic.vec) != 18 * 14 * 3 or len(ic.thumb) > 30000:
            raise HTTPException(status_code=400, detail="아이콘 데이터 형식이 맞지 않습니다.")
        data.append({"id": secrets.token_hex(6), "hero": ic.hero, "vec": ic.vec, "thumb": ic.thumb,
                     "created_by": body.username, "created_at": now_kst()})
    save_gw_icons(data)
    add_activity_log("save", body.username, f"길드전 아이콘 {len(body.icons)}개 등록")
    return {"message": f"아이콘 {len(body.icons)}개를 등록했습니다.", "count": len(data)}

@app.delete("/gw-icons/{icon_id}")
def delete_gw_icon(icon_id: str, body: DeckDelete):
    """잘못 붙인 아이콘 하나 삭제. 등록한 사람 또는 관리자만."""
    check_login(body.username, body.password)
    data = load_gw_icons()
    ic = next((x for x in data if x.get("id") == icon_id), None)
    if not ic:
        raise HTTPException(status_code=404, detail="없는 아이콘입니다.")
    if ic.get("created_by") != body.username and body.username != "admin":
        raise HTTPException(status_code=403, detail="등록한 사람이나 관리자만 지울 수 있습니다.")
    save_gw_icons([x for x in data if x.get("id") != icon_id])
    return {"message": "삭제했습니다."}

class GwIconsEdit(BaseModel):
    ids: list[str]
    hero: str = ""                # 비어 있으면 삭제
    username: str
    password: str

@app.post("/gw-icons/edit")
def edit_gw_icons(body: GwIconsEdit):
    """아이콘 사전에서 고른 아이콘들의 영웅 이름을 바꾸거나(hero) 삭제(hero 비움). 등록한 사람 또는 관리자만."""
    check_login(body.username, body.password)
    if body.hero and body.hero not in load_heroes():
        raise HTTPException(status_code=400, detail=f"도감에 없는 영웅입니다: {body.hero}")
    data = load_gw_icons()
    ids = set(body.ids)
    targets = [x for x in data if x.get("id") in ids]
    if not targets:
        raise HTTPException(status_code=404, detail="없는 아이콘입니다.")
    if body.username != "admin" and any(x.get("created_by") != body.username for x in targets):
        raise HTTPException(status_code=403, detail="등록한 사람이나 관리자만 고칠 수 있습니다.")
    if body.hero:
        for x in targets:
            x["hero"] = body.hero
        save_gw_icons(data)
        msg = f"아이콘 {len(targets)}개를 {body.hero}(으)로 바꿨습니다."
    else:
        save_gw_icons([x for x in data if x.get("id") not in ids])
        msg = f"아이콘 {len(targets)}개를 삭제했습니다."
    add_activity_log("save", body.username, f"길드전 아이콘 사전 수정: {msg}")
    return {"message": msg}

# ---- 확인 대기 영상: Mac에서 분석해 git에 넣은 결과(gw_pending_seed.json)를 사이트에서 확인 후 저장 ----
@app.get("/gw-pending")
def get_gw_pending():
    """아직 저장하지 않은 분석 영상 목록."""
    try:
        with open("gw_pending_seed.json", "r", encoding="utf-8") as f:
            items = json.load(f)
    except FileNotFoundError:
        return {"items": []}
    try:
        with open(path("gw_pending_done.json"), "r", encoding="utf-8") as f:
            done = set(json.load(f))
    except FileNotFoundError:
        done = set()
    return {"items": [x for x in items if x.get("id") not in done]}

@app.post("/gw-pending/{pending_id}/done")
def done_gw_pending(pending_id: str, body: DeckDelete):
    """확인 대기 영상을 저장 완료로 표시."""
    check_login(body.username, body.password)
    try:
        with open(path("gw_pending_done.json"), "r", encoding="utf-8") as f:
            done = json.load(f)
    except FileNotFoundError:
        done = []
    if pending_id not in done:
        done.append(pending_id)
    with open(path("gw_pending_done.json"), "w", encoding="utf-8") as f:
        json.dump(done, f)
    return {"message": "완료로 표시했습니다."}

@app.delete("/gw-records/{record_id}")
def delete_gw_record(record_id: str, body: DeckDelete):
    """전적 한 판 삭제. 올린 사람 또는 관리자만."""
    check_login(body.username, body.password)
    data = load_gw_records()
    rec = next((r for r in data if r.get("id") == record_id), None)
    if not rec:
        raise HTTPException(status_code=404, detail="없는 전적입니다.")
    if rec.get("created_by") != body.username and body.username != "admin":
        raise HTTPException(status_code=403, detail="올린 사람이나 관리자만 지울 수 있습니다.")
    save_gw_records([r for r in data if r.get("id") != record_id])
    add_activity_log("save", body.username, "길드전 전적 1판 삭제")
    return {"message": "삭제했습니다."}


# =========================================================
# 통합 수정 이력, 공유 메모장, 레이드
# =========================================================

@app.get("/corrections")
def get_corrections_list():
    """모든 저장 동작의 이력을 최신순으로 반환"""
    return list(reversed(load_history()))

@app.get("/memo")
def get_memo():
    return load_memo()

@app.put("/memo")
def update_memo(body: MemoUpdate):
    """메모장 내용 저장. 저장할 때마다 이력/활동 로그에도 기록."""
    check_login(body.username, body.password)
    before = load_memo()
    after = {"content": body.content}
    save_memo(after)
    add_history_entry("memo", "메모장", body.username, before.get("content", ""), body.content)
    add_activity_log("save", body.username, "메모 저장")
    return {"message": "메모가 저장되었습니다."}


# =========================================================
# 레이드 공략 (강림 / 파괴신 / 돌발레이드)
# =========================================================

@app.get("/raid")
def get_raid_data():
    """레이드 공략 데이터 전체 반환 (강림/파괴신/돌발레이드)"""
    return load_raid_data()

@app.put("/raid/{category}")
def update_raid(category: str, update: RaidUpdate):
    """특정 카테고리(강림/파괴신/돌발레이드)의 공략 내용을 수정."""
    check_login(update.username, update.password)
    raid_data = load_raid_data()

    if category not in raid_data:
        raise HTTPException(status_code=404, detail="존재하지 않는 카테고리입니다.")

    entry = raid_data[category]

    if entry["type"] == "single":
        before = entry.get("content", "")
        entry["content"] = update.content
        if update.images is not None:
            entry["images"] = update.images
        target_label = category
        after = update.content
    else:  # "list" 타입 (보스별 관리)
        if not update.boss or update.boss not in entry["bosses"]:
            raise HTTPException(status_code=400, detail="존재하지 않는 보스입니다.")
        before = entry["bosses"].get(update.boss, "")
        entry["bosses"][update.boss] = update.content
        if update.images is not None:
            # 보스별 사진은 bosses(본문 문자열)와 분리해 boss_images에 저장
            entry.setdefault("boss_images", {})[update.boss] = update.images
        target_label = f"{category} - {update.boss}"
        after = update.content

    save_raid_data(raid_data)

    add_history_entry("raid", target_label, update.username, before, after)
    add_activity_log("save", update.username, f"레이드 저장: {target_label}")
    return {"message": "저장되었습니다."}


# =========================================================
# 챗봇 대화
# =========================================================

@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    """
    사용자 메시지를 chat_logic.ask()로 전달.
    내부적으로 Gemini + MCP 도구(get_guide)를 통해 가이드 데이터를 참고해 답변 생성.
    질문 내용도 활동 로그에 남긴다.
    """
    answer = await ask(req.message)
    add_activity_log("chat", req.username, req.message)
    return {"answer": answer}


# =========================================================
# 회원가입 / 로그인
# =========================================================

@app.post("/signup")
def signup(body: SignupRequest):
    """새 계정 가입 신청. 비밀번호는 해시로 저장하고, approved=False(승인 대기) 상태로 등록."""
    users = load_users()
    if not USERNAME_RE.fullmatch(body.username or ""):
        raise HTTPException(status_code=400, detail="아이디는 2~20자의 한글·영문·숫자·_·- 만 쓸 수 있습니다.")
    if body.username in users:
        raise HTTPException(status_code=400, detail="이미 존재하는 아이디입니다.")
    if len(body.password) < 4:
        raise HTTPException(status_code=400, detail="비밀번호는 4자 이상이어야 합니다.")
    hashed, salt = hash_password(body.password)
    users[body.username] = {"hashed": hashed, "salt": salt, "approved": False, "created_at": now_kst()}
    save_users(users)
    add_activity_log("account", body.username, "가입 신청")
    return {"message": "가입 신청이 완료되었습니다. 관리자 승인 후 로그인 가능합니다."}

@app.post("/login")
def login(body: LoginRequest):
    """아이디+비밀번호 확인 후, 승인된 계정만 로그인 허용. 로그인 성공 시 활동 로그에 기록."""
    fails = [t for t in LOGIN_FAILS.get(body.username, []) if time.time() - t < LOGIN_LOCK_SEC]
    LOGIN_FAILS[body.username] = fails
    if len(fails) >= LOGIN_MAX_FAILS:
        raise HTTPException(status_code=429, detail=f"비밀번호를 {LOGIN_MAX_FAILS}번 틀려서 잠시 잠겼습니다. {LOGIN_LOCK_SEC // 60}분 뒤에 다시 시도해주세요.")
    users = load_users()
    user = users.get(body.username)
    if not user or not verify_password_hash(body.password, user["salt"], user["hashed"]):
        fails.append(time.time())
        if not body.auto:
            add_activity_log("login_fail", body.username, "없는 아이디" if not user else f"비밀번호 틀림 ({len(fails)}회째)")
        raise HTTPException(status_code=403, detail="아이디 또는 비밀번호가 올바르지 않습니다.")
    if not user.get("approved"):
        raise HTTPException(status_code=403, detail="이용이 정지된 계정입니다. 관리자에게 문의해주세요." if user.get("suspended") else "아직 관리자 승인 대기 중입니다.")
    LOGIN_FAILS.pop(body.username, None)
    user["last_seen"] = now_kst()
    if not body.auto:
        user["last_login"] = user["last_seen"]
        add_activity_log("login", body.username)
    save_users(users)
    return {"ok": True}

@app.post("/change-password")
def change_password(body: PasswordChange):
    """본인 비밀번호 변경 (현재 비밀번호 확인)."""
    check_login(body.username, body.password)
    if len(body.new_password) < 4:
        raise HTTPException(status_code=400, detail="새 비밀번호는 4자 이상이어야 합니다.")
    users = load_users()
    users[body.username]["hashed"], users[body.username]["salt"] = hash_password(body.new_password)
    users[body.username].pop("temp_password", None)
    save_users(users)
    add_activity_log("account", body.username, "비밀번호 변경")
    return {"message": "비밀번호를 바꿨습니다."}


# =========================================================
# 관리자 전용: 회원 승인 / 관리 / 활동 로그 조회
# 모든 엔드포인트가 admin_password(ADMIN_PASSWORD)로 별도 보호됨
# =========================================================

@app.get("/pending-users")
def pending_users(username: str, password: str):
    """승인 대기 중인 사용자 아이디 목록 반환"""
    check_admin_login(username, password)
    users = load_users()
    return [u for u, v in users.items() if not v.get("approved") and not v.get("suspended")]

@app.post("/approve-user")
def approve_user(body: ApproveRequest):
    """대기 중인 사용자를 승인 상태로 전환"""
    check_admin_login(body.admin_username, body.password)
    users = load_users()
    if body.username not in users:
        raise HTTPException(status_code=404, detail="존재하지 않는 사용자입니다.")
    users[body.username]["approved"] = True
    save_users(users)
    return {"message": f"{body.username} 승인 완료"}

@app.get("/all-users")
def all_users(username: str, password: str):
    """전체 회원 목록(아이디 + 승인 상태)을 반환"""
    check_admin_login(username, password)
    users = load_users()
    stat: dict[str, dict] = {}
    for l in load_activity_log():            # 최근 60일 활동 횟수·마지막 활동
        s_ = stat.setdefault(l.get("username", ""), {"login": 0, "chat": 0, "save": 0, "last": ""})
        if l.get("type") in s_:
            s_[l["type"]] += 1
        if l.get("type") != "login_fail":
            s_["last"] = max(s_["last"], l.get("timestamp", ""))
    out = []
    for u, v in users.items():
        st = stat.get(u, {"login": 0, "chat": 0, "save": 0, "last": ""})
        out.append({"username": u, "approved": v.get("approved", False), "suspended": v.get("suspended", False),
                    "created_at": v.get("created_at", ""), "approved_at": v.get("approved_at", ""),
                    "last_login": v.get("last_login", ""), "last_seen": max(v.get("last_seen", ""), st["last"]),
                    "note": v.get("note", ""), "temp_password": bool(v.get("temp_password")),
                    "logins": st["login"], "chats": st["chat"], "saves": st["save"]})
    return out

@app.post("/admin/user-action")
def admin_user_action(body: UserAction):
    """회원 관리: 승인·거절·정지·정지 해제·임시 비밀번호 발급·메모·삭제. 관리자만, 모두 활동 로그에 남김."""
    check_admin_login(body.admin_username, body.password)
    users = load_users()
    u = users.get(body.username)
    if not u:
        raise HTTPException(status_code=404, detail="존재하지 않는 사용자입니다.")
    if body.username == "admin" and body.action != "note":
        raise HTTPException(status_code=400, detail="관리자 계정에는 할 수 없습니다.")
    out: dict = {}
    if body.action == "approve":
        u.update(approved=True, suspended=False, approved_at=now_kst()); msg = "승인"
    elif body.action == "reject":
        if u.get("approved"):
            raise HTTPException(status_code=400, detail="이미 승인된 계정입니다. 삭제를 쓰세요.")
        del users[body.username]; msg = "가입 거절"
    elif body.action == "suspend":
        u.update(approved=False, suspended=True); msg = "이용 정지"
    elif body.action == "unsuspend":
        u.update(approved=True, suspended=False); msg = "정지 해제"
    elif body.action == "reset_password":
        temp = secrets.token_urlsafe(6)
        u["hashed"], u["salt"] = hash_password(temp)
        u["temp_password"] = True
        LOGIN_FAILS.pop(body.username, None)
        out["temp_password"] = temp; msg = "임시 비밀번호 발급"
    elif body.action == "note":
        u["note"] = body.value.strip()[:100]; msg = f"메모: {u['note'] or '(지움)'}"
    elif body.action == "delete":
        del users[body.username]; msg = "계정 삭제"
    else:
        raise HTTPException(status_code=400, detail="알 수 없는 작업입니다.")
    save_users(users)
    add_activity_log("admin", body.admin_username, f"{body.username} {msg}")
    return {"message": f"{body.username}: {msg}", **out}

@app.post("/revoke-user")
def revoke_user(body: RevokeRequest):
    """회원 계정을 완전히 삭제"""
    check_admin_login(body.admin_username, body.password)
    users = load_users()
    if body.username not in users:
        raise HTTPException(status_code=404, detail="존재하지 않는 사용자입니다.")
    if body.username == "admin":
        raise HTTPException(status_code=400, detail="관리자 계정은 삭제할 수 없습니다.")
    del users[body.username]
    save_users(users)
    return {"message": f"{body.username} 계정이 삭제되었습니다."}

@app.get("/activity-log")
def get_activity_log(username: str, password: str, username_filter: str = ""):
    """전체 활동 로그를 최신순으로 반환"""
    check_admin_login(username, password)
    logs = load_activity_log()
    if username_filter:
        logs = [l for l in logs if l["username"] == username_filter]
    return list(reversed(logs))


# =========================================================
# 공지사항 관리 (파일 업로드 지원)
# =========================================================

def load_notices():
    try:
        with open(path("notices.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save_notices(notices):
    with open(path("notices.json"), "w", encoding="utf-8") as f:
        json.dump(notices, f, ensure_ascii=False, indent=2)

class NoticeDelete(BaseModel):
    username: str
    password: str

def parse_image_list(raw: str) -> list[str]:
    """폼으로 받은 사진 URL 목록(JSON 문자열)을 파싱. 업로드 폴더 경로만 허용."""
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="사진 목록 형식이 올바르지 않습니다.")
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="사진 목록 형식이 올바르지 않습니다.")
    return [u for u in items if isinstance(u, str) and u.startswith("/uploads/")]

@app.get("/notices")
def get_notices():
    """공지사항 목록을 최신순으로 반환. 인증 불필요 (누구나 조회 가능)."""
    notices = load_notices()
    return list(reversed(notices))

@app.post("/notices")
async def create_notice(
    title: str = Form(...),
    content: str = Form(...),
    username: str = Form(...),
    password: str = Form(...),
    images: str = Form("[]"),
    file: UploadFile | None = File(None)
):
    """새 공지사항 등록 및 첨부파일 처리. admin만 가능."""
    check_admin_login(username, password)

    file_url = None
    if file and file.filename:
        ext = file.filename.split('.')[-1]
        filename = f"notice_{secrets.token_hex(4)}.{ext}"
        file_path = path(os.path.join("uploads", filename))
        with open(file_path, "wb") as f:
            f.write(await file.read())
        file_url = f"/uploads/{filename}"

    notices = load_notices()
    new_id = (max([n["id"] for n in notices], default=0)) + 1
    notices.append({
        "id": new_id,
        "title": title,
        "content": content,
        "file_url": file_url,
        "images": parse_image_list(images),
        "username": username,
        "timestamp": now_kst(),
    })
    save_notices(notices)

    add_activity_log("save", username, f"공지 등록: {title}")
    return {"message": "공지사항이 등록되었습니다."}

@app.put("/notices/{notice_id}")
async def update_notice(
    notice_id: int,
    title: str = Form(...),
    content: str = Form(...),
    username: str = Form(...),
    password: str = Form(...),
    images: str | None = Form(None),
    file: UploadFile | None = File(None),
):
    """공지사항 수정. admin만 가능. 파일을 새로 첨부하면 기존 첨부파일을 교체."""
    check_admin_login(username, password)

    notices = load_notices()
    for n in notices:
        if n["id"] == notice_id:
            n["title"] = title
            n["content"] = content
            n["timestamp"] = now_kst()
            if images is not None:
                n["images"] = parse_image_list(images)

            if file and file.filename:
                ext = file.filename.split('.')[-1]
                filename = f"notice_{secrets.token_hex(4)}.{ext}"
                file_path = path(os.path.join("uploads", filename))
                with open(file_path, "wb") as f:
                    f.write(await file.read())
                n["file_url"] = f"/uploads/{filename}"

            save_notices(notices)
            add_activity_log("save", username, f"공지 수정: {title}")
            return {"message": "공지사항이 수정되었습니다."}

    raise HTTPException(status_code=404, detail="존재하지 않는 공지사항입니다.")

@app.delete("/notices/{notice_id}")
def delete_notice(notice_id: int, body: NoticeDelete):
    """공지사항 삭제. admin만 가능."""
    check_admin_login(body.username, body.password)
    notices = load_notices()
    notices = [n for n in notices if n["id"] != notice_id]
    save_notices(notices)
    return {"message": "공지사항이 삭제되었습니다."}

@app.get("/calculator")
def get_calculator(username: str = "", password: str = ""):
    """파괴신 계산기 페이지. 로그인 정보가 유효할 때만 파일을 반환."""
    if not username or not password:
        raise HTTPException(status_code=403, detail="로그인이 필요합니다.")
    check_login(username, password)
    return FileResponse(
        "calculator.html",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        }
    )

@app.get("/simulator")
def get_simulator(username: str = "", password: str = ""):
    """파괴신 시뮬레이터 (영웅·진형·스킬 배치 → 전투 로그·피해 예측). 로그인 정보가 유효할 때만 반환."""
    if not username or not password:
        raise HTTPException(status_code=403, detail="로그인이 필요합니다.")
    check_login(username, password)
    return FileResponse(
        "simulator.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )

@app.get("/calculator-judas")
def get_calculator_judas(username: str = "", password: str = ""):
    """파괴신 계산기 (쥬다스·각성 파이 빌드). 로그인 정보가 유효할 때만 반환."""
    if not username or not password:
        raise HTTPException(status_code=403, detail="로그인이 필요합니다.")
    check_login(username, password)
    return FileResponse(
        "calculator_judas.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )

def load_calculator_data():
    try:
        with open(path("calculator_data.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_calculator_data(data):
    with open(path("calculator_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class CalculatorSave(BaseModel):
    username: str
    password: str
    stats: dict
    rings: dict
    pet_potential: float
    theoretical_max: float = 0
    build: str = "sein"          # "sein"(기존 세인 빌드) / "judas"(쥬다스·각성 파이 빌드) / "sim"(파괴신 시뮬레이터)
    settings: dict | None = None  # 쥬다스 계산기의 스킬 순서·평타 순서·공통 설정


@app.get("/calculator-data")
def get_calculator_data(username: str, password: str):
    """로그인한 계정이 저장해둔 계산기 입력값을 반환. 없으면 빈 객체."""
    check_login(username, password)
    all_data = load_calculator_data()
    return all_data.get(username, {})


@app.put("/calculator-data")
def save_calculator_data_endpoint(body: CalculatorSave):
    """계산기 입력값을 계정별로 저장."""
    check_login(body.username, body.password)
    all_data = load_calculator_data()
    entry = all_data.get(body.username, {})
    payload = {
        "stats": body.stats,
        "rings": body.rings,
        "pet_potential": body.pet_potential,
        "theoretical_max": body.theoretical_max,
    }
    if body.build in ("judas", "sim"):
        payload["settings"] = body.settings or {}
        entry[body.build] = payload       # 세인 빌드 값(최상위)과 따로 보관
    else:
        entry.update(payload)
    all_data[body.username] = entry
    save_calculator_data(all_data)
    add_activity_log("save", body.username, "파괴신 계산기 저장" + ({"judas": " (쥬다스)", "sim": " (시뮬레이터)"}.get(body.build, "")))
    return {"message": "저장되었습니다."}

@app.get("/all-calculator-data")
def get_all_calculator_data(username: str, password: str):
    """전체 계정의 계산기 저장 데이터를 반환. admin만 가능."""
    check_admin_login(username, password)
    return load_calculator_data()


import base64
from fastapi import UploadFile, File
from google import genai

EXTRACT_PROMPT = """이 이미지는 게임 캐릭터 스탯 화면입니다.
다음 항목을 정확히 읽어서 JSON으로만 출력하세요. 다른 설명은 하지 마세요.

{
  "character_name": "화면에 보이는 캐릭터 이름 (예: 헤브니아, 아일린, 세인, 샤오, 비스킷, 파이, 레이첼, 쥬다스)",
  "physical_atk": 숫자 또는 null (물리 공격력),
  "magic_atk": 숫자 또는 null (마법 공격력, 비스킷처럼 마법형 캐릭터일 때만),
  "defense": 숫자 또는 null (방어력, 비스킷처럼 방어형 캐릭터일 때만),
  "crit_chance": 숫자 (치명타 확률, % 기호 제외한 숫자만),
  "crit_damage": 숫자 (치명타 피해, % 기호 제외한 숫자만),
  "weakness_chance": 숫자 (약점 공격 확률, % 기호 제외한 숫자만),
  "damage_amp": 숫자 (피해 증폭, % 기호 제외한 숫자만)
}
"""


@app.post("/extract-character-stats")
async def extract_character_stats(
    username: str,
    password: str,
    files: list[UploadFile] = File(...),
):
    """캐릭터 스탯 화면 캡처 이미지들을 Gemini Vision으로 읽어서 구조화된 스탯 목록 반환."""
    check_login(username, password)

    gemini_client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    results = []

    for file in files:
        image_bytes = await file.read()
        image_b64 = base64.b64encode(image_bytes).decode("utf-8")

        response = gemini_client.models.generate_content(
            model="gemini-3.6-flash",
            contents=[{
                "role": "user",
                "parts": [
                    {"text": EXTRACT_PROMPT},
                    {"inline_data": {"mime_type": file.content_type, "data": image_b64}},
                ],
            }],
        )

        text = response.text.strip()
        if text.startswith("```"):
            text = text.split("```")[1].replace("json", "", 1).strip()

        try:
            parsed = json.loads(text)
            results.append(parsed)
        except Exception:
            results.append({"error": "인식 실패", "raw": text})

    return {"results": results}

class GwReadResult(BaseModel):
    popup: str          # 리플레이 팝업의 두 닉네임 부분 (data:image/jpeg;base64,...)
    list: str           # 팝업을 열기 직전 전투 기록 목록 화면
    username: str
    password: str

GW_READ_PROMPT = """세븐나이츠 리버스 길드전 '전투 기록' 화면 두 장입니다.
1번 이미지: 리플레이 팝업. 위 줄이 공격자 닉네임, 아래 줄이 방어자 닉네임(본성/외성/내성 표시가 붙음)입니다.
2번 이미지: 전투 기록 목록. 각 행은 왼쪽 공격자 닉네임, 가운데 WIN 또는 LOSE, 오른쪽 성 표시와 방어자 닉네임입니다.
가운데 역삼각형 배경이 노란(금)색이면 WIN, 어두운 회보라색이면 LOSE입니다. 글자보다 배경색을 기준으로 판단하세요.
WIN/LOSE는 화면에 보이는 그대로 알려주세요(누가 이겼는지 해석하지 말 것).
목록에서 공격자·방어자 닉네임이 팝업과 같은 행을 찾아 그 행의 결과를 알려주세요.
같은 두 사람의 행이 여러 개라 하나로 정할 수 없거나, 그런 행이 보이지 않으면 result를 null로 하세요.
JSON 하나만 출력: {"attacker": "...", "defender": "...", "result": "WIN" | "LOSE" | null, "rows_matched": 숫자}"""

def _data_url_part(u: str) -> dict:
    head, _, data = u.partition(",")
    mime = head.split(";")[0].replace("data:", "") or "image/jpeg"
    if not data or len(data) > 3_000_000:
        raise HTTPException(status_code=400, detail="이미지 형식이 맞지 않습니다.")
    return {"inline_data": {"mime_type": mime, "data": data}}

@app.post("/gw-read-result")
def gw_read_result(body: GwReadResult):
    """영상 입력에서 프로필 사진으로 승패를 확정 못 한 판: 두 닉네임과 WIN/LOSE를 글자로 읽어 확정."""
    check_login(body.username, body.password)
    gemini_client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    response = gemini_client.models.generate_content(
        model="gemini-3.6-flash",
        contents=[{"role": "user", "parts": [{"text": GW_READ_PROMPT}, _data_url_part(body.popup), _data_url_part(body.list)]}],
    )
    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.split("```")[1].replace("json", "", 1).strip()
    try:
        parsed = json.loads(text)
    except Exception:
        return {"result": None, "raw": text[:300]}
    r = str(parsed.get("result") or "").upper()
    ok = r in ("WIN", "LOSE") and int(parsed.get("rows_matched") or 1) == 1
    return {"result": r.lower() if ok else None, "rows_matched": parsed.get("rows_matched")}

class GwNamesRead(BaseModel):
    images: list[str]   # 판마다 리플레이 팝업의 두 닉네임 칸 (data:image/jpeg;base64,...), 최대 20장
    username: str
    password: str

GW_NAMES_PROMPT = """세븐나이츠 리버스 길드전 리플레이 화면에서 닉네임 부분만 잘라낸 이미지 {n}장입니다(순서대로 1~{n}번).
각 이미지의 위쪽 글자가 공격한 사람 닉네임, 아래쪽 글자가 방어한 사람 닉네임입니다.
'본성', '외성 3', '내성 1' 같은 성 표시와 숫자, 잘린 아이콘 조각은 닉네임이 아니니 빼세요.
닉네임은 한글·영어·한자·숫자가 섞일 수 있습니다. 보이는 글자 그대로 적고, 알아볼 수 없으면 빈 문자열로 두세요.
{known}JSON 배열 하나만 출력: [{{"att": "1번 공격자", "def": "1번 방어자"}}, ...] (이미지 수와 같은 {n}개)"""

@app.post("/gw-names/read")
def gw_names_read(body: GwNamesRead):
    """이미지·영상 입력에서 판마다 잘라낸 닉네임 칸을 글자로 읽음. 관리자만."""
    check_admin_login(body.username, body.password)
    if not body.images or len(body.images) > 20:
        raise HTTPException(status_code=400, detail="이미지는 1~20장이어야 합니다.")
    known = sorted({v for x in load_gw_names().values() for v in (x.get("att"), x.get("def")) if v})[:300]
    hint = f"참고로 지금까지 나온 닉네임입니다. 같은 사람으로 보이면 이 표기를 쓰세요: {', '.join(known)}\n" if known else ""
    parts = [{"text": GW_NAMES_PROMPT.format(n=len(body.images), known=hint)}] + [_data_url_part(u) for u in body.images]
    gemini_client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    response = gemini_client.models.generate_content(model="gemini-3.6-flash", contents=[{"role": "user", "parts": parts}])
    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.split("```")[1].replace("json", "", 1).strip()
    try:
        parsed = json.loads(text)
    except Exception:
        return {"names": [], "raw": text[:300]}
    if not isinstance(parsed, list) or len(parsed) != len(body.images):
        return {"names": [], "raw": text[:300]}
    clean = lambda v: str(v or "").strip()[:30]
    return {"names": [{"att": clean(x.get("att")), "def": clean(x.get("def"))} if isinstance(x, dict) else {"att": "", "def": ""} for x in parsed]}

# =========================================================
# 영웅 도감 (영웅·펫 기본 정보와 스킬) - 다른 기능들이 함께 쓰는 원천 데이터
# =========================================================

class HeroSkill(BaseModel):
    slot: str = ""        # 기본 공격 / 1스킬(위) / 2스킬(아래) / 패시브 / 각성 등
    name: str = ""
    cooldown: str = ""
    target: str = ""      # 단일 적군, 적군 3명, 모든 아군 ...
    desc: str = ""
    transcend: str = ""   # 초월 효과 / 스킬 강화 효과

class HeroUpsert(BaseModel):
    kind: str = "hero"    # hero / pet
    title: str = ""
    grade: str = ""
    type: str = ""
    aliases: list[str] = []
    skills: list[HeroSkill] = []
    notes: str = ""
    image: str = ""
    raw: dict | None = None  # 스탯·스킬 계수 등 수치 데이터. 없으면 기존 값 유지
    username: str
    password: str

class HeroDelete(BaseModel):
    username: str
    password: str


def load_heroes() -> dict:
    with open(path("heroes.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def save_heroes(data: dict) -> None:
    with open(path("heroes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


@app.get("/heroes")
def get_heroes():
    """영웅 도감 전체. 조회는 누구나 가능."""
    return {"heroes": load_heroes()}

@app.put("/heroes/{hero_name}")
def upsert_hero(hero_name: str, body: HeroUpsert):
    """영웅(또는 펫) 하나를 추가하거나 통째로 덮어씀."""
    check_login(body.username, body.password)
    name = hero_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="이름을 입력해주세요.")
    heroes = load_heroes()
    before = heroes.get(name)
    after = body.model_dump(exclude={"username", "password"})
    after["aliases"] = [a.strip() for a in after["aliases"] if a.strip()]
    if after.get("raw") is None:
        if before and before.get("raw"):
            after["raw"] = before["raw"]
        else:
            after.pop("raw", None)
    after["updated_by"] = body.username
    after["updated_at"] = now_kst()
    heroes[name] = after
    save_heroes(heroes)
    add_history_entry("hero" if before else "hero_create", name, body.username, before, after)
    add_activity_log("save", body.username, f"영웅 도감 {'수정' if before else '추가'}: {name}")
    return {"message": f"{name} 정보가 저장되었습니다.", "hero": after}

@app.delete("/heroes/{hero_name}")
def delete_hero(hero_name: str, body: HeroDelete):
    check_login(body.username, body.password)
    heroes = load_heroes()
    if hero_name not in heroes:
        raise HTTPException(status_code=404, detail="존재하지 않는 영웅입니다.")
    before = heroes.pop(hero_name)
    save_heroes(heroes)
    add_history_entry("hero_delete", hero_name, body.username, before, None)
    add_activity_log("save", body.username, f"영웅 도감 삭제: {hero_name}")
    return {"message": f"{hero_name} 정보가 삭제되었습니다."}


@app.get("/battle-rules")
def get_battle_rules():
    """전투 판정 규칙(분류 > 주제 > 판정 카드). 저장소의 battle_rules.json을 그대로 돌려줌."""
    if not os.path.exists("battle_rules.json"):
        return {"categories": []}
    with open("battle_rules.json", "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/game-rings")
def get_game_rings():
    """반지 데이터(효과·기본 스탯 보너스). 저장소의 rings_data.json을 그대로 돌려줌."""
    if not os.path.exists("rings_data.json"):
        return {"rings": []}
    with open("rings_data.json", "r", encoding="utf-8") as f:
        return {"rings": json.load(f)}


EXTRACT_HERO_PROMPT = """이 이미지들은 모바일 게임 '세븐나이츠 리버스'의 영웅 정보 또는 스킬 설명 화면입니다.
보이는 내용만 정확히 옮겨 적어 JSON으로만 출력하세요. 다른 설명은 하지 마세요. 화면에 없는 값은 빈 문자열로 두세요.

{
  "name": "영웅 이름 (예: 아일린)",
  "title": "칭호 (예: 불멸의 여제)",
  "type": "공격 / 마법 / 방어 / 지원 / 만능 중 하나 (화면에 있을 때만)",
  "skills": [
    {
      "slot": "기본 공격 / 1스킬 / 2스킬 / 패시브 / 각성 중 하나 (화면 제목이나 순서로 판단)",
      "name": "스킬 이름",
      "cooldown": "쿨타임 또는 각성 게이지 (예: 70, 각성 게이지 120)",
      "target": "대상 (예: 단일 적군, 적군 3명, 모든 적군, 모든 아군, 자신)",
      "desc": "효과 설명 전체. 줄마다 '- '로 시작하고 수치(%, 확률, 지속 턴, 중첩)를 빠짐없이",
      "transcend": "초월 효과·스킬 강화 효과·부가효과 상세 내용 (있으면 전체)"
    }
  ]
}
"""

@app.post("/extract-hero")
async def extract_hero(
    username: str = Form(...),
    password: str = Form(...),
    files: list[UploadFile] = File(...),
):
    """영웅 스킬 설명 화면 캡처(여러 장 가능)를 Gemini Vision으로 읽어 도감 입력 칸을 채울 데이터를 돌려줌. 저장은 하지 않음."""
    check_login(username, password)
    parts = [{"text": EXTRACT_HERO_PROMPT}]
    for file in files[:10]:
        image_bytes = await file.read()
        parts.append({"inline_data": {"mime_type": file.content_type or "image/png",
                                      "data": base64.b64encode(image_bytes).decode("utf-8")}})
    gemini_client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    response = gemini_client.models.generate_content(
        model="gemini-3.6-flash",
        contents=[{"role": "user", "parts": parts}],
    )
    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("```")[1].replace("json", "", 1).strip()
    try:
        return {"hero": json.loads(text)}
    except Exception:
        raise HTTPException(status_code=422, detail="이미지를 읽지 못했습니다. 스킬 설명이 잘 보이게 다시 캡처해 주세요.")
