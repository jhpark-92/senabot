/* 길드전 전투 기록 영상 분석
 * 화면 녹화 영상의 '전투 기록' 목록과 '리플레이' 팝업에서
 *   - 리플레이 팝업: 공격덱·방어덱 영웅 아이콘 3개씩 (+ 앞줄/뒷줄)
 *   - 바로 전 목록 화면: 팝업의 두 프로필 사진과 같은 행을 찾아 WIN/LOSE
 * 를 뽑는다. 프레임은 {width, height, data(RGBA)} 형태만 받는 순수 함수라
 * 브라우저(canvas)와 node(ffmpeg rawvideo) 양쪽에서 같은 코드로 돈다.
 * 좌표 기준: 1340×1070 녹화 화면 (다른 크기는 비율로 환산).
 */
(function (root) {
  'use strict';
  const BW = 1340, BH = 1070;

  // ---------- 픽셀 도우미 ----------
  function sx(f, x) { return Math.round(x * f.width / BW); }
  function sy(f, y) { return Math.round(y * f.height / BH); }
  function px(f, x, y) { const i = (y * f.width + x) * 4; return [f.data[i], f.data[i + 1], f.data[i + 2]]; }
  function lum(c) { return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]; }
  function sat(c) { const mx = Math.max(c[0], c[1], c[2]), mn = Math.min(c[0], c[1], c[2]); return mx ? (mx - mn) / mx * 255 : 0; }
  // 기준 좌표 (x,y,w,h) 영역 평균 [r,g,b,lum,sat]
  function stats(f, x, y, w, h) {
    const x0 = sx(f, x), y0 = sy(f, y), x1 = Math.max(x0 + 1, sx(f, x + w)), y1 = Math.max(y0 + 1, sy(f, y + h));
    let r = 0, g = 0, b = 0, s = 0, n = 0;
    const step = Math.max(1, Math.floor((x1 - x0) / 24));
    for (let yy = y0; yy < y1; yy += step) for (let xx = x0; xx < x1; xx += step) {
      const c = px(f, xx, yy); r += c[0]; g += c[1]; b += c[2]; s += sat(c); n++;
    }
    r /= n; g /= n; b /= n;
    return { r, g, b, lum: 0.299 * r + 0.587 * g + 0.114 * b, sat: s / n };
  }
  // 기준 좌표 영역을 gw×gh RGB로 줄여 정규화한 특징 벡터
  function feature(f, x, y, w, h, gw, gh) {
    const v = new Float32Array(gw * gh * 3);
    const x0 = x * f.width / BW, y0 = y * f.height / BH, cw = w * f.width / BW / gw, ch = h * f.height / BH / gh;
    let k = 0;
    for (let j = 0; j < gh; j++) for (let i = 0; i < gw; i++) {
      let r = 0, g = 0, b = 0, n = 0;
      const xa = Math.floor(x0 + i * cw), xb = Math.max(xa + 1, Math.floor(x0 + (i + 1) * cw));
      const ya = Math.floor(y0 + j * ch), yb = Math.max(ya + 1, Math.floor(y0 + (j + 1) * ch));
      for (let yy = ya; yy < yb; yy++) for (let xx = xa; xx < xb; xx++) { const c = px(f, xx, yy); r += c[0]; g += c[1]; b += c[2]; n++; }
      v[k++] = r / n; v[k++] = g / n; v[k++] = b / n;
    }
    let m = 0; for (const a of v) m += a; m /= v.length;
    let sd = 0; for (const a of v) sd += (a - m) ** 2; sd = Math.sqrt(sd / v.length) + 1e-6;
    for (let i = 0; i < v.length; i++) v[i] = (v[i] - m) / sd;
    return v;
  }
  function dist(a, b) { let s = 0; for (let i = 0; i < a.length; i++) s += (a[i] - b[i]) ** 2; return s / a.length; }

  // ---------- 리플레이 팝업 ----------
  const SLOT_X = [519, 607, 695, 783, 871], ICON = 82;
  const TEAM_Y = { att: 293, def: 457 };      // 뒷줄(B) 위치, 앞줄(F)은 +49
  const AVATAR = { att: [195, 317], def: [193, 480] };   // 팝업 프로필 얼굴 상자 왼쪽 위 (80×80)

  function isPopup(f) {
    // 아래 취소·확인 단추 줄은 어둡고, 두 팀 칸(흰 판)은 밝다
    const bar = [stats(f, 300, 830, 60, 30), stats(f, 1000, 830, 60, 30), stats(f, 640, 900, 60, 20)];
    const panel = [stats(f, 180, 440, 300, 6), stats(f, 950, 440, 150, 6), stats(f, 400, 640, 500, 10)];
    return bar.every(s => s.lum < 90) && panel.every(s => s.lum > 185);
  }
  function popupSlots(f, side) {
    const out = [];
    SLOT_X.forEach((x, c) => {
      let best = null;
      [['B', TEAM_Y[side]], ['F', TEAM_Y[side] + 49]].forEach(([line, y]) => {
        const s = stats(f, x + 6, y + 6, ICON - 12, ICON - 30);
        if (!best || s.sat > best.sat) best = { sat: s.sat, line, y };
      });
      if (best.sat > 60) out.push({ col: c, line: best.line, x, y: best.y });
    });
    return out;
  }
  function iconFeature(f, x, y) { return feature(f, x + 8, y + 4, 54, 42, 18, 14); }   // 얼굴 부분 (배지·별·레벨 제외)
  function readPopup(f) {
    const teams = {};
    for (const side of ['att', 'def']) {
      const slots = popupSlots(f, side);
      if (slots.length !== 3) return null;
      teams[side] = slots.map(s => ({ col: s.col, line: s.line, box: [s.x, s.y, ICON, ICON], vec: iconFeature(f, s.x, s.y) }));
    }
    return {
      att: teams.att, def: teams.def,
      attAvatar: feature(f, AVATAR.att[0], AVATAR.att[1], 80, 80, 12, 12),
      defAvatar: feature(f, AVATAR.def[0], AVATAR.def[1], 80, 80, 12, 12),
    };
  }

  // ---------- 전투 기록 목록 ----------
  // 가운데 WIN/LOSE 삼각형 기둥(x≈695)이 행마다 어두운 띠로 나타난다
  function listRows(f) {
    const x = sx(f, 695), y0 = sy(f, 140), y1 = sy(f, 935);
    const rowsPx = [];
    let start = -1;
    for (let y = y0; y <= y1; y++) {
      const dark = lum(px(f, x, y)) < 175 && lum(px(f, x - sx(f, 20), y)) < 190;
      if (dark && start < 0) start = y;
      if ((!dark || y === y1) && start >= 0) { rowsPx.push([start, y]); start = -1; }
    }
    const minH = sy(f, 105), maxH = sy(f, 150);
    return rowsPx.filter(([a, b]) => b - a >= minH && b - a <= maxH && a > y0 + 1 && b < y1 - 1).map(([a, b]) => {
      const yc = (a + b) / 2 * BH / f.height;     // 기준 좌표
      const tri = stats(f, 650, yc - 45, 90, 25);  // 삼각형 윗부분 색: WIN 금색 / LOSE 회보라
      return {
        yc, result: tri.r - tri.b > 25 ? 'win' : 'lose', tri,
        attAvatar: feature(f, 282, yc - 33, 60, 60, 12, 12),
        defAvatar: feature(f, 1052, yc - 33, 60, 60, 12, 12),
      };
    });
  }
  function isList(f) {
    const t = stats(f, 560, 75, 220, 40);           // '전투 기록' 제목 띠
    return !isPopup(f) && t.lum > 150 && listRows(f).length >= 2;
  }

  // ---------- 영상 전체 ----------
  /* frames: 시간순 프레임 반복자 (async iterable of {t, frame}) / onProgress(t)
   * 반환: battles [{t, att:[icon], def:[icon], result, matchScore}] */
  async function analyze(frames, onProgress) {
    let lastList = null;
    let cur = null;          // 진행 중인 팝업
    const out = [];
    const finish = () => {
      if (!cur) return;
      const p = cur.best;
      let match = null;
      if (lastList) {
        for (const r of lastList.rows) {
          const d = dist(p.attAvatar, r.attAvatar) + dist(p.defAvatar, r.defAvatar);
          if (!match || d < match.d) match = { d, row: r };
        }
      }
      out.push({ t: cur.t, att: p.att, def: p.def, result: match ? match.row.result : null, matchScore: match ? match.d : null });
      cur = null;
    };
    const thumbs = (frame, p) => { if (frame.crop) [...p.att, ...p.def].forEach(ic => { ic.thumb = frame.crop(ic.box); }); };
    for await (const { t, frame } of frames) {
      if (onProgress) onProgress(t);
      if (isPopup(frame)) {
        const p = readPopup(frame);
        if (!p) continue;
        if (cur && dist(cur.best.attAvatar, p.attAvatar) + dist(cur.best.defAvatar, p.defAvatar) < 0.5
            && p.att.every((a, i) => dist(a.vec, cur.best.att[i].vec) < 0.5)) {
          cur.n++;
          if (cur.n === 2) { cur.best = p; thumbs(frame, p); }   // 팝업이 다 열린 두 번째 장면으로 교체
          continue;
        }
        finish();
        thumbs(frame, p);
        cur = { t, best: p, n: 1 };
      } else {
        finish();
        const rows = listRows(frame);
        if (rows.length >= 2 && stats(frame, 560, 75, 220, 40).lum > 150) lastList = { t, rows };
      }
    }
    finish();
    return out;
  }

  // ---------- 아이콘 → 영웅 ----------
  const ICON_TH = 0.35;
  function quantize(v) { return Array.from(v, a => Math.max(-127, Math.min(127, Math.round(a * 25)))); }
  function dequantize(q) { return Float32Array.from(q, a => a / 25); }
  /* library: [{hero, vec(Float32Array)}] → {hero, d} | null */
  function identify(vec, library) {
    let best = null;
    for (const e of library) { const d = dist(vec, e.vec); if (!best || d < best.d) best = { hero: e.hero, d }; }
    return best && best.d < ICON_TH ? best : (best ? Object.assign({ weak: true }, best) : null);
  }
  /* 사전에 없는 아이콘끼리 묶기 → [{vec, members:[icon]}] */
  function clusterUnknown(icons) {
    const groups = [];
    for (const ic of icons) {
      let best = null;
      groups.forEach((g, k) => { const d = dist(g.vec, ic.vec); if (d < ICON_TH && (!best || d < best.d)) best = { d, k }; });
      if (best) groups[best.k].members.push(ic);
      else groups.push({ vec: ic.vec, members: [ic] });
    }
    return groups.sort((a, b) => b.members.length - a.members.length);
  }

  const API = { BW, BH, isPopup, isList, readPopup, listRows, analyze, identify, clusterUnknown, quantize, dequantize, dist, ICON_TH, stats };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.GwVideo = API;
})(typeof window !== 'undefined' ? window : this);
