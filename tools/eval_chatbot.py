"""
길드전 덱 챗봇 검증 스크립트 (운영 방식 chat_logic.ask 를 직접 호출, 활동 로그는 남기지 않음).

사전 조건: 서버가 떠 있어야 함 (MCP 도구가 /guide 를 호출)
    DATA_DIR=<데이터폴더> PORT=8002 uvicorn main:app --port 8002
실행:
    DATA_DIR=<데이터폴더> PORT=8002 python3 tools/eval_chatbot.py
"""
import asyncio, json, os, sys, time
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# must: [[대안...], ...] 각 그룹에서 하나라도 답변에 있으면 통과 / expect_unknown: '모른다'고 해야 통과
CASES = [
    {"type": "줄임말", "q": "선파이 카운터 알려줘", "must": [["기유", "기겔쥬"], ["겔리두스"], ["쥬다스"]]},
    {"type": "줄임말 순서 바꿈", "q": "파선이 어떻게 잡아?", "must": [["기유", "기겔쥬"], ["쥬다스"]]},
    {"type": "줄임말 순서 바꿈", "q": "이선파 상대로 뭐 써?", "must": [["기유", "기겔쥬"]]},
    {"type": "풀네임", "q": "선란 파이 이브 방덱 잡는 법", "must": [["기유", "기겔쥬"], ["탄젠아", "탄지로"]]},
    {"type": "줄임말", "q": "아쥬하 카운터", "must": [["탄젠아", "탄지로"], ["젠이츠"]]},
    {"type": "줄임말 순서 바꿈", "q": "쥬아하 어떻게 깨?", "must": [["탄젠아", "탄지로"]]},
    {"type": "풀네임 순서 바꿈", "q": "바엘 밀리아 윤건 카운터랑 장비", "must": [["선파이", "선란"], ["효저100", "효저 100", "저항100", "저항 100"]]},
    {"type": "합쳐진 덱(옛 이름)", "q": "밀실스 1순위 카운터 장비 알려줘", "must": [["라오아", "라드그리드"], ["성기사"], ["유"]]},
    {"type": "합쳐진 덱(옛 이름)", "q": "여쁘칼 잡는 조합", "must": [["라오엘", "엘리시아"], ["루겔클", "루디"]]},
    {"type": "축약어", "q": "겔아클 카운터", "must": [["플라튼"], ["루디"], ["아리스"], ["카람", "제브", "파이크"]]},
    {"type": "우선순위", "q": "동윤연 1순위 카운터 뭐야?", "must": [["밀스윤", "밀리아 스쿨드 윤건"], ["동스윤", "동영 스쿨드 윤건"], ["라오아", "라드그리드 오공 아리스"]]},
    {"type": "특정 조합 장비", "q": "동윤연 상대로 라오아 쓸 때 장비 세팅 알려줘", "must": [["성기사"], ["수문장"], ["추적자"], ["루"]]},
    {"type": "애매한 줄임말", "q": "오초린 카운터 알려줘", "must": [["오공", "오목"]]},
    {"type": "역방향", "q": "라오아로 잡을 수 있는 방어덱 알려줘", "must": [["밀리아 스쿨드 실베스타", "밀실스"], ["동영 윤건 연희", "동윤연"]]},
    {"type": "없는 덱(환각 검사)", "q": "태오 에반 아수라 방어덱 카운터 알려줘", "expect_unknown": True},
]
UNKNOWN = ["찾지 못", "없습니다", "없어요", "확인할 수 없", "정보가 없", "등록되지 않", "등록되어 있지 않", "데이터에 없"]

def score(c, a):
    if c.get("expect_unknown"):
        ok = any(m in a for m in UNKNOWN); return (1.0 if ok else 0.0), ([] if ok else ["모름 표현 없음"])
    miss = ["/".join(g) for g in c["must"] if not any(x in a for x in g)]
    return (len(c["must"]) - len(miss)) / len(c["must"]), miss

async def main():
    import chat_logic
    from hero_search import find_decks_in_message
    guide = chat_logic.load_guide()
    rows = []
    for c in CASES:
        t = time.time()
        try:
            a, err = (await chat_logic.ask(c["q"])) or "", None
        except Exception as e:
            a, err = "", repr(e)
        s, miss = score(c, a)
        rows.append({**c, "answer": a, "sec": round(time.time() - t, 1), "score": s, "missing": miss, "error": err,
                     "hint": find_decks_in_message(c["q"], guide)})
        print(f"{s*100:4.0f}%  {c['type']:<16} {c['q'][:28]:<30} 후보={rows[-1]['hint']} {'누락: '+', '.join(miss) if miss else ''} {err or ''}", flush=True)
    avg = sum(r["score"] for r in rows) / len(rows)
    print(f"\n평균 {avg*100:.0f}% / 평균 응답 {sum(r['sec'] for r in rows)/len(rows):.1f}s")
    out = f"eval_results_{datetime.now():%Y%m%d_%H%M}.json"
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("답변 원문:", out)

asyncio.run(main())
