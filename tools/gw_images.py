"""길드전 전투 기록 '이미지 폴더'(한 판 = 한 장: 위 목록 행 + 아래 리플레이 덱)를 Mac에서 분석해 임시 브랜치(gw-video-tmp)로 올린다.
   사용: Sena_Bot 폴더에서
     git fetch -q origin && git show origin/main:tools/gw_images.py | python3 - "data/길드전/9라운드 공격" attack 9라운드
   - 파일 이름: 001_공격승리.png / 002_공격패배.png ... (승리·패배 = 우리 길드원 기준, 번호순 = 판 순서)
   - 두 번째 값: attack(공격 기록) / defense(방어 기록), 세 번째 값: 라운드 이름
   - 덱 읽기는 사이트와 같은 static/gw_video.js(readPopup). 이미지 배율·위치는 아이콘 사전(사이트 /gw-icons)에 가장 잘 맞는 값으로 맞춘다.
   - 닉네임은 올리지 않고 덱·위치·승패만."""
import json, os, shutil, subprocess, sys, unicodedata, urllib.request

FOLDER = os.path.abspath(sys.argv[1])
OURS = sys.argv[2] if len(sys.argv) > 2 else 'attack'
ROUND = sys.argv[3] if len(sys.argv) > 3 else ''
PUSH = '--no-push' not in sys.argv
REF = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--ref=')), 'origin/main')
JS = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--js=')), None)        # 시험용: gw_video.js 파일 직접 지정
BRANCH = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--branch=')), 'gw-video-tmp')
SITE = 'https://senabot-production.up.railway.app'
assert OURS in ('attack', 'defense'), 'attack 또는 defense'
W = '/tmp/sena_gw_img'
shutil.rmtree(W, ignore_errors=True)
os.makedirs(f'{W}/js', exist_ok=True)
with open(f'{W}/js/gw_video.js', 'w') as f:
    f.write(open(JS).read() if JS else subprocess.run(['git', 'show', f'{REF}:static/gw_video.js'], capture_output=True, text=True, check=True).stdout)
# 펫 사전 {펫 이름: [특징 벡터(양자화)]} — 없으면 빈 사전 (펫은 묶음으로만 내보냄)
pets = subprocess.run(['git', 'show', f'{REF}:static/gw_pets.json'], capture_output=True, text=True)
json.dump(json.loads(pets.stdout) if pets.returncode == 0 else {}, open(f'{W}/js/pets.json', 'w'), ensure_ascii=False)
with urllib.request.urlopen(SITE + '/gw-icons', timeout=30) as r:
    lib = [{'hero': x['hero'], 'vec': json.loads(x['vec']) if isinstance(x['vec'], str) else x['vec']} for x in json.load(r)['icons']]
json.dump(lib, open(f'{W}/js/lib.json', 'w'))

files = []
for name in sorted(os.listdir(FOLDER)):
    n = unicodedata.normalize('NFC', name)
    if not n.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
        continue
    res = 'win' if ('승리' in n or 'win' in n.lower()) else 'lose' if ('패배' in n or 'lose' in n.lower()) else None
    files.append({'path': os.path.join(FOLDER, name), 'name': n, 'result': res})
json.dump(files, open(f'{W}/js/files.json', 'w'), ensure_ascii=False)
print('이미지', len(files), '· 승', sum(f['result'] == 'win' for f in files), '· 패', sum(f['result'] == 'lose' for f in files),
      '· 승패 모름', sum(f['result'] is None for f in files))

