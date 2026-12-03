"""길드전 전투 기록 녹화 영상을 Mac에서 분석해 임시 브랜치(gw-video-tmp)로 올린다.
   사용: Sena_Bot 폴더에서
     git fetch -q origin && git show origin/main:tools/gw_analyze.py | python3 - "data/길드전/8라운드 방어.mp4" defense 8라운드
   - 두 번째 값: 이 영상이 우리 길드의 attack(공격 기록) / defense(방어 기록) 인지
   - 세 번째 값: 라운드 이름
   - 분석 코드는 사이트와 같은 static/gw_video.js(origin/main). 닉네임은 올리지 않고 덱·위치·승패만.
   - 승패(result)는 화면의 WIN/LOSE 그대로 = 우리 길드원 기준 (공격 기준 변환은 사이트에서 저장할 때)."""
import json, os, shutil, subprocess, sys

VIDEO = os.path.abspath(sys.argv[1])
OURS = sys.argv[2] if len(sys.argv) > 2 else 'attack'
ROUND = sys.argv[3] if len(sys.argv) > 3 else ''
PUSH = '--no-push' not in sys.argv
REF = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--ref=')), 'origin/main')
assert OURS in ('attack', 'defense'), 'attack 또는 defense'
W = '/tmp/sena_gw2'
shutil.rmtree(W, ignore_errors=True)
os.makedirs(f'{W}/js', exist_ok=True)
with open(f'{W}/js/gw_video.js', 'w') as f:
    f.write(subprocess.run(['git', 'show', f'{REF}:static/gw_video.js'], capture_output=True, text=True, check=True).stdout)

RUN = r"""
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const G = require('./gw_video.js');
const file = process.argv[2], OUT = process.argv[3], fps = 2.5;
fs.mkdirSync(OUT + '/ic', { recursive: true });
const [W, H] = execFileSync('ffprobe', ['-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0', file]).toString().trim().split(',').map(Number);
let n = 0;
function crop(frame, box) {
  const [x0, y0, w, h] = G.toPx(frame, box), S = 64, buf = Buffer.alloc(S*S*3);
  for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) {
    const x = Math.min(W - 1, Math.floor(x0+(i+0.5)*w/S)), y = Math.min(H - 1, Math.floor(y0+(j+0.5)*h/S)), k = (y*frame.width+x)*4;
    buf[(j*S+i)*3]=frame.data[k]; buf[(j*S+i)*3+1]=frame.data[k+1]; buf[(j*S+i)*3+2]=frame.data[k+2]; }
  const p = OUT + '/ic/' + String(n++).padStart(5, '0') + '.ppm';
  fs.writeFileSync(p, Buffer.concat([Buffer.from('P6\n64 64\n255\n'), buf])); return p;
}
async function* frames(rate) {
  const size = W*H*4; const ff = spawn('ffmpeg', ['-v','error','-i', file, '-vf', 'fps='+rate, '-f','rawvideo','-pix_fmt','rgba','-']);
  let buf = Buffer.alloc(0), i = 0;
  try {
    for await (const chunk of ff.stdout) { buf = Buffer.concat([buf, chunk]); while (buf.length >= size) { const data = Buffer.from(buf.subarray(0, size)); buf = buf.subarray(size); const frame = { width: W, height: H, data }; frame.crop = b => crop(frame, b); yield { t: i++/rate, frame }; } }
  } finally { ff.kill(); }
}
(async () => {
  let T = null;
  for await (const { frame } of frames(1)) { T = G.calibrate(frame); if (T) break; }   // 화면 배율·위치
  console.log('화면 맞추기', T ? Object.fromEntries(Object.entries(T).map(([k, v]) => [k, +v.toFixed(4)])) : '실패(기본 비율 사용)');
  const trace = [];
  const out = await G.analyze(frames(fps), null, { trace, calib: T });
  fs.writeFileSync(OUT + '/trace.json', JSON.stringify(trace));
  const icons = out.flatMap(b => [...b.att, ...b.def]); const groups = G.clusterUnknown(icons);
  groups.forEach((g, gi) => g.members.forEach(ic => { ic.g = gi; }));
  const pack = a => ({ g: a.g, line: a.line, col: a.col, vec: G.quantize(a.vec), img: a.thumb });
  fs.writeFileSync(OUT + '/battles.json', JSON.stringify({ size: fs.statSync(file).size, name: file.split('/').pop(), calib: T,
    battles: out.map(b => ({ t: b.t, result: b.result, unsure: b.unsure, att: b.att.map(pack), def: b.def.map(pack) })),
    groups: groups.map(g => ({ n: g.members.length })) }));
  console.log('판', out.length, '· 승', out.filter(b => b.result === 'win').length, '· 패', out.filter(b => b.result === 'lose').length,
    '· 승패 확인 필요', out.filter(b => b.unsure).length, '· 아이콘 묶음', groups.length);
})();
"""
with open(f'{W}/js/run.js', 'w') as f:
    f.write(RUN)
subprocess.run(['node', 'run.js', VIDEO, f'{W}/seed'], cwd=f'{W}/js', check=True)

D = json.load(open(f'{W}/seed/battles.json'))
os.makedirs(f'{W}/export/ic', exist_ok=True)
conv = {}
def jpg(p):
    if p not in conv:
        q = f'{W}/export/ic/{len(conv):05d}.jpg'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-q:v', '3', q], check=True)
        conv[p] = os.path.basename(q)
    return conv[p]
icons = {}
for b in D['battles']:
    for x in b['att'] + b['def']:
        L = icons.setdefault(x['g'], [])
        if len(L) < 3:
            L.append({'vec': x['vec'], 'img': jpg(x['img'])})
json.dump({'video': D['name'], 'size': D['size'], 'ours': OURS, 'round': ROUND, 'calib': D['calib'],
           'battles': [{'t': b['t'], 'result': b['result'], 'unsure': bool(b.get('unsure')),
                        'att': [[x['g'], x['line'], x['col']] for x in b['att']], 'def': [[x['g'], x['line'], x['col']] for x in b['def']]} for b in D['battles']],
           'groups': [{'g': g, 'n': D['groups'][g]['n'], 'icons': icons.get(g, [])} for g in range(len(D['groups']))]},
          open(f'{W}/export/gw_video_export.json', 'w'))
shutil.copy(f'{W}/seed/trace.json', f'{W}/export/trace.json')
if PUSH:
    origin = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True).stdout.strip()
    ex = f'{W}/export'
    for cmd in (['git', 'init', '-q', '-b', 'gw-video-tmp'], ['git', 'add', '-A'],
                ['git', '-c', 'user.name=senabot', '-c', 'user.email=senabot@local', 'commit', '-q', '-m', '임시: 길드전 영상 분석 결과'],
                ['git', 'push', '-q', '-f', origin, 'gw-video-tmp']):
        subprocess.run(cmd, cwd=ex, check=True)
    print('완료: gw-video-tmp 브랜치로 올렸습니다.')
