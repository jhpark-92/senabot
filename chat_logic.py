from dotenv import load_dotenv
load_dotenv()

import os
import sys
import json
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from google import genai
from google.genai import types

from hero_search import load_heroes, find_decks_in_message

PORT = os.environ.get("PORT", "8001")
DATA_DIR = os.environ.get("DATA_DIR", ".")

# sys.executable: 지금 서버를 돌리는 파이썬(venv 포함)으로 MCP 서버를 띄운다.
# 그냥 "python3"이면 venv를 활성화하지 않은 로컬 실행에서 fastmcp 없는 시스템 파이썬이 잡혀 모든 질문이 실패한다.
transport = StdioTransport(
    command=sys.executable,
    args=["mcp_server.py"],
    env={**os.environ, "PORT": PORT},
)
mcp_client = Client(transport)
gemini_client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])


def hero_alias_text() -> str:
    """영웅 도감의 이름·줄임말 표 (프롬프트용). 사이트에서 줄임말을 고치면 다음 질문부터 반영된다."""
    heroes = load_heroes()
    return "\n".join(f"- {name}: {', '.join(a for a in aliases if a != name) or '-'}" for name, aliases in heroes.items())


def load_guide() -> dict:
    try:
        with open(os.path.join(DATA_DIR, "guide_data.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


SYSTEM_INSTRUCTION = """당신은 게임 길드전 공격팀 세팅을 도와주는 전문가 챗봇입니다.

[답변 원칙]
- 반드시 get_guide 도구로 가이드 데이터를 먼저 조회해서, 그 데이터 안의 내용으로만 답변하세요. 데이터에 없는 조합·장비를 지어내지 마세요.
- "카운터", "잡다", "패다", "이기다", "상대하다", "깨다"는 모두 '그 방어덱을 상대로 이기는 공격 조합'을 뜻합니다.
- 가이드 데이터의 키는 방어덱 이름(영웅 풀네임 나열, 예: "선란 파이 이브")이고, 각 덱의 heroes가 방어덱 영웅입니다.
- 각 덱의 counters가 공격 조합 카드입니다: name(조합), short(줄임말), rank·rank_label(우선순위, 숫자가 작을수록 우선),
  pet(펫), formation(진형·배치), skill_order(스킬순서), speed(속공), equipment(영웅별 장비), tips(TIP).
  avoid는 사용 금지 조합, general_tips는 그 방어덱 공통 TIP입니다.

[답변 형식] "조합 → 간단 운용법 → 장비 상세 → 기타 TIP" 순서
1. rank가 가장 높은(숫자가 작은) 조합 1~2개를 추천 (rank_label도 함께 표기)
2. 각 조합의 진형·배치 / 펫 / 스킬순서 / 속공을 짧게 (없는 항목은 생략)
3. equipment를 영웅별로 상세히
4. tips, general_tips, avoid(사용 금지 조합)를 이어서 안내
5. 특정 조합 하나를 콕 집어 물으면 그 조합만 상세히. 포괄적으로 물으면 상위 1~2개를 상세히, 나머지는 이름과 순위만 목록으로.
절대 조합 이름만 나열하고 끝내지 마세요.

[역방향 질문] "OO 조합으로 뭘 잡아?"처럼 공격 조합 기준으로 물으면
- 모든 방어덱의 counters를 훑어서 heroes가 사용자가 말한 영웅들을 모두 포함하는 카드를 찾고,
  방어덱별로 그 카드의 순위와 장비를 안내하세요. 없으면 "해당 조합으로 잡을 수 있는 방어덱을 찾지 못했습니다"라고 답하세요.

[영웅 이름·줄임말]
사용자는 영웅을 줄임말로, 순서 없이 말합니다(예: "선파이", "파선이", "이선파" 모두 선란+파이+이브).
한 글자 줄임말은 여러 영웅일 수 있으니('아'=아리스/아일린, '오'=오공/오르카/오목 등) 가이드에 실제로 있는 덱·조합의 영웅으로 판단하세요.
질문 끝에 [질문에서 찾은 방어덱 후보]가 붙어 있으면 서버가 줄임말을 해석해 찾은 덱이니 우선 참고하세요.
후보가 둘 이상이면 각각 간단히 안내하거나 "OO 덱과 XX 덱 중 어느 쪽인가요?"라고 되물으세요.

[데이터가 부족할 때]
- 방어덱은 있는데 counters가 비어 있거나 세부 정보가 없으면, 그 사실을 먼저 말하고 있는 정보만 안내하세요.
  질문을 다른 뜻(예: 그 덱을 공격 조합으로 쓰는 경우)으로 바꿔서 길게 답하지 마세요.
- 가이드에 없는 덱이면 "가이드에 등록되지 않은 덱입니다"라고 솔직히 답하세요.

영웅 이름·줄임말 표:
"""


async def ask(user_message: str, usage: dict | None = None) -> str:
    """usage를 주면 Gemini 응답의 토큰 사용량(usage_metadata)을 usage["meta"]에 담아 돌려줌(사용량 기록용)."""
    async with mcp_client:
        async def get_guide() -> dict:
            """길드전 방어덱별 카운터 조합, 장비 세팅, 주의사항이 담긴 구조화된 가이드 데이터를 조회합니다. 정정된 내용도 함께 포함됩니다."""
            result = await mcp_client.call_tool("get_guide", {})
            return result.data

        candidates = find_decks_in_message(user_message, load_guide())
        contents = user_message
        if candidates:
            contents += "\n\n[질문에서 찾은 방어덱 후보] " + ", ".join(candidates)

        response = await gemini_client.aio.models.generate_content(
            model="gemini-3.6-flash",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION + hero_alias_text(),
                tools=[get_guide],
            ),
        )
        if usage is not None:
            usage["meta"] = getattr(response, "usage_metadata", None)
        return response.text