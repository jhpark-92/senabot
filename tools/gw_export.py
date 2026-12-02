"""길드전 영상 분석 결과를 임시 브랜치(gw-video-tmp)로 올린다. Mac에서 한 번 실행.
   사용: Sena_Bot 폴더에서  git fetch && git show origin/main:tools/gw_export.py | python3 -
   (/tmp/sena_gw 에 있는 분석 결과를 사용. 닉네임은 올리지 않고 덱·위치·승패만.)"""
import json, subprocess, os

W = '/tmp/sena_gw'
D = json.load(open(f'{W}/seed/battles.json'))
C = json.load(open(f'{W}/clean.json'))
os.makedirs(f'{W}/export/ic', exist_ok=True)

# 글자 인식으로 닉네임까지 맞춘 승패(정답)를 리플레이 시각으로 연결
bk = {}
for b in C['battles']:
    bk.setdefault((b['att'], b['tag'], b['def']), []).append(b['res'].lower())
truth = []
for p in C['pops']:
    fs = sorted(int(f[:5]) for f in p['frames'])
    r = bk.get(tuple(p['key']))
    truth.append({'t0': (fs[0] - 1) / 2, 't1': (fs[-1] - 1) / 2, 'd': p['key'][2], 'res': r[0] if r and len(set(r)) == 1 else None})
merged = []
for t in truth:
    if merged and t['t0'] - merged[-1]['t1'] <= 1.0 and t['d'] == merged[-1]['d']:
        merged[-1]['t1'] = t['t1']; merged[-1]['res'] = merged[-1]['res'] or t['res']
    else:
        merged.append(dict(t))

conv = {}
def jpg(p):
    if p not in conv:
        q = f'{W}/export/ic/{len(conv):05d}.jpg'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-q:v', '3', q], check=True)
        conv[p] = os.path.basename(q)
    return conv[p]

used, out = set(), []
for b in D['battles']:
    ti = next((i for i, t in enumerate(merged) if t['t0'] - 1.0 <= b['t'] <= t['t1'] + 0.6), None)
    if ti is not None and ti in used:      # 같은 리플레이가 두 번 잡힌 것
        continue
    if ti is not None:
        used.add(ti)
    ocr = ti is not None and merged[ti]['res']
    out.append({'t': b['t'], 'result': merged[ti]['res'] if ocr else b['result'], 'src': 'ocr' if ocr else ('video' if b['result'] else 'none'),
                'att': [[x['g'], x['line'], x['col']] for x in b['att']], 'def': [[x['g'], x['line'], x['col']] for x in b['def']]})
icons = {}
for b in D['battles']:
    for x in b['att'] + b['def']:
        L = icons.setdefault(x['g'], [])
        if len(L) < 4:
            L.append({'vec': x['vec'], 'img': jpg(x['img'])})
json.dump({'video': D['name'], 'size': D['size'], 'battles': out,
           'groups': [{'g': g, 'n': D['groups'][g]['n'], 'icons': icons.get(g, [])} for g in range(len(D['groups']))]},
          open(f'{W}/export/gw_video_export.json', 'w'))
print('battles', len(out), 'ocr', sum(o['src'] == 'ocr' for o in out), 'images', len(conv))

# Sena_Bot 폴더에서 실행 (git show origin/main:tools/gw_export.py | python3 - 로도 실행 가능)
origin = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True).stdout.strip()
ex = f'{W}/export'
for cmd in (['git', 'init', '-q', '-b', 'gw-video-tmp'], ['git', 'add', '-A'],
            ['git', '-c', 'user.name=senabot', '-c', 'user.email=senabot@local', 'commit', '-q', '-m', '임시: 길드전 영상 분석 결과'],
            ['git', 'push', '-q', '-f', origin, 'gw-video-tmp']):
    subprocess.run(cmd, cwd=ex, check=True)
print('완료: gw-video-tmp 브랜치로 올렸습니다.')
