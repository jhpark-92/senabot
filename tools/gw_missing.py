"""전투 기록 목록(글자 인식)과 리플레이 분석 결과를 맞춰, 리플레이가 없는(빠진) 판을 찾는다. Mac에서 실행.
   사용: Sena_Bot 폴더에서  git fetch && git show origin/main:tools/gw_missing.py | python3 -"""
import json, collections, re

W = '/tmp/sena_gw'
C = json.load(open(f'{W}/clean.json'))          # 목록 행(닉네임·승패) + 리플레이 팝업(닉네임) 글자 인식
A = json.load(open(f'{W}/seed/battles.json'))   # 리플레이 분석(시각)

# 1) 목록 행: 같은 판이 여러 장면에서 잡힌 것 합치기(닉네임·성·결과·시간 표시가 같으면 한 판)
rows = C['battles']
# 2) 리플레이 팝업 시각 → 분석기가 찾은 판이 있는지
pop_times = []
for p in C['pops']:
    fs = sorted(int(f[:5]) for f in p['frames'])
    pop_times.append(((fs[0] - 1) / 2, (fs[-1] - 1) / 2, tuple(p['key'])))
found = [b['t'] for b in A['battles']]
def has_battle(t0, t1):
    return any(t0 - 1.5 <= t <= t1 + 1.0 for t in found)
popkeys = {}
for t0, t1, k in pop_times:
    popkeys.setdefault(k, []).append((t0, t1, has_battle(t0, t1)))

att_cnt = collections.Counter(r['att'] for r in rows)
print(f"목록 행 {len(rows)}개 (글자 인식 잡음 포함) · 리플레이 분석 {len(A['battles'])}판")
print("\n[공격자별 목록 행 수] 5가 아닌 사람:")
for a, n in sorted(att_cnt.items(), key=lambda x: (x[1], x[0])):
    if n != 5: print(f"  {a}: {n}")
print("\n[리플레이가 없거나 분석기가 못 찾은 목록 행]")
for r in rows:
    k = (r['att'], r['tag'], r['def'])
    ps = popkeys.get(k, [])
    if not ps:
        print(f"  {r['att']} → {r['tag']} {r['def']} ({r['res']}, {r['time']}) : 리플레이 화면이 영상에 없음(열지 않았거나 이름 인식이 다름)")
    elif not any(ok for _, _, ok in ps):
        print(f"  {r['att']} → {r['tag']} {r['def']} ({r['res']}) : 리플레이는 {ps[0][0]:.1f}초에 보였으나 분석기가 놓침")
