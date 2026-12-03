"""길드전 전투 기록 이미지 폴더에서 닉네임을 읽어 Mac에만 파일로 남긴다(저장소에는 올리지 않음).
   사용: Sena_Bot 폴더에서
     git fetch -q origin && git show origin/main:tools/gw_names.py | python3 - "data/길드전/9라운드 공격" "data/길드전/9라운드 방어"
   → data/길드전/길드전_닉네임.json (data 폴더는 git 제외). 사이트 '분석' 탭 > 8. 길드원별 > '닉네임 파일 올리기'로 올리면 서버에만 저장.
   - 글자 인식: macOS Vision (한국어). 판 구분 키는 이미지 분석(tools/gw_images.py)과 같은 '폴더이름|이미지 수|번호×10'.
   - 위 칸(공격한 사람)·아래 칸(방어한 사람) 이름. 우리 길드원이 누군지는 사이트가 전적의 '우리 공격/우리 방어'로 판단."""
import json, os, re, subprocess, sys, unicodedata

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
def clean(t):
    t = re.sub(r'[*®©™①-⑳]', '', t).strip()
    return '' if (not t or t.isdigit() or TAG.match(t) or len(t) > 20) else t
def pick(items, x0, x1, y0, y1):
    c = [clean(i['t']) for i in items if x0 <= i['x'] <= x1 and y0 <= i['y'] <= y1]
    c = [t for t in c if t]
    return max(c, key=len) if c else ''

OUT = os.path.abspath('data/길드전/길드전_닉네임.json')
names = json.load(open(OUT)) if os.path.exists(OUT) else {}
for folder in sys.argv[1:]:
    folder = os.path.abspath(folder)
    label = unicodedata.normalize('NFC', os.path.basename(folder.rstrip('/')))
    files = [n for n in sorted(os.listdir(folder)) if unicodedata.normalize('NFC', n).lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))]
    res = subprocess.run([f'{W}/ocr', *[os.path.join(folder, n) for n in files]], capture_output=True, text=True, check=True).stdout.splitlines()
    got = diff = 0
    for i, line in enumerate(res):
        items = json.loads(line or '{}').get('items', [])
        att = pick(items, 0.15, 0.45, 0.44, 0.60) or pick(items, 0.0, 0.35, 0.15, 0.27)     # 아래 덱 칸 이름, 없으면 위 목록 행
        de = pick(items, 0.15, 0.45, 0.78, 0.92) or pick(items, 0.55, 0.80, 0.20, 0.30)
        h_att, h_de = pick(items, 0.0, 0.35, 0.15, 0.27), pick(items, 0.55, 0.80, 0.20, 0.30)
        diff += bool(h_att and h_att != att) + bool(h_de and h_de != de)
        if att or de:
            names[f'{label}|{len(files)}|{(i + 1) * 10}'] = {'att': att, 'def': de}
            got += 1
    print(f'{label}: 이미지 {len(files)}장 · 이름 읽음 {got}판 · 위/아래 표기 다른 곳 {diff}곳(아래 덱 칸 이름 사용)')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(names, open(OUT, 'w'), ensure_ascii=False, indent=1)
people = {v[k] for v in names.values() for k in ('att', 'def') if v.get(k)}
print(f'저장: {OUT} · 전체 {len(names)}판 · 서로 다른 이름 {len(people)}개')
