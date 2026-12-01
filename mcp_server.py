# mcp_server.py
import os
from fastmcp import FastMCP
import requests

mcp = FastMCP("Guide Tools")

# Railway가 지정하는 포트를 그대로 사용 (없으면 로컬 기본값 8001)
PORT = os.environ.get("PORT", "8001")
FASTAPI_BASE_URL = f"http://127.0.0.1:{PORT}"


def compact_deck(deck: dict) -> dict:
    """카운터 카드(counters)가 있는 덱은 카드만, 없는 덱은 기존 글 필드만 남겨 중복을 줄인다."""
    if not deck.get("counters"):
        return {k: deck.get(k) for k in ("counter_decks", "priority_note", "equipment", "notes")}
    out = {k: deck[k] for k in ("heroes", "avoid", "general_tips") if deck.get(k)}
    out["counters"] = [
        {k: v for k, v in c.items() if v not in ("", [], None)} for c in deck["counters"]
    ]
    return out


@mcp.tool()
def get_guide() -> dict:
    """길드전 방어덱별 카운터 조합, 장비 세팅, 주의사항이 담긴 구조화된 가이드 데이터를 조회합니다. 정정된 내용이 있으면 함께 포함됩니다.
    덱에 counters가 있으면 각 카운터의 name(조합), rank(우선순위), equipment(영웅별 장비), skill_order(스킬순서),
    speed(속공), formation(진형·배치), pet(펫), tips(TIP)를 사용하고, avoid는 사용 금지 조합입니다."""
    response = requests.get(f"{FASTAPI_BASE_URL}/guide")
    data = response.json()
    data["guide_data"] = {name: compact_deck(deck) for name, deck in data.get("guide_data", {}).items()}
    return data


if __name__ == "__main__":
    mcp.run()