RUN = r"""
const { execFileSync } = require('child_process');
const fs = require('fs');
const G = require('./gw_video.js');
const files = require('./files.json'), lib = require('./lib.json').map(e => ({ hero: e.hero, vec: G.dequantize(e.vec) }));
const OUT = process.argv[2];
fs.mkdirSync(OUT + '/ic', { recursive: true });
function load(p) {
  const [w, h] = execFileSync('ffprobe', ['-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0', p]).toString().trim().split(',').map(Number);
  const data = execFileSync('ffmpeg', ['-v','error','-i', p, '-frames:v','1','-f','rawvideo','-pix_fmt','rgba','-'], { maxBuffer: 1 << 28 });
  return { width: w, height: h, data };
}
// 배율·위치: 뒷줄 첫 칸(기준 519,293)이 이미지의 (X1,Y1)에 오도록, 배율 s. 아이콘 사전과의 거리 합이 가장 작은 값
function fit(frames) {
  const score = T => { let s = 0;
    for (const f of frames) { f.T = T; const p = G.readPopup(f); if (!p) return Infinity;
      for (const ic of [...p.att, ...p.def]) { let b = Infinity; for (const e of lib) { const d = G.dist(ic.vec, e.vec); if (d < b) b = d; } s += b; } }
    return s; };
  const mk = (s, X1, Y1) => ({ sx: s, sy: s, ox: X1 - 519 * s, oy: Y1 - 293 * s });
  const f0 = frames[0], k = f0.width / 1414;            // 1414px 폭 이미지 기준 첫 칸 위치 어림값에서 시작
  let best = { v: Infinity };
  for (let s = 1.17 * k; s <= 1.33 * k; s += 0.015 * k) for (let X1 = 520 * k; X1 <= 565 * k; X1 += 3 * k) for (let Y1 = 285 * k; Y1 <= 320 * k; Y1 += 3 * k) {
    const v = score(mk(s, X1, Y1)); if (v < best.v) best = { v, s, X1, Y1 }; }
  if (!isFinite(best.v)) return null;
  const c = best;
  for (let s = c.s - 0.01 * k; s <= c.s + 0.01 * k; s += 0.002 * k) for (let X1 = c.X1 - 3 * k; X1 <= c.X1 + 3 * k; X1 += 0.5 * k) for (let Y1 = c.Y1 - 3 * k; Y1 <= c.Y1 + 3 * k; Y1 += 0.5 * k) {
    const v = score(mk(s, X1, Y1)); if (v < best.v) best = { v, s, X1, Y1 }; }
  return Object.assign(mk(best.s, best.X1, best.Y1), { fit: best.v / (frames.length * 6) });
}
let n = 0;
function crop(frame, box) {
  const [x0, y0, w, h] = G.toPx(frame, box), S = 64, buf = Buffer.alloc(S*S*3);
  for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) {
    const x = Math.min(frame.width - 1, Math.floor(x0+(i+0.5)*w/S)), y = Math.min(frame.height - 1, Math.floor(y0+(j+0.5)*h/S)), k = (y*frame.width+x)*4;
    buf[(j*S+i)*3]=frame.data[k]; buf[(j*S+i)*3+1]=frame.data[k+1]; buf[(j*S+i)*3+2]=frame.data[k+2]; }
  const p = OUT + '/ic/' + String(n++).padStart(5, '0') + '.ppm';
  fs.writeFileSync(p, Buffer.concat([Buffer.from('P6\n64 64\n255\n'), buf])); return p;
}
const Ts = {}, out = [], fail = [];
files.forEach((fi, i) => {
  const f = load(fi.path), key = f.width + 'x' + f.height;
  if (!(key in Ts)) {
    const same = files.slice(i, i + 30).filter((_, j) => j % 10 === 0).map(x => load(x.path)).filter(x => x.width === f.width && x.height === f.height);
    Ts[key] = fit(same.length ? same : [f]);
    console.log('이미지 크기', key, '배율·위치', Ts[key] ? Object.fromEntries(Object.entries(Ts[key]).map(([k, v]) => [k, +v.toFixed(4)])) : '실패');
  }
  if (!Ts[key]) { fail.push(fi.name); return; }
  f.T = Ts[key];
  const p = G.readPopup(f);
  if (!p) { fail.push(fi.name); return; }
  [...p.att, ...p.def, p.attPet, p.defPet].forEach(ic => { ic.thumb = crop(f, ic.box); });
  out.push({ t: i + 1, file: fi.name, result: fi.result, unsure: !fi.result, att: p.att, def: p.def, pets: [p.attPet, p.defPet] });
});
const icons = out.flatMap(b => [...b.att, ...b.def]); const groups = G.clusterUnknown(icons);
groups.forEach((g, gi) => g.members.forEach(ic => { ic.g = gi; }));
const known = icons.filter(ic => { const m = G.identify(ic.vec, lib); return m && !m.weak; }).length;
const pack = a => ({ g: a.g, line: a.line, col: a.col, vec: G.quantize(a.vec), img: a.thumb });
// 펫: 따로 묶고, 펫 사전과 가장 가까운 이름 (거리 0.35 미만일 때만)
const petLib = Object.entries(require('./pets.json')).flatMap(([name, vs]) => vs.map(v => ({ hero: name, vec: G.dequantize(v) })));
const petIcons = out.flatMap(b => b.pets), petGroups = G.clusterUnknown(petIcons);
petGroups.forEach((g, gi) => { g.members.forEach(ic => { ic.g = gi; }); const m = petLib.length ? G.identify(g.vec, petLib) : null; g.name = m && !m.weak ? m.hero : null; g.d = m ? m.d : null; });
fs.writeFileSync(OUT + '/battles.json', JSON.stringify({ calib: Object.values(Ts)[0],
  battles: out.map(b => ({ t: b.t, file: b.file, result: b.result, unsure: b.unsure, att: b.att.map(pack), def: b.def.map(pack), pets: b.pets.map(pack) })),
  groups: groups.map(g => ({ n: g.members.length })), petGroups: petGroups.map(g => ({ n: g.members.length, name: g.name, d: g.d })) }));
console.log('펫 묶음', petGroups.length, petGroups.map(g => (g.name || '?') + ' ' + g.members.length).join(', '));
console.log('판', out.length, '· 못 읽은 이미지', fail.length, fail.slice(0, 10), '· 아이콘', icons.length, '중 사전에 있는 것', known, '· 아이콘 묶음', groups.length);
"""
with open(f'{W}/js/run.js', 'w') as f:
    f.write(RUN)
