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
  // 기준 좌표 → 영상 픽셀. 녹화 창 크기·여백이 영상마다 달라서 calibrate()로 잰 배율·위치(f.T)가 있으면 그걸 쓴다.
  function kx(f) { return f.T ? f.T.sx : f.width / BW; }
  function ky(f) { return f.T ? f.T.sy : f.height / BH; }
  function gx(f, x) { return x * kx(f) + (f.T ? f.T.ox : 0); }
  function gy(f, y) { return y * ky(f) + (f.T ? f.T.oy : 0); }
  function sx(f, x) { return Math.round(gx(f, x)); }
  function sy(f, y) { return Math.round(gy(f, y)); }
  function baseY(f, y) { return (y - (f.T ? f.T.oy : 0)) / ky(f); }
  function toPx(f, box) { return [gx(f, box[0]), gy(f, box[1]), box[2] * kx(f), box[3] * ky(f)]; }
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
    const x0 = gx(f, x), y0 = gy(f, y), cw = w * kx(f) / gw, ch = h * ky(f) / gh;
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
  const NAME_BOX = [280, 300, 235, 300];                  // 팝업에서 두 닉네임(위=공격, 아래=방어)이 들어가는 칸
  const PET = { att: [1028, 313, 90, 90], def: [1028, 477, 90, 90] };   // 팀 줄 오른쪽 끝 펫 아이콘 (기준 좌표)
  function petFeature(f, b) { return feature(f, b[0] + 6, b[1] + 4, 62, 54, 16, 14); }   // 얼굴 부분 (+5·별 제외)

  function isPopup(f) {
    // 아래 취소·확인 단추 줄은 어둡고, 두 팀 칸(흰 판)은 밝다
    const bar = [stats(f, 300, 830, 60, 30), stats(f, 1000, 830, 60, 30), stats(f, 640, 900, 60, 20)];
    const panel = [stats(f, 180, 440, 300, 6), stats(f, 950, 440, 150, 6), stats(f, 400, 640, 500, 10)];
    return bar.every(s => s.lum < 90) && panel.every(s => s.lum > 185);
  }
  // 다섯 칸 중 아이콘이 있는 세 칸 (팀은 늘 3명). 뒷줄(B) 아이콘은 y~y+82, 앞줄(F)은 y+49~y+131이라
  // 두 줄이 겹치는 가운데는 피하고, 뒷줄만 덮는 윗부분과 앞줄만 덮는 아랫부분을 비교해 줄을 정한다.
  function popupSlots(f, side) {
    const yt = TEAM_Y[side];
    const score = s => s.sat + Math.max(0, 225 - s.lum);          // 빈 칸은 밝은 회색(채도 낮음)
    const cols = SLOT_X.map((x, c) => {
      const top = score(stats(f, x + 10, yt + 2, ICON - 20, 34));      // 뒷줄 아이콘 얼굴 윗부분
      const bot = score(stats(f, x + 10, yt + 92, ICON - 20, 34));     // 앞줄 아이콘 아랫부분(뒷줄 아이콘은 y+82에서 끝)
      const line = top >= bot ? 'B' : 'F';
      return { col: c, line, x, y: line === 'B' ? yt : yt + 49, score: Math.max(top, bot) };
    });
    const top = cols.slice().sort((a, b) => b.score - a.score);
    if (top[2].score < 45 || top[3].score > top[2].score * 0.7) return [];   // 흰 머리 등 밝은 아이콘도 잡히게 45
    return top.slice(0, 3).sort((a, b) => a.col - b.col);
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
      attPet: { box: PET.att, vec: petFeature(f, PET.att) },
      defPet: { box: PET.def, vec: petFeature(f, PET.def) },
    };
  }

  // ---------- 전투 기록 목록 ----------
  // 행 바탕(x≈575, x≈880: 이름과 삼각형 사이)은 밝고 행 사이 구분선은 어둡다 → 밝은 구간 하나가 한 행.
  // 긴 닉네임이 한쪽 열을 가려도 다른 열로 잡히게 두 열 중 밝은 값을 쓴다.
  // 그 행 가운데(x≈697)에 WIN/LOSE 삼각형(어두운 색)이 있어야 진짜 행.
  function listRows(f) {
    const xb = sx(f, 575), xb2 = sx(f, 880), xt = sx(f, 697), y0 = sy(f, 140), y1 = sy(f, 935);
    const runs = [];
    let start = -1;
    for (let y = y0; y <= y1; y++) {
      const bright = Math.max(lum(px(f, xb, y)), lum(px(f, xb2, y))) > 210;
      if (bright && start < 0) start = y;
      if ((!bright || y === y1) && start >= 0) { runs.push([start, y]); start = -1; }
    }
    const minH = 110 * ky(f), maxH = 150 * ky(f);
    return runs.filter(([a, b]) => b - a >= minH && b - a <= maxH && a > y0 + 1 && b < y1 - 1).filter(([a, b]) => {
      let dark = 0; for (let y = a; y < b; y += 3) if (lum(px(f, xt, y)) < 185) dark++;
      return dark > (b - a) / 3 * 0.8;
    }).map(([a, b]) => {
      const top = baseY(f, a), yc = baseY(f, (a + b) / 2);   // 기준 좌표
      const tri = stats(f, 650, top + 8, 90, 30);  // 삼각형 윗부분: WIN 올리브 금색 / LOSE 회보라
      return {
        yc, result: (tri.r + tri.g) / 2 - tri.b > 14 ? 'win' : 'lose', tri,
        attAvatar: feature(f, 282, yc - 33, 60, 60, 12, 12),
        defAvatar: feature(f, 1052, yc - 33, 60, 60, 12, 12),
      };
    });
  }
  /* 녹화 화면 맞추기: 리플레이 팝업 한 장에서
   *  - 세로: 화면 양쪽 끝 세로줄의 밝은 띠(팝업 바탕) 위·아래 끝 — 기준 152~777, 제목 아래 구분선으로 한 번 끊김
   *  - 가로: 기준 y=500 가로줄에서 팀 칸 테두리 왼쪽·오른쪽 — 기준 148, 1162
   * 을 재서 배율·위치 {sx, sy, ox, oy}를 구한다. 팝업이 아니면 null. */
  const CAL = { top: 152, bot: 777, sep: 0.163, left: 148, right: 1162, y: 500 };
  function calibrate(f) {
    const W = f.width, H = f.height, L = (x, y) => lum(px(f, x, y));
    const bands = [0.02, 0.04, 0.97].map(fx => {
      const x = Math.round(W * fx), runs = [];
      let st = -1;
      for (let y = 0; y <= H; y++) {
        const on = y < H && L(x, y) >= 200;
        if (on && st < 0) st = y;
        if (!on && st >= 0) { if (y - st >= 8) runs.push([st, y - 1]); st = -1; }
      }
      for (let i = 0; i + 1 < runs.length; i++) {
        const [a, b] = runs[i], [c, d] = runs[i + 1], r = (b - a) / (d - a);
        if (c - b <= 6 && Math.abs(r - CAL.sep) < 0.03 && d - a > H * 0.3) return [a, d];
      }
      return null;
    });
    if (bands.some(b => !b) || bands.some(b => Math.abs(b[0] - bands[0][0]) > 3 || Math.abs(b[1] - bands[0][1]) > 3)) return null;
    const [a, d] = bands[0], sy_ = (d - a) / (CAL.bot - CAL.top), oy = a - sy_ * CAL.top;
    const Y = Math.round(CAL.y * sy_ + oy);
    let s0 = 0; while (s0 < W && L(s0, Y) < 225) s0++;
    let xl = s0; while (xl < W && L(xl, Y) >= 215) xl++;
    let s1 = W - 1; while (s1 >= 0 && L(s1, Y) < 225) s1--;
    let xr = s1; while (xr >= 0 && L(xr, Y) >= 215) xr--;
    if (xr - xl < W * 0.3) return null;
    const sx_ = (xr - xl) / (CAL.right - CAL.left), ox = xl - sx_ * CAL.left;
    if (sx_ / sy_ < 0.9 || sx_ / sy_ > 1.1) return null;
    const T = { sx: sx_, sy: sy_, ox, oy };
    return isPopup(Object.assign({}, f, { T })) ? T : null;
  }
  function isList(f) {
    const t = stats(f, 560, 75, 220, 40);           // '전투 기록' 제목 띠
    return !isPopup(f) && t.lum > 150 && listRows(f).length >= 2;
  }

  // ---------- 영상 전체 ----------
  /* 두 단계: 화면 → 장면(목록 행들 / 리플레이 팝업) → 짝짓기(makeMatcher).
   * 장면 기록(trace)만 있으면 영상 없이도 짝짓기를 다시 돌려 볼 수 있다(analyzeTrace).
   * 목록은 위에서부터 스크롤하며 리플레이를 차례로 연다 → 멈춘 목록 화면의 행들을 위→아래 한 줄(seq)로 이어 붙이고,
   * 리플레이는 직전에 짝지은 행 바로 다음부터 두 프로필이 맞는 행과 짝짓는다(같은 두 사람 행이 여러 개여도 순서로 구분).
   * 순서로 안 맞으면 화면에 보이는 행 중 안 쓴 행, 그래도 애매하면 unsure(글자 인식으로 확인). */
  // 기준값: 실제 녹화 영상(150판) 장면 기록으로 맞춤 — 승패 133/136, 틀린 3판은 모두 '확인' 표시, 확인 표시 4판
  const P = { dupAvatar: 0.3, rowSame: 0.6, seqMax: 1.2, seqSure: 1.4, seqLook: 8, visMax: 2.4, visSure: 1.8, visTie: 0.15, stillPx: 3 };
  function sig(v) { const o = new Float32Array(Math.ceil(v.length / 7)); for (let i = 0, k = 0; i < v.length; i += 7, k++) o[k] = v[i]; return o; }
  function makeMatcher(opt) {
    const Q = Object.assign({}, P, opt || {});
    let lastList = null, prevRows = null, cur = null, lastIdx = -1;
    const out = [], seq = [];
    const rowSame = (a, b) => a.result === b.result && dist(a.att, b.att) < Q.rowSame && dist(a.def, b.def) < Q.rowSame;
    const iconsSame = (a, b, th) => a.every((x, i) => dist(x.sig, b[i].sig) < th);
    const same = (a, b) => dist(a.attAvatar, b.attAvatar) + dist(a.defAvatar, b.defAvatar) < 0.6 && iconsSame(a.att, b.att, 0.4) && iconsSame(a.def, b.def, 0.4);
    function addRows(rows, append) {
      let best = null;
      for (let i = 0; i < seq.length; i++) {
        let k = 0;
        while (k < rows.length && i + k < seq.length && rowSame(rows[k], seq[i + k])) k++;
        if (k > 0 && (k === rows.length || i + k === seq.length)) {
          const near = Math.abs(i - Math.max(0, lastIdx - 2));
          if (!best || k > best.k || (k === best.k && near < best.near)) best = { i, k, near };
        }
      }
      if (!append && !best) return null;          // 움직이는 화면은 이미 아는 행과 맞을 때만 사용
      const start = best ? best.i : seq.length;
      rows.forEach((r, k) => { if (append && start + k >= seq.length) seq.push({ att: r.att, def: r.def, result: r.result, used: false }); });
      return rows.map((r, k) => start + k).filter(i => i < seq.length);
    }
    function finish() {
      if (!cur || cur.n < 2) { cur = null; return; }   // 한 장만 보인 팝업은 여는 중 장면일 수 있어 버림
      const p = cur.best;
      // 같은 리플레이를 다시 연 경우 한 판으로: 양쪽 덱과 두 프로필 사진이 모두 같으면 중복
      // (덱만 같고 사람이 다르면 다른 판 — 같은 덱끼리 붙는 일은 흔함)
      const dupOf = out.find(o => o.aa && iconsSame(o.att, p.att, 0.4) && iconsSame(o.def, p.def, 0.4)
        && dist(o.aa, p.attAvatar) < Q.dupAvatar && dist(o.da, p.defAvatar) < Q.dupAvatar);
      if (dupOf) { dupOf.reopened = (dupOf.reopened || 0) + 1; cur = null; return; }
      const D = e => dist(p.attAvatar, e.att) + dist(p.defAvatar, e.def);
      let pick = null, unsure = true, how = '';
      for (let i = lastIdx + 1; i < Math.min(seq.length, lastIdx + Q.seqLook); i++) {     // 1) 순서
        if (seq[i].used) continue;
        const d = D(seq[i]);
        if (d < Q.seqMax) { pick = { i, d }; unsure = d > Q.seqSure; how = 'seq'; break; }
      }
      if (!pick && lastList) {                                                              // 2) 보이는 행
        const c = lastList.idx.map(i => ({ i, d: D(seq[i]) })).filter(x => !seq[x.i].used).sort((a, b) => a.d - b.d);
        if (c.length && c[0].d < Q.visMax) {
          pick = c[0]; how = 'vis';
          unsure = c[0].d > Q.visSure || c.some(x => x !== c[0] && x.d <= c[0].d + Q.visTie && seq[x.i].result !== seq[c[0].i].result);
        }
      }
      if (pick) { seq[pick.i].used = true; lastIdx = pick.i; }
      const b = { t: cur.t, att: p.att, def: p.def, result: pick ? seq[pick.i].result : null, unsure: !pick || unsure, matchScore: pick ? pick.d : null, how, aa: p.attAvatar, da: p.defAvatar };
      if (cur.frame && cur.frame.encode) b.nameImg = cur.frame.encode(NAME_BOX, 240);   // 두 닉네임 부분 (글자 인식용)
      if (b.unsure && cur.frame && cur.frame.encode && lastList && lastList.frame && lastList.frame.encode) {
        b.popupImg = cur.frame.encode([150, 270, 560, 340], 560);
        b.listImg = lastList.frame.encode([235, 140, 1105, 800], 900);
      }
      out.push(b);
      cur = null;
    }
    return {
      popup(t, p, frame) {
        prevRows = null;
        if (cur && same(cur.best, p)) { cur.n++; cur.best = p; cur.frame = frame; return 'same'; }
        finish();
        cur = { t, best: p, n: 1, frame };
        return 'new';
      },
      list(t, rows, frame) {
        finish();
        if (!rows) { prevRows = null; return; }
        const still = prevRows && prevRows.length === rows.length && rows.every((r, k) => Math.abs(r.yc - prevRows[k].yc) < Q.stillPx);
        prevRows = rows;
        const idx = addRows(rows, still || !lastList);
        if (idx) lastList = { t, rows, frame, idx };
      },
      end() { finish(); out.seq = seq; return out; },     // seq: 목록 전체 행(위→아래), used=리플레이와 짝지어짐
    };
  }
  /* frames: 시간순 프레임 반복자 (async iterable of {t, frame}) / onProgress(t) / opts.trace: 장면 기록을 담을 배열
   * 반환: battles [{t, att:[icon], def:[icon], result, unsure, matchScore}] */
  async function analyze(frames, onProgress, opts) {
    const M = makeMatcher(opts && opts.params);
    const trace = opts && opts.trace;
    const thumbs = (frame, p) => { if (frame.crop) [...p.att, ...p.def].forEach(ic => { ic.thumb = frame.crop(ic.box); }); };
    let T = opts && opts.calib || null;
    for await (const { t, frame } of frames) {
      if (onProgress) onProgress(t);
      if (T) frame.T = T;
      if (isPopup(frame)) {
        const p = readPopup(frame);
        if (!p) continue;
        [...p.att, ...p.def].forEach(ic => { ic.sig = sig(ic.vec); });
        const r = M.popup(t, p, frame);
        if (trace) trace.push(r === 'same' ? { k: 'P', t, same: 1 } : { k: 'P', t, a: quantize(p.attAvatar), d: quantize(p.defAvatar), s: [...p.att, ...p.def].map(ic => quantize(ic.sig)) });
        thumbs(frame, p);
      } else {
        const rows = listRows(frame);
        const ok = rows.length >= 2 && stats(frame, 560, 75, 220, 40).lum > 150;
        const R = ok ? rows.map(r => ({ yc: r.yc, result: r.result, att: r.attAvatar, def: r.defAvatar })) : null;
        if (trace) {
          // 같은 화면 판단: 행 위치·승패·프로필 특징 일부가 모두 같을 때 (스크롤로 내용만 바뀐 경우 구분)
          const ys = ok ? R.map(r => [Math.round(r.yc), r.result, ...quantize(r.att.slice(0, 24)).map(v => v >> 3), ...quantize(r.def.slice(0, 24)).map(v => v >> 3)].join('.')).join(',') : '';
          if (!ok) trace.push({ k: 'N', t });
          else if (ys === trace.lastYs) trace.push({ k: 'L', t, same: 1 });   // 같은 화면이면 행 정보 생략(직전 것 재사용)
          else trace.push({ k: 'L', t, r: R.map(r => [Math.round(r.yc), r.result === 'win' ? 1 : 0, quantize(r.att), quantize(r.def)]) });
          trace.lastYs = ys;
        }
        M.list(t, R, frame);
      }
    }
    return M.end();
  }
  /* 장면 기록으로 짝짓기만 다시 (영상 없이 기준값 조정용) */
  function analyzeTrace(trace, params) {
    const M = makeMatcher(params);
    let lastP = null, lastR = null;
    for (const e of trace) {
      if (e.k === 'P') {
        if (!e.same) { const ic = e.s.map(x => ({ sig: dequantize(x) })); lastP = { attAvatar: dequantize(e.a), defAvatar: dequantize(e.d), att: ic.slice(0, 3), def: ic.slice(3) }; }
        M.popup(e.t, lastP, null);
      } else if (e.k === 'L') {
        if (!e.same) lastR = e.r.map(([yc, w, a, d]) => ({ yc, result: w ? 'win' : 'lose', att: dequantize(a), def: dequantize(d) }));
        M.list(e.t, lastR, null);
      } else { M.list(e.t, null, null); }
    }
    return M.end();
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

  const API = { BW, BH, NAME_BOX, PET, calibrate, toPx, isPopup, isList, readPopup, listRows, analyze, analyzeTrace, makeMatcher, PARAMS: P, identify, clusterUnknown, quantize, dequantize, dist, ICON_TH, stats };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.GwVideo = API;
})(typeof window !== 'undefined' ? window : this);
