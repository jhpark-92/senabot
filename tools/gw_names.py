"""길드전 전투 기록 이미지 폴더에서 닉네임을 읽어 Mac에만 파일로 남긴다(저장소에는 올리지 않음).
   사용: Sena_Bot 폴더에서
     git fetch -q origin && git show origin/main:tools/gw_names.py | python3 - "data/길드전/9라운드 공격" "data/길드전/9라운드 방어" "data/길드전/8라운드 공격.mp4"
     (이미지 폴더 또는 영상 파일. 영상은 사이트에 이미 저장된 그 영상의 전적 판 시각에서 이름을 읽음)
   → data/길드전/길드전_닉네임.json (data 폴더는 git 제외). 사이트 '분석' 탭 > 8. 길드원별 > '닉네임 파일 올리기'로 올리면 서버에만 저장.
   - 글자 인식: macOS Vision (한국어). 판 구분 키는 이미지 분석(tools/gw_images.py)과 같은 '폴더이름|이미지 수|번호×10'.
   - 위 칸(공격한 사람)·아래 칸(방어한 사람) 이름. 우리 길드원이 누군지는 사이트가 전적의 '우리 공격/우리 방어'로 판단.
   - 한자 등 못 읽는 이름은 data/길드전/닉네임_고침.json 에 {"잘못 읽힌 이름": "바른 이름"} 으로 적어 두면 매번 고쳐 저장."""
import json, os, re, shutil, subprocess, sys, unicodedata, urllib.request

SWIFT = r'''
import Foundation
import Vision
import AppKit
for p in CommandLine.arguments.dropFirst() {
    guard let img = NSImage(contentsOfFile: p), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { print("{}"); continue }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["ko-KR", "en-US"]
    req.usesLanguageCorrection = false
    try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
    var items: [[String: Any]] = []
    for o in req.results ?? [] {
        guard let t = o.topCandidates(1).first else { continue }
        let b = o.boundingBox
        items.append(["t": t.string, "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height])
    }
    if let d = try? JSONSerialization.data(withJSONObject: ["items": items]), let s = String(data: d, encoding: .utf8) { print(s) }
}
'''
W = '/tmp/sena_gw_names'
os.makedirs(W, exist_ok=True)
open(f'{W}/ocr.swift', 'w').write(SWIFT)
subprocess.run(['swiftc', '-O', '-o', f'{W}/ocr', f'{W}/ocr.swift'], check=True)

TAG = re.compile(r'^(외성|본성|내성|성)\s*\d*$')
LV = re.compile(r'[VvYy]\W*\d0\b|^\d+(?:[.,:]\d+)?$|\d[.,:]\d0')        # 영웅 레벨(LV.30, 7.30, 30) 등. '수완37' 같은 이름은 통과
def clean(t):
    t = re.sub(r'[*®©™①-⑳☆★§]', '', t)
    t = re.sub(r'^[^0-9A-Za-z가-힣ㄱ-ㅎ]+|[^0-9A-Za-z가-힣ㄱ-ㅎ]+$', '', t).strip()   # 앞뒤 기호
    return '' if (not t or TAG.match(t) or LV.search(t) or len(t) > 20) else t
def cands(items, x0, x1, y0, y1):
    return [c for c in (clean(i['t']) for i in items if x0 <= i['x'] <= x1 and y0 <= i['y'] <= y1) if c]
# 이름 자리(왼쪽 위 기준 0~1): 아래 덱 칸(위=공격, 아래=방어)과 맨 위 목록 행(왼쪽=공격, 오른쪽=방어) 두 곳
BOX = {'att': [(0.15, 0.30, 0.44, 0.60), (0.0, 0.25, 0.15, 0.27)], 'def': [(0.15, 0.30, 0.78, 0.92), (0.52, 0.72, 0.20, 0.30)]}

OUT = os.path.abspath('data/길드전/길드전_닉네임.json')
names = json.load(open(OUT)) if os.path.exists(OUT) else {}
VIDEO_EXT = ('.mp4', '.mov', '.mkv', '.webm', '.m4v')
SITE = 'https://senabot-production.up.railway.app'
recs = None