subprocess.run(['node', 'run.js', f'{W}/seed'], cwd=f'{W}/js', check=True)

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
petIcons = {}
for b in D['battles']:
    for x in b['pets']:
        L = petIcons.setdefault(x['g'], [])
        if len(L) < 3:
            L.append({'vec': x['vec'], 'img': jpg(x['img'])})
label = os.path.basename(FOLDER.rstrip('/'))
json.dump({'video': unicodedata.normalize('NFC', label), 'size': len(D['battles']), 'ours': OURS, 'round': ROUND, 'calib': D['calib'], 'source': 'images',
           'battles': [{'t': b['t'], 'result': b['result'], 'unsure': bool(b.get('unsure')),
                        'att': [[x['g'], x['line'], x['col']] for x in b['att']], 'def': [[x['g'], x['line'], x['col']] for x in b['def']],
                        'pets': [x['g'] for x in b['pets']]} for b in D['battles']],
           'groups': [{'g': g, 'n': D['groups'][g]['n'], 'icons': icons.get(g, [])} for g in range(len(D['groups']))],
           'pet_groups': [{'g': g, 'n': x['n'], 'name': x['name'], 'icons': petIcons.get(g, [])} for g, x in enumerate(D['petGroups'])]},
          open(f'{W}/export/gw_video_export.json', 'w'), ensure_ascii=False)
if PUSH:
    origin = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True).stdout.strip()
    ex = f'{W}/export'
    for cmd in (['git', 'init', '-q', '-b', 'gw-video-tmp'], ['git', 'add', '-A'],
                ['git', '-c', 'user.name=senabot', '-c', 'user.email=senabot@local', 'commit', '-q', '-m', '임시: 길드전 이미지 분석 결과'],
                ['git', 'push', '-q', '-f', origin, f'HEAD:{BRANCH}']):
        subprocess.run(cmd, cwd=ex, check=True)
    print(f'완료: {BRANCH} 브랜치로 올렸습니다.')
