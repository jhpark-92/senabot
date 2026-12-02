"""길드전 영상 분석 결과를 임시 브랜치(gw-video-tmp)로 올린다. Mac에서 한 번 실행.
   사용: Sena_Bot 폴더에서  git fetch && git show origin/main:tools/gw_export.py | python3 -
   (/tmp/sena_gw 에 있는 분석 결과를 사용. 닉네임은 올리지 않고 덱·위치·승패만.)"""
import json, subprocess, os

W = '/tmp/sena_gw'
VIDEO = os.path.expanduser('~/Sena_Bot/data/길드전/길드전 공격 기록.mp4')

# 1) 최신 분석 코드(origin/main)로 영상을 다시 분석
os.makedirs(f'{W}/js', exist_ok=True)
with open(f'{W}/js/gw_video.js', 'w') as f:
    f.write(subprocess.run(['git', 'show', 'origin/main:static/gw_video.js'], capture_output=True, text=True, check=True).stdout)
RUN2 = r"""
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const G = require('./gw_video.js');
const file = process.argv[2], fps = 2.5, OUT = '/tmp/sena_gw/seed';
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT + '/ic', { recursive: true });
const [W, H] = execFileSync('ffprobe', ['-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0', file]).toString().trim().split(',').map(Number);
let n = 0;
function crop(frame, box) {
  const kx = frame.width / G.BW, ky = frame.height / G.BH, x0 = box[0]*kx, y0 = box[1]*ky, w = box[2]*kx, h = box[3]*ky, S = 64, buf = Buffer.alloc(S*S*3);
  for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) { const x = Math.floor(x0+(i+0.5)*w/S), y = Math.floor(y0+(j+0.5)*h/S), k = (y*frame.width+x)*4; buf[(j*S+i)*3]=frame.data[k]; buf[(j*S+i)*3+1]=frame.data[k+1]; buf[(j*S+i)*3+2]=frame.data[k+2]; }
  const p = OUT + '/ic/' + String(n++).padStart(5, '0') + '.ppm';
  fs.writeFileSync(p, Buffer.concat([Buffer.from('P6\n64 64\n255\n'), buf])); return p;
}
async function* frames() {
  const size = W*H*4; const ff = spawn('ffmpeg', ['-v','error','-i', file, '-vf', 'fps='+fps, '-f','rawvideo','-pix_fmt','rgba','-']);
  let buf = Buffer.alloc(0), i = 0;
  for await (const chunk of ff.stdout) { buf = Buffer.concat([buf, chunk]); while (buf.length >= size) { const data = Buffer.from(buf.subarray(0, size)); buf = buf.subarray(size); const frame = { width: W, height: H, data }; frame.crop = b => crop(frame, b); yield { t: i++/fps, frame }; } }
}
(async () => {
  const trace = [];
  const out = await G.analyze(frames(), null, { trace });
  fs.writeFileSync(OUT + '/trace.json', JSON.stringify(trace));
  const icons = out.flatMap(b => [...b.att, ...b.def]); const groups = G.clusterUnknown(icons);
  groups.forEach((g, gi) => g.members.forEach(ic => { ic.g = gi; }));
  const pack = a => ({ g: a.g, line: a.line, col: a.col, vec: G.quantize(a.vec), img: a.thumb });
  fs.writeFileSync(OUT + '/battles.json', JSON.stringify({ size: fs.statSync(file).size, name: file.split('/').pop(),
    battles: out.map(b => ({ t: b.t, result: b.result, unsure: b.unsure, att: b.att.map(pack), def: b.def.map(pack) })),
    groups: groups.map(g => ({ n: g.members.length })) }));
  console.log('analysis: battles', out.length, 'groups', groups.length);
})();
"""
with open(f'{W}/js/run2.js', 'w') as f:
    f.write(RUN2)
subprocess.run(['node', 'run2.js', VIDEO], cwd=f'{W}/js', check=True)

D = json.load(open(f'{W}/seed/battles.json'))
C = json.load(open(f'{W}/clean.json'))
import shutil
shutil.rmtree(f'{W}/export', ignore_errors=True)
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
    # 중복 판정은 분석기가 함(덱·두 프로필이 같을 때만). 정답 구간이 여러 판에 걸치면 첫 판에만 글자 인식 승패를 씀
    first = ti is not None and ti not in used
    if ti is not None:
        used.add(ti)
    ocr = first and merged[ti]['res']
    out.append({'t': b['t'], 'result': merged[ti]['res'] if ocr else b['result'], 'src': 'ocr' if ocr else ('video' if b['result'] else 'none'),
                'video_result': b['result'], 'video_unsure': bool(b.get('unsure')),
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
# 영상 없이 짝짓기 기준을 맞춰 볼 수 있게: 장면 기록 + 정답(시각·승패만, 닉네임 없음)
shutil.copy(f'{W}/seed/trace.json', f'{W}/export/trace.json')
json.dump([{'t0': t['t0'], 't1': t['t1'], 'res': t['res']} for t in merged], open(f'{W}/export/truth.json', 'w'))
# 분석기(사이트와 같은 코드) 자체 승패 정확도: 글자 인식 정답과 비교
chk = [(b, merged[next(i for i, t in enumerate(merged) if t['t0'] - 1.0 <= b['t'] <= t['t1'] + 0.6)]['res'])
       for b in D['battles'] if any(t['t0'] - 1.0 <= b['t'] <= t['t1'] + 0.6 and t['res'] for t in merged)]
okn = sum(1 for b, r in chk if b['result'] == r)
print(f"분석기 승패 일치 {okn}/{len(chk)} · 확인 표시 {sum(1 for b in D['battles'] if b.get('unsure'))}판 · 틀린 판 시각 {[round(b['t'], 1) for b, r in chk if b['result'] != r][:15]}")

# Sena_Bot 폴더에서 실행 (git show origin/main:tools/gw_export.py | python3 - 로도 실행 가능)
origin = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True).stdout.strip()
ex = f'{W}/export'
for cmd in (['git', 'init', '-q', '-b', 'gw-video-tmp'], ['git', 'add', '-A'],
            ['git', '-c', 'user.name=senabot', '-c', 'user.email=senabot@local', 'commit', '-q', '-m', '임시: 길드전 영상 분석 결과'],
            ['git', 'push', '-q', '-f', origin, 'gw-video-tmp']):
    subprocess.run(cmd, cwd=ex, check=True)
print('완료: gw-video-tmp 브랜치로 올렸습니다.')