def video_names(items):
    """영상 한 프레임: '리플레이' 제목과 '다시 보기를 재생합니다' 사이, 덱 왼쪽(x 0.15~0.42)의 글자. 위쪽 절반=공격, 아래=방어."""
    top = [i['y'] for i in items if '리플레이' in i['t']]
    bot = [i['y'] for i in items if '다시' in i['t'] and '보기' in i['t']]
    if not top or not bot:
        return {'att': [], 'def': []}
    y0, y1 = top[0] + 0.03, bot[0] - 0.02
    mid = (y0 + y1) / 2
    near = [i for i in items if 0.15 <= i['x'] <= 0.42 and y0 <= i['y'] <= y1]
    return {'att': [c for c in (clean(i['t']) for i in near if i['y'] < mid) if c],
            'def': [c for c in (clean(i['t']) for i in near if i['y'] >= mid) if c]}

for src in sys.argv[1:]:
    src = os.path.abspath(src)
    label = unicodedata.normalize('NFC', os.path.basename(src.rstrip('/')))
    if label.lower().endswith(VIDEO_EXT):
        # 영상: 사이트에 저장된 전적 중 이 영상(파일 크기로 찾음)의 판 시각마다 프레임 3장(0·0.4·0.8초 뒤)을 읽는다
        if recs is None:
            with urllib.request.urlopen(SITE + '/gw-records', timeout=60) as r:
                recs = json.load(r)['records']
        size = str(os.path.getsize(src))
        keys = sorted({r['vkey'] for r in recs if r.get('vkey', '').rsplit('|', 2)[-2:-1] == [size]}, key=lambda k: int(k.rsplit('|', 1)[1]))
        fd = f'{W}/frames'
        shutil.rmtree(fd, ignore_errors=True)
        os.makedirs(fd)
        paths = []
        for i, k in enumerate(keys):
            t = int(k.rsplit('|', 1)[1]) / 10
            for j, dt in enumerate((0, 0.4, 0.8)):
                p = f'{fd}/{i:04d}_{j}.png'
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{t + dt:.2f}', '-i', src, '-frames:v', '1', p], check=True)
                paths.append(p)
        res = subprocess.run([f'{W}/ocr', *paths], capture_output=True, text=True, check=True).stdout.splitlines() if paths else []
        frames = [video_names(json.loads(line or '{}').get('items', [])) for line in res]
        per = [{s: [c for f in frames[i * 3:i * 3 + 3] for c in f[s]] for s in ('att', 'def')} for i in range(len(keys))]
        what = f'영상 전적 {len(keys)}판'
    else:
        files = [n for n in sorted(os.listdir(src)) if unicodedata.normalize('NFC', n).lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))]
        res = subprocess.run([f'{W}/ocr', *[os.path.join(src, n) for n in files]], capture_output=True, text=True, check=True).stdout.splitlines()
        per = [{side: [c for b in BOX[side] for c in cands(json.loads(line or '{}').get('items', []), *b)] for side in BOX} for line in res]
        keys = [f'{label}|{len(files)}|{(i + 1) * 10}' for i in range(len(per))]
        what = f'이미지 {len(files)}장'
    freq = {}
    for p in per:
        for side in p:
            for c in set(p[side]):
                freq[c] = freq.get(c, 0) + 1
    # 앞에 글자 하나가 더 붙어 읽힌 표기(테두리 무늬가 글자로 읽힘)는 더 자주 나온 원래 표기로 합친다
    same = {c: c[1:] for c in freq if len(c) >= 4 and freq.get(c[1:], 0) > freq[c]}
    got = 0
    for k, p in zip(keys, per):
        p = {s: [same.get(c, c) for c in p[s]] for s in p}
        # 여러 자리·프레임에서 읽은 후보 중, 전체에서 가장 자주 나온 표기(=제대로 읽힌 표기)를 고른다
        att, de = (max(p[s], key=lambda c: (freq.get(c, 0), len(c))) if p[s] else '' for s in ('att', 'def'))
        if att or de:
            names[k] = {'att': att, 'def': de}
            got += 1
    print(f'{label}: {what} · 이름 읽음 {got}판')
# 잘못 읽힌 이름 고침표(직접 작성, Mac에만): data/길드전/닉네임_고침.json = {"잘못 읽힌 이름": "바른 이름"}
FIX = os.path.abspath('data/길드전/닉네임_고침.json')
fix = json.load(open(FIX)) if os.path.exists(FIX) else {}
for v in names.values():
    for k in ('att', 'def'):
        v[k] = fix.get(v.get(k, ''), v.get(k, ''))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(names, open(OUT, 'w'), ensure_ascii=False, indent=1)
people = {v[k] for v in names.values() for k in ('att', 'def') if v.get(k)}
print(f'저장: {OUT} · 전체 {len(names)}판 · 서로 다른 이름 {len(people)}개')
