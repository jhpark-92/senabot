#!/bin/bash
# 유튜브 길드전 공략 영상 → 화면 글자 인식 + 작은 화면 이미지 → 임시 브랜치(gw-video-tmp)로 올림. Mac에서 실행.
# 사용: Sena_Bot 폴더에서  git fetch -q && git show origin/main:tools/yt_extract.sh > /tmp/yt_extract.sh && (nohup bash /tmp/yt_extract.sh > /tmp/yt_extract.log 2>&1 &)
set -e
REPO="$HOME/Sena_Bot"
OUT=/tmp/sena_yt
rm -rf "$OUT"; mkdir -p "$OUT/export"
cat > "$OUT/ocr.swift" <<'SWIFT'
import Foundation
import Vision
import AppKit
let dir = CommandLine.arguments[1]
let files = (try FileManager.default.contentsOfDirectory(atPath: dir)).filter { $0.hasSuffix(".jpg") }.sorted()
for f in files {
    let url = URL(fileURLWithPath: dir).appendingPathComponent(f)
    guard let img = NSImage(contentsOf: url), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.recognitionLanguages = ["ko-KR", "en-US"]
    try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
    for r in req.results ?? [] {
        guard let t = r.topCandidates(1).first else { continue }
        let b = r.boundingBox
        print(String(format: "%@\t%@\t%.3f\t%.3f\t%.3f\t%.3f", f, t.string, b.minX, 1 - b.maxY, b.width, b.height))
    }
}
SWIFT
i=0
for f in "$REPO/data/각성 이브 카운터 모음 [세나리버스 길드전] (2).mp4" "$REPO/data/[세나리버스] 메이저 길드전 공격덱 템플릿 5개 + 결투장 클레미스 방덱 간단설명(타임라인에서 필요한거 보소) (3).mp4"; do
  i=$((i+1)); d="$OUT/v$i"; e="$OUT/export/v$i"
  mkdir -p "$d/f" "$e/small"
  basename "$f" > "$e/name.txt"
  ffprobe -v error -show_entries format=duration -of csv=p=0 "$f" > "$e/duration.txt"
  echo "[$i] 프레임 추출: $(cat "$e/name.txt") ($(cat "$e/duration.txt")초)"
  ffmpeg -v error -i "$f" -vf "fps=1/3,scale=1280:-2" -q:v 4 "$d/f/%05d.jpg"      # 3초마다 (글자 인식용)
  ffmpeg -v error -i "$f" -vf "fps=1/3,scale=640:-2" -q:v 7 "$e/small/%05d.jpg"   # 3초마다 작은 화면 (분석용)
  echo "[$i] 글자 인식"
  swift "$OUT/ocr.swift" "$d/f" > "$e/ocr.tsv"
done
echo "올리는 중"
cd "$OUT/export"
git init -q -b gw-video-tmp
git add -A
git -c user.name=senabot -c user.email=senabot@local commit -q -m "임시: 유튜브 공략 영상 화면·글자"
git push -q -f "$(git -C "$REPO" remote get-url origin)" gw-video-tmp
echo "완료"
