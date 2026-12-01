/* 강림 시뮬레이터 엔진 (파괴신 2라운드)
 * - 아무 영웅 5명을 영웅 도감 원본 데이터(raw)로 읽어 스킬·패시브·생존 효과를 만든다.
 * - 실측 영상으로 검증한 영웅(파이·비스킷·아일린·레이첼·쥬다스)은 검증된 정의(OVERRIDES)를 쓴다.
 * - 브라우저: window.SimEngine / node: module.exports
 */
(function (root) {
  'use strict';

  // ===================== 고정 데이터 =====================
  const BOSS = { name: '파괴신', atk: 4231, def: 1733, maxHp: 5000000 };
  const DEF_DEN = 467;
  const FIRST_TURN = 4, FIRST_BASIC = 5, LAST_TURN = 70;

  // 진형: 방어 보너스 칸 = 앞줄, 공격 보너스 칸 = 뒷줄 (기초 능력치 × %)
  const FORMATIONS = {
    basic:   { label: '기본 진형',   def: { 1: 0.21, 2: 0.21 },                     atk: { 3: 0.14, 4: 0.14, 5: 0.14 } },
    balance: { label: '밸런스 진형', def: { 1: 0.14, 2: 0.14, 3: 0.14 },            atk: { 4: 0.21, 5: 0.21 } },
    attack:  { label: '공격 진형',   def: { 1: 0.42 },                              atk: { 2: 0.105, 3: 0.105, 4: 0.105, 5: 0.105 } },
    protect: { label: '보호 진형',   def: { 1: 0.105, 2: 0.105, 3: 0.105, 4: 0.105 }, atk: { 5: 0.42 } },
  };

  // 펫 (6성 성장치 · 6성 스킬). 시간제 효과는 상시로 보지 않고 제외.
  const PETS = {
    windy:  { label: '윈디',     atk: 564, def: 344, hp: 1895, atkPct: 0.15, vuln: 0.30 },
    igrit:  { label: '이그리트', atk: 371, def: 226, hp: 1246, atkPct: 0.07, vuln: 0.14 },
    irin:   { label: '이린',     atk: 564, def: 344, hp: 1895, physAtk: 0.21 },
    yeonji: { label: '연지',     atk: 564, def: 344, hp: 1895, magicAtk: 0.21 },
    deli:   { label: '델로',     atk: 564, def: 344, hp: 1895, cc: 0.21, cd: 0.15 },
    richel: { label: '리첼',     atk: 564, def: 344, hp: 1895, wc: 0.17, weakDmg: 0.10 },
    yorang: { label: '요랑',     atk: 564, def: 344, hp: 1895, du45: 0.17 },
    yu:     { label: '유',       atk: 564, def: 344, hp: 1895, bossDef: 0.10 },
    keuri:  { label: '크리',     atk: 564, def: 344, hp: 1895, atkPct: 0.12 },
    jeo:    { label: '제오',     atk: 564, def: 344, hp: 1895, du: 0.12 },
    none:   { label: '없음',     atk: 0, def: 0, hp: 0 },
  };

  // 반지: 딜 옵션 + 생존 세공(부활·불사·권능)
  const RINGS = {
    none:      { label: '없음' },
    tobeol:    { label: '토벌 (보스 피해 +12%)', du: 0.12 },
    gongseong: { label: '공성 (1~3인기 +10%)', du13: 0.10 },
    chihwak:   { label: '치명타 확률 +10%', cc: 10 },
    yakgong:   { label: '약점 확률 +12%', wc: 12 },
    hwasang:   { label: '화상 세공 (평타 15%)', dot: 'burn' },
    chulhyeol: { label: '출혈 세공 (평타 15%)', dot: 'bleed' },
    revive:    { label: '부활 (6성 100%)', revive: true },
    immortal:  { label: '불사 (6성 3턴)', immortal: true },
    empower:   { label: '권능 (생명력 1 + 보호막 150%)', empower: true },
  };

  const BOSS_SKILLS = { 징벌: { name: '파괴의 징벌', coef: 0.57, hits: 3, ignore: 0.40, aoe: true },
                        손길: { name: '파괴의 손길', coef: 0.50, hits: 1, ignore: 0, aoe: true, hpTo: 0.30 },
                        빛:   { name: '멸망의 빛',   coef: 3.00, hits: 1, ignore: 0, aoe: false, targets: 3 } };
  // case1·case2 영상에서 확인한 파괴신 스킬 턴
  const BOSS_SCHED_VIDEO = '6:징벌, 10:손길, 14:빛, 18:징벌, 26:손길, 30:징벌, 34:빛, 38:징벌, 42:손길, 46:징벌, 50:빛, 58:징벌, 62:손길, 66:징벌';

  const DOT_PCT = { burn: 0.80, bleed: 0.60, poison: 0.60 };     // 데이터에 지속 피해 계수가 없을 때 기본값(확인 필요)
  const DOT_KIND = { Burn: 'burn', Bleed: 'bleed', Poison: 'poison' };

  // ===================== 검증된 영웅 정의 =====================
  // comps: {atk} 공격력 계수, {def} 방어력 계수, {hp,cap} 대상 최대 생명력 비례(공격력×cap 상한)
  const OVERRIDES = {
    '파이': {
      awakenedBase: 1712, magic: false,
      skills: {
        basic: { label: '평타', comps: [{ atk: 1.30 }], bonus: { kind: 'burn', coef: 0.70, mode: 'chance' }, targets: 1,
                 post: [{ dot: { kind: 'burn', chance: 0.40, pct: 1.20, turns: 2 } }] },
        up:    { label: '염룡의 연주', comps: [{ atk: 4.10 }, { hp: 0.26, cap: 4.5 }], bonus: { kind: 'burn', coef: 0.70, mode: 'always' }, targets: 1,
                 pre: [{ dot: { kind: 'burn', chance: 1.0, pct: 1.20, turns: 3 } }], extra: 'upRow', cd: 90 },
        // 연주 '주 대상과 동일 열' 타격: 보스는 혼자라 같은 대상이 한 번 더 맞음(실측 확인)
        upRow: { label: '염룡의 연주 (동일 열 타격)', comps: [{ atk: 1.50 }, { hp: 0.18, cap: 1.5 }], bonus: { kind: 'burn', coef: 0.70, mode: 'always' }, targets: 1,
                 pre: [{ dot: { kind: 'burn', chance: 0.60, pct: 1.20, turns: 2 } }] },
        down:  { label: '아그니아의 창', hits: 2, comps: [{ atk: 0.75 }], bonus: { kind: 'burn', coef: 0.35, mode: 'chance' }, targets: 5,
                 preHitDot: { kind: 'burn', chance: 0.70, pct: 1.20, turns: 2 },
                 post: [{ debuff: { key: '파이 창 방깎', type: 'turnDef', val: 0.29, turns: 3 } }], cd: 104 },
        ult:   { label: '홍염의 대지', hits: 2, comps: [{ atk: 0.90 }, { hp: 0.09, cap: 1.0 }], bonus: { kind: 'burn', coef: 0.35, mode: 'always' },
                 preHitDot: { kind: 'burn', chance: 1.0, pct: 1.20, turns: 2 }, ignore: 0.65, curHpBonus: 0.5, targets: 5 },
      },
      pas: [{ k: 'vuln', v: 0.20, dt: 'phys', src: '파이 패시브 취약' }, { k: 'ignore', v: 0.10 }, { k: 'effChance', v: 0.26 }, { k: 'selfWc', v: 1.0 }],
      surv: { revive: true },
    },
    '비스킷': {
      magic: true,
      skills: {
        basic: { label: '평타', magic: true, comps: [{ atk: 0.50 }, { def: 0.60 }], targets: 1,
                 post: [{ debuff: { key: '비스킷 평타 피해량 감소', type: 'bossDown', val: 0.06, turns: 2 } }] },
        down:  { label: '장비 강화', buffOnly: 'equip', cd: 120 },
        up:    { label: '리프 어택', magic: true, comps: [{ atk: 1.15 }, { def: 1.35 }], ignore: 0.40, targets: 3, cd: 60 },
      },
      pas: [{ k: 'bossDef', v: 0.24 }, { k: 'aoeDamp', v: 0.20 }],
      surv: {},
    },
    '아일린': {
      awakenedBase: 1457, magic: false,
      skills: {
        basic: { label: '평타', comps: [{ atk: 1.45 }], targets: 1 },
        down:  { label: '전광석화', hits: 3, comps: [{ atk: 0.61 }], stackDef: { key: '아일린 방깎', val: 0.08, max: 4 }, targets: 3, cd: 70 },
        up:    { label: '청천벽력·진', hits: 2, comps: [{ atk: 0.75 }], stackDef: { key: '아일린 방깎', val: 0.08, max: 4 }, targets: 5, cd: 80 },
        ult:   { label: '불멸의 분노', hits: 2, comps: [{ atk: 0.72 }], targets: 5, postHitDot: { kind: 'burn', chance: 0.55, pct: 0.80, turns: 3 } },
      },
      pas: [{ k: 'allyAtk', v: 0.25, dt: 'phys' }],
      surv: { revive: true, nullify: 4, immuneOnRevive: 3, castOnRevive: 'up' },
    },
    '레이첼': {
      magic: false,
      skills: {
        basic: { label: '평타', comps: [{ atk: 1.20 }], targets: 1, post: [{ dot: { kind: 'burn', chance: 0.50, pct: 0.80, turns: 2 } }] },
        up:    { label: '불새', comps: [{ atk: 1.60 }], targets: 3, cd: 84,
                 pre: [{ debuff: { key: '레이첼 불새 방깎', type: 'turnDef', val: 0.36, turns: 4 } }, { debuff: { key: '레이첼 불새 취약', type: 'pvuln', val: 0.28, turns: 4 } }] },
        down:  { label: '염화', hits: 2, comps: [{ atk: 1.22 }], targets: 3, cd: 84,
                 post: [{ dot: { kind: 'burn', chance: 1.0, pct: 0.80, turns: 3 } },
                        { debuff: { key: '레이첼 염화 공격력 감소', type: 'bossAtkDown', val: 0.22, turns: 5 } },
                        { debuff: { key: '레이첼 염화 피해량 감소', type: 'bossDown', val: 0.17, turns: 5 } }] },
      },
      pas: [{ k: 'allyWc', v: 0.27 }],
      surv: { revive: true },
    },
    '쥬다스': {
      awakenedBase: 1457, magic: false,
      skills: {
        basic: { label: '평타', comps: [{ atk: 1.20 }, { atk: 0.60, tag: '낙인' }], targets: 1, dampHits: { val: 0.08, hits: 3 } },
        down:  { label: '파멸의 소용돌이', hits: 2, comps: [{ atk: 0.47 }, { atk: 0.85, tag: '낙인' }], targets: 5, cd: 96 },
        up:    { label: '최후의 권좌', hits: 3, comps: [{ atk: 0.31 }, { atk: 0.56, tag: '낙인' }, { atk: 1.71, tag: '최대생명력' }], ignore: 0.40, targets: 5, cd: 119 },
        ult:   { label: '심판의 날', hits: 2, comps: [{ atk: 0.60 }, { atk: 0.90, tag: '낙인' }], ignore: 0.40, targets: 4 },
      },
      pas: [{ k: 'bossDown', v: 0.13 }],
      surv: { blessing: 0.25, shieldStart: { pct: 1.6, turns: 2 }, shieldEvery: { n: 2, pct: 1.1, turns: 2 },
              stack: { n: 2, val: 0.10, stat: 'atk', perAllyType: 'Hybrid', max: 15 },
              empowerPassive: { heal: 1.65, stack: true } },
    },
  };

  // ===================== 원본 데이터 → 영웅 정의 =====================
  const IGNORE_EFFECTS = new Set(['Stun', 'Frostbite', 'Frostbite2', 'Shock', 'Paralysis', 'Silence', 'Petrify', 'Fear', 'Confusion', 'Sleep', 'Blind',
    'BuffRemoval', 'TurnBuffDecrease', 'DebuffCleanse', 'InstantKill', 'Execution', 'HpConvert', 'NoHeal', 'ReceivedHealDown', 'EffectResistanceDown',
    'CooldownIncrease', 'AwakeningGaugeDecrease', 'BuffBlock', 'EffectApplyChanceDown', 'InstantKillTurnDecrease', 'Concussion', 'CrystalCrystallization',
    'CrystalResonance', 'SilkThreadMark', 'MissRateUp', 'CritRateDown', 'WeakpointRateDown', 'BlockRateDown', 'MagicBacklash', 'Taunt', 'Stealth', 'Stealth2',
    'CcImmunity', 'CooldownDecrease', 'CooldownReset', 'Link', 'DelayedBuff', 'EffectResistanceUp', 'ReceivedHealBonusUp', 'EffectAccuracyUp', 'CounterRateUp',
    'CooperateRateUp', 'Transform', 'HealOverTime', 'DebuffCleanse', 'FocusAttack', 'Aura', 'BlockRateUp']);
  const BUFF_STAT = {   // 스킬 버프 종류 → 반영 스탯
    CritDamageUp: ['cd'], CritRateUp: ['cc'], WeakpointDamageUp: ['weakDmg'], PhysicalDamageUp: ['du', 'phys'], MagicDamageUp: ['du', 'magic'],
    PhysicalAttackUp: ['atk', 'phys'], MagicAttackUp: ['atk', 'magic'], AttackUp: ['atk'], DefenseUp: ['defPct'],
  };

  function pick(o, base, A) {   // 각성이면 awakenedXxx 우선
    const k = 'awakened' + base.charAt(0).toUpperCase() + base.slice(1);
    return (A && o[k] != null) ? o[k] : o[base];
  }
  function okTrans(x) { return !x.transcendenceLevel || x.transcendenceLevel <= 6; }
  function okAwk(x, A) { return !(x.requiresAwakened && !A) && !(x.requiresNotAwakened && A); }

  function skillSlots(raw) {
    const list = raw.skills || [];
    const basic = list.find(s => s.isBasic || (s.name === '기본 공격')) || list.find(s => !s.cooldownSeconds && !s.isAwakening);
    const actives = list.filter(s => s !== basic && !s.isAwakening);
    const ult = list.find(s => s.isAwakening);
    return { basic, down: actives[0], up: actives[1], ult };   // 첫 액티브 = 아래, 둘째 = 위 (게임 스킬 칸 순서)
  }

  function teamHasMark(team, mark) {
    return team.some(m => ((m.raw && m.raw.passive && m.raw.passive.triggers) || []).some(t =>
      t.appliedEffect && t.appliedEffect.type === mark && /Enemies|Enemy/.test(t.scope || '')));
  }

  function convertSkill(s, A, ctx, label, notes) {
    if (!s) return null;
    const sk = { label: label || s.name, name: s.name, cd: pick(s, 'cooldownSeconds', A) || 0, comps: [], post: [], pre: [], perHit: [] };
    const hits = pick(s, 'hits', A) || 1;
    sk.hits = hits;
    sk.targets = s.target === 'AllEnemies' ? 5 : (s.multiTargetCount || 1);
    sk.magic = ctx.magic;
    const ac = pick(s, 'attackCoef', A) || 0;
    if (ac) sk.comps.push({ atk: ac });
    const dc = pick(s, 'defenseCoef', A);
    if (dc) sk.comps.push({ def: dc });
    const sh = pick(s, 'attackerMaxHpCoef', A);
    if (sh) sk.comps.push({ selfHp: sh });
    const th = pick(s, 'targetMaxHpCoef', A);
    if (th) {
      let cap = pick(s, 'targetMaxHpDamageCapAttackMult', A);
      if (cap == null) { cap = 3.0; notes.push(`${s.name}: 최대 생명력 비례 피해 상한 데이터 없음 → 공격력 300% 가정`); }
      sk.comps.push({ hp: th, cap });
    }
    const hm = pick(s, 'highestMaxHpBonusAttackCoef', A);
    if (hm) sk.comps.push({ atk: hm, tag: '최대생명력' });
    const ig = pick(s, 'defenseIgnorePercent', A);
    if (ig) sk.ignore = ig; else if (s.ignoreDefense) sk.ignore = 0.40;   // 전투 판정: '방어 무시 피해'는 방어력 40% 무시
    const cur = pick(s, 'targetCurrentHpBonusMax', A);
    if (cur) sk.curHpBonus = cur;
    const wb = pick(s, 'weakpointBonusAttackCoef', A);
    if (wb) sk.weakBonus = wb;
    const ce = pick(s, 'critExtraAttackCoef', A);
    if (ce) sk.critBonus = ce;
    const mark = s.bonusDamageMark, mcoef = pick(s, 'bonusDamageAttackCoef', A);
    if (mark && mcoef) {
      if (DOT_KIND[mark]) sk.bonus = { kind: DOT_KIND[mark], coef: mcoef, mode: 'chance' };
      else if (mark === 'AbyssMark' && ctx.abyss) sk.comps.push({ atk: mcoef, tag: '낙인' });
      else notes.push(`${s.name}: ${mark} 표식 추가 피해 제외(보스에 안 걸리거나 미구현)`);
    }
    const eff = (s.effects || []).concat(s.enemyEffects || []);
    eff.forEach(e => {
      if (e.requiresAwakened && !A) return;
      const t = e.type;
      if (DOT_KIND[t]) {
        const spec = { kind: DOT_KIND[t], chance: pick(e, 'chance', A) == null ? 1 : pick(e, 'chance', A), pct: pick(e, 'dotPercent', A) || DOT_PCT[DOT_KIND[t]], turns: e.durationTurns || 2 };
        if (e.perHit) { if (e.preDamage || (sk.bonus && sk.bonus.kind === spec.kind)) sk.preHitDot = spec; else sk.postHitDot = spec; }
        else ((sk.bonus && sk.bonus.kind === spec.kind) || e.preDamage ? sk.pre : sk.post).push({ dot: spec });
      } else if (t === 'DefenseDown') {
        if (e.stackMax) sk.stackDef = { key: `${ctx.name} ${s.name} 방깎`, val: e.value, max: e.stackMax };
        else (e.preDamage ? sk.pre : sk.post).push({ debuff: { key: `${ctx.name} ${s.name} 방깎`, type: 'turnDef', val: pick(e, 'value', A), turns: e.durationTurns || 2 } });
      } else if (t === 'PhysicalVulnerability' || t === 'MagicVulnerability') {
        (e.preDamage ? sk.pre : sk.post).push({ debuff: { key: `${ctx.name} ${s.name} ${t === 'PhysicalVulnerability' ? '물리' : '마법'} 취약`, type: t === 'PhysicalVulnerability' ? 'pvuln' : 'mvuln', val: pick(e, 'value', A), turns: e.durationTurns || 2 } });
      } else if (t === 'DamageDown') {
        sk.post.push({ debuff: { key: `${ctx.name} ${s.name} 피해량 감소`, type: 'bossDown', val: pick(e, 'value', A), turns: e.durationTurns || 2 } });
      } else if (t === 'AllAttackDown' || t === 'PhysicalAttackDown') {
        sk.post.push({ debuff: { key: `${ctx.name} ${s.name} 공격력 감소`, type: 'bossAtkDown', val: pick(e, 'value', A), turns: e.durationTurns || 2 } });
      } else if (!IGNORE_EFFECTS.has(t)) notes.push(`${s.name}: 효과 ${t} 미반영`);
    });
    // 아군·자신 버프
    const buffs = [];
    (s.allyBuffs || []).forEach(b => buffs.push(Object.assign({ who: 'allies', preDamage: !s.allyBuffsAfterDamage && b.preDamage }, b)));
    (s.selfBuffs || []).forEach(b => buffs.push(Object.assign({ who: 'self' }, b)));
    buffs.forEach(b => {
      if (!okAwk(b, A)) return;
      const val = pick(b, 'value', A);
      const turns = b.durationTurns || 0, hitsN = b.durationAttackHits || b.durationHits || 0;
      if (BUFF_STAT[b.type]) {
        const [stat, dt] = BUFF_STAT[b.type];
        (sk.buffs = sk.buffs || []).push({ who: b.who, stat, dt: dt || 'all', val, turns, hits: hitsN, filter: b.allyTypeFilter || null, pre: !!b.preDamage, key: `${ctx.name} ${s.name} ${b.type}` });
      } else if (b.type === 'Damping') sk.dampHits = { val, hits: hitsN || 3 };
      else if (b.type === 'Shield') (sk.shields = sk.shields || []).push({ who: b.who, pct: val, src: b.shieldSource || 'FromAttack', turns: turns || 2, filter: b.allyTypeFilter || null });
      else if (b.type === 'DamageImmunity') (sk.immune = sk.immune || []).push({ who: b.who, turns: turns || 2, filter: b.allyTypeFilter || null });
      else if (b.type === 'Invulnerability') (sk.nullify = sk.nullify || []).push({ who: b.who, hits: val || 1, filter: b.allyTypeFilter || null });
      else if (!IGNORE_EFFECTS.has(b.type)) notes.push(`${s.name}: ${b.who === 'self' ? '자신' : '아군'} 버프 ${b.type} 미반영`);
    });
    ['chainOnKill', 'fixedDamage', 'bonusFixedDamage', 'lowHpBonus', 'lowHpThresholdBonusAttackCoef', 'bonusDamagePerTargetDebuff', 'bonusDamagePerTargetBuff',
      'missingTargetAttackCoef', 'energeiaMarkChance', 'stackConsumeAttackCoef', 'selfStack', 'spreadEffect', 'lifestealPercent'].forEach(k => {
      if (s[k] != null && k !== 'chainOnKill') notes.push(`${s.name}: ${k} 미반영`);
    });
    return sk;
  }

  function convertPassive(raw, A, ctx, team, notes) {
    const p = raw.passive || {};
    const pas = [], surv = {};
    (p.buffs || []).forEach(b => {
      if (!okTrans(b) || !okAwk(b, A)) return;
      const v = pick(b, 'value', A);
      const tg = b.target, st = b.stat;
      const add = (k, extra) => pas.push(Object.assign({ k, v }, extra || {}));
      if (tg === 'AllAllies' || tg === 'Self') {
        const self = tg === 'Self';
        if (st === 'PhysicalAttack') add(self ? 'selfAtk' : 'allyAtk', { dt: 'phys', top2: !!b.highestAttack2Only, exSelf: !!b.excludeSelf });
        else if (st === 'MagicAttack') add(self ? 'selfAtk' : 'allyAtk', { dt: 'magic' });
        else if (st === 'Attack') add(self ? 'selfAtk' : 'allyAtk', { dt: 'all' });
        else if (st === 'CritRate') add(self ? 'selfCc' : 'allyCc');
        else if (st === 'CritDamage') add(self ? 'selfCd' : 'allyCd');
        else if (st === 'WeakpointRate') add(self ? 'selfWc' : 'allyWc');
        else if (st === 'WeakpointDamageBonus') add(self ? 'selfWeakDmg' : 'allyWeakDmg');
        else if (st === 'DamageBonus') add(self ? 'selfDu' : 'allyDu');
        else if (st === 'SingleTargetDamageBonus') add('allyDuSingle');
        else if (st === 'DefenseIgnore') add('ignore');
        else if (st === 'EffectApplyChance') add(self ? 'effChance' : 'allyEffChance');
        else if (st === 'Defense') add(self ? 'selfDefPct' : 'allyDefPct');
        else if (st === 'BlockRate') add(self ? 'selfBlock' : 'allyBlock');
        else if (st === 'DamageReduction') add('selfDr');
        else if (!/EffectAccuracy|EffectResistance|ReceivedHealBonus|ApplyChance/.test(st)) notes.push(`패시브 ${tg === 'Self' ? '자신' : '아군'} ${st} 미반영`);
      } else if (tg === 'AllEnemies') {
        if (st === 'Defense' && v < 0) add('bossDef', { v: -v });
        else if (st === 'DamageBonus' && v > 0) add('vuln', { dt: 'all' });
        else if (st === 'DamageBonus' && v < 0) add('bossDown', { v: -v });
        else if (st === 'Attack' && v < 0) add('bossAtkDown', { v: -v });
        else if (!/CritDamage|CritRate|WeakpointRate|EffectResistance|EffectAccuracy|ReceivedHealBonus/.test(st)) notes.push(`패시브 적군 ${st} 미반영`);
      }
    });
    if (p.autoRevive && (p.autoRevive.chance || 0) >= 1) surv.revive = true;
    else if (p.autoRevive) notes.push('패시브 부활(확률형) 미반영');
    if (p.invulnerability) surv.nullify = (surv.nullify || 0) + (p.invulnerability.hits || 0);
    if (p.shield) surv.shieldStart = { pct: p.shield.percent, turns: p.shield.turns || 2, src: p.shield.source };
    if (p.immortal) notes.push('패시브 불사 미반영');
    if (p.cooperateChance) notes.push('협공 미반영');
    Object.keys(p).forEach(k => { if (/To(Attack|Defense|WeakpointRate|BlockRate|EffectAccuracy)/.test(k) && /Step$/.test(k)) notes.push(`스탯 비례 패시브(${k.replace(/Step$/, '')}) 미반영 — 스탯창 값에 포함됐는지 확인 필요`); });
    const allyCount = type => team.filter(m => m.type === type).length;
    const reqOk = t => !t.requiredAllyType || allyCount(t.requiredAllyType) >= (t.requiredAllyCount || 1);
    (p.triggers || []).forEach(t => {
      if (!okTrans(t) || !okAwk(t, A)) return;
      if (t.maxTranscendenceLevel && t.maxTranscendenceLevel < 6) return;
      const ae = t.appliedEffect || {};
      const c = t.condition, r = t.response;
      const req = reqOk(t);
      if (!req) return;
      const val = pick(ae, 'value', A);
      if (c === 'OnBattleStart' && r === 'ApplyEffect') {
        if (ae.type === 'Blessing') surv.blessing = val;
        else if (ae.type === 'AoeReduction') pas.push({ k: 'aoeDamp', v: val });
        else if (ae.type === 'Empowerment') surv.empowerPassive = surv.empowerPassive || {};
        else if (ae.type === 'DamageImmunity' && t.scope === 'Self') surv.startImmune = ae.durationTurns || 2;
        else if (ae.type === 'Invulnerability' && t.scope === 'Self') surv.nullify = (surv.nullify || 0) + (val || 0);
        else if ((ae.type === 'Damping' || ae.type === 'PhysicalDamping') && t.scope === 'Self') pas.push({ k: 'selfDamp', v: val });
        else if ((ae.type === 'Damping' || ae.type === 'PhysicalDamping') && /AllAllies|Allies/.test(t.scope)) pas.push({ k: 'allyDamp', v: val, filter: t.allyTypeFilter || null });
        else if (ae.type === 'MagicVulnerability' && t.scope === 'AllEnemies') pas.push({ k: 'vuln', v: val, dt: 'magic' });
        else if (ae.type === 'PhysicalVulnerability' && t.scope === 'AllEnemies') pas.push({ k: 'vuln', v: val, dt: 'phys' });
        else if (BUFF_STAT[ae.type] && (t.scope === 'Self' || t.scope === 'AllAllies')) {
          const [stat, dt] = BUFF_STAT[ae.type];
          (surv.startBuffs = surv.startBuffs || []).push({ who: t.scope === 'Self' ? 'self' : 'allies', stat, dt: dt || 'all', val, turns: (ae.durationTurns || 0) >= 999 ? 0 : (ae.durationTurns || 2), filter: t.allyTypeFilter || null, key: `${ctx.name} 패시브 ${ae.type}` });
        } else if (ae.type === 'AbyssMark') { /* 낙인: 스킬 쪽에서 처리 */ }
        else if (!/Immunity|Stealth|EffectResistance|ReceivedHeal|Indomitable|Protection|Link|HpLock|Dominance|BodyEnhancement|ReceivedShieldDown|BlockRateDown/.test(ae.type)) notes.push(`전투 시작 ${ae.type} 미반영`);
        else if (/Protection|Dominance|Indomitable|HpLock/.test(ae.type)) notes.push(`전투 시작 ${ae.type} 미반영`);
      } else if (c === 'OnBattleStart' && r === 'GrantInvulnerability') {
        surv.nullify = (surv.nullify || 0) + (t.hits || 0);
      } else if (c === 'OnBattleStart' && r === 'GrantShield') {
        surv.shieldStart = { pct: t.percent, turns: t.turns || 2, src: t.source };
      } else if (c === 'OnAttackUsed' && r === 'StackEffect' && BUFF_STAT[ae.type]) {
        surv.stack = { n: t.eventCountThreshold || 1, val, stat: BUFF_STAT[ae.type][0], perAllyType: t.stacksPerAllyType || null, max: t.cleanseCount || 99 };
      } else if (c === 'OnAttackUsed' && r === 'GrantShield') {
        surv.shieldEvery = { n: t.eventCountThreshold || 1, pct: t.percent, turns: t.turns || 2, src: t.source, scope: t.scope };
      } else if ((c === 'OnAttackUsed' || c === 'OnSkillUsed') && r === 'Heal') {
        (surv.heals = surv.heals || []).push({ on: c === 'OnAttackUsed' ? 'attack' : 'skill', n: t.eventCountThreshold || 1, pct: pick(t, 'percent', A), src: t.source || 'FromAttack', scope: t.scope });
      } else if (c === 'OnSkillUsed' && r === 'GrantShield') {
        (surv.skillShields = surv.skillShields || []).push({ pct: t.percent, turns: t.turns || 2, src: t.source || 'FromAttack', scope: t.scope });
      } else if (c === 'OnSkillUsed' && r === 'ApplyEffect' && t.scope === 'AllEnemies' && /Vulnerability|DefenseDown/.test(ae.type)) {
        surv.skillDebuff = { type: ae.type === 'DefenseDown' ? 'turnDef' : (ae.type === 'PhysicalVulnerability' ? 'pvuln' : 'mvuln'), val, turns: ae.durationTurns || 2, key: `${ctx.name} 패시브 ${ae.type}` };
      } else if ((c === 'OnSkillUsed' || c === 'OnAttackUsed') && r === 'SkillAttack' && t.counterSkill) {
        surv.followUp = { on: c === 'OnSkillUsed' ? 'skill' : 'attack', n: t.eventCountThreshold || 1, coef: pick(t.counterSkill, 'attackCoef', A) || 0, hits: t.counterSkill.hits || 1,
          targets: t.counterSkill.target === 'AllEnemies' ? 5 : 1, label: t.counterSkill.name || '추가 공격' };
      } else if (c === 'HpBelowPercent' && /Heal|GrantShield|GrantInvulnerability/.test(r) || (c === 'HpBelowPercent' && r === 'ApplyEffect' && ae.type === 'DamageImmunity')) {
        (surv.lowHp = surv.lowHp || []).push({ th: t.threshold || 0.5, r, pct: t.percent, src: t.source || 'FromAttack', turns: t.turns || ae.durationTurns || 2, hits: t.hits || 0, max: t.maxTriggers || 1 });
      } else if (c === 'OnRevive') {
        if (r === 'CastSkill') surv.castOnReviveName = t.castSkillName;
        else if (r === 'ApplyEffect' && ae.type === 'DamageImmunity') surv.immuneOnRevive = ae.durationTurns || 2;
        else if (r === 'GrantInvulnerability') surv.nullifyOnRevive = t.hits || 1;
        else if (!/CooldownReduce|CooldownReset|AwakeningGaugeGain|DebuffCleanse/.test(r) && !(r === 'ApplyEffect' && /Immunity|Stealth|EffectResistance/.test(ae.type || ''))) notes.push(`부활 시 ${r}${ae.type ? ' ' + ae.type : ''} 미반영`);
      } else if (c === 'OnEmpowermentTrigger') {
        surv.empowerPassive = surv.empowerPassive || {};
        if (r === 'Heal') surv.empowerPassive.heal = pick(t, 'percent', A);
        else if (r === 'StackEffect') surv.empowerPassive.stack = true;
        else if (r === 'GrantShield') surv.empowerPassive.shield = { pct: t.percent, turns: t.turns || 2 };
        else if (r === 'GrantInvulnerability') surv.empowerPassive.nullify = t.hits || 1;
      } else if (/OnCcApplied|OnBasicUsed/.test(c) || /CooldownReduce|AwakeningGaugeGain|DebuffCleanse/.test(r)) {
        /* 보스전 딜·생존에 영향 없음 */
      } else if (c === 'OnAllyDeath' || c === 'OnEnemyDeath') {
        if (r === 'GrantInvulnerability') notes.push(`${c === 'OnAllyDeath' ? '아군' : '적'} 사망 시 무효 미반영`);
      } else notes.push(`발동 효과 ${c}→${r}${ae.type ? ' ' + ae.type : ''} 미반영`);
    });
    return { pas, surv };
  }

  // team: [{name, raw, type}] (같은 덱의 다른 영웅 조건 판정용)
  function buildDef(member, team) {
    const raw = member.raw || {};
    const A = !!member.awakened;
    const ov = OVERRIDES[member.name];
    const type = raw.type || member.type || 'Attacker';
    const notes = [];
    const magic = member.dmgType ? member.dmgType === 'magic' : (ov ? ov.magic : type === 'Magic');
    if (ov && (A || !ov.awakenedBase) && !member.forceGeneric) {
      return { name: member.name, type, A, magic, skills: JSON.parse(JSON.stringify(ov.skills)), pas: ov.pas.slice(), surv: JSON.parse(JSON.stringify(ov.surv)),
        notes, verified: true };
    }
    const ctx = { name: member.name, magic, abyss: teamHasMark(team, 'AbyssMark') };
    const slots = skillSlots(raw);
    const skills = {};
    ['basic', 'down', 'up', 'ult'].forEach(k => {
      if (k === 'ult' && !A) return;
      const s = slots[k];
      if (!s) return;
      if (k !== 'basic' && !(pick(s, 'attackCoef', A) || pick(s, 'defenseCoef', A) || pick(s, 'attackerMaxHpCoef', A) || pick(s, 'targetMaxHpCoef', A))) {
        // 피해 없는 스킬: 버프·보호막만
        const sk = convertSkill(s, A, ctx, s.name, notes); sk.comps = []; sk.noDamage = true; skills[k] = sk; return;
      }
      skills[k] = convertSkill(s, A, ctx, k === 'basic' ? '평타' : s.name, notes);
    });
    if (member.name === '비스킷' && skills.down) skills.down = Object.assign(skills.down, { buffOnly: 'equip', noDamage: true });
    const { pas, surv } = convertPassive(raw, A, ctx, team, notes);
    if (surv.castOnReviveName) {
      const key = Object.keys(skills).find(k => skills[k] && slots[k] && slots[k].name === surv.castOnReviveName);
      if (key) surv.castOnRevive = key; else notes.push(`부활 시 ${surv.castOnReviveName} 시전 미반영`);
    }
    return { name: member.name, type, A, magic, skills, pas, surv, notes: [...new Set(notes)], verified: false };
  }

  // ===================== 유틸 =====================
  function mulberry32(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

  function parseBossSched(str, names) {
    const out = {};
    (str || '').split(/[,\n]+/).forEach(p => {
      const m = p.trim().match(/^(\d+)\s*[:：]\s*(징벌|손길|빛)(?:\(([^)]*)\))?$/);
      if (!m) return;
      const targets = m[3] ? m[3].split(/[\/·\s]+/).filter(n => names.includes(n)) : null;
      out[+m[1]] = { skill: m[2], targets };
    });
    return out;
  }
  function parseEvents(str, names) {
    const ev = {};
    (str || '').split(/[,\n]+/).forEach(p => {
      const m = p.trim().match(/^(\d+)\s*[:：]\s*(.+?)(사망)?$/);
      if (!m || !names.includes(m[2])) return;
      (ev[+m[1]] = ev[+m[1]] || []).push({ h: m[2], perm: !!m[3] });
    });
    return ev;
  }

  // ===================== 시뮬레이션 =====================
  /* setup = {
   *   team: [{name, raw, type, slot(1~5), awakened, dmgType, stats:{atk,def,hp,cc,cd,wc,amp,du,dr,block,base,bdef,speed,weakMult}, rings:[k,k]}],
   *   formation, pet, petPot(%), bossDef, bossMaxHp, bossHpPct, defFloor, stackSum, magicCut(0~1), shieldTurnMult,
   *   rotation: {turn: '영웅이름.up'}, bossSched, events, deathMode:'auto'|'manual'
   * }
   * opts = {random, seed}
   */
  function simulate(setup, opts) {
    opts = opts || {};
    const rand = mulberry32(opts.seed || 1);
    const RANDOM = !!opts.random;
    const AUTO = setup.deathMode !== 'manual';
    const team = setup.team.slice().sort((a, b) => a.slot - b.slot);
    const HEROES = team.map(m => m.name);
    const D = {};
    const teamInfo = team.map(m => ({ name: m.name, raw: m.raw, type: (m.raw && m.raw.type) || m.type }));
    const form = FORMATIONS[setup.formation] || FORMATIONS.protect;
    const pet = PETS[setup.pet] || PETS.windy;
    team.forEach(m => {
      const d = buildDef(m, teamInfo);
      d.st = Object.assign({ atk: 0, def: 0, hp: 0, cc: 0, cd: 150, wc: 0, amp: 0, du: 70, dr: 0, block: 0, base: 0, bdef: 0, speed: 0, weakMult: 130 }, m.stats || {});
      d.rings = (m.rings || ['none', 'none']).map(k => RINGS[k] ? k : 'none');
      d.slot = m.slot;
      d.forma = form.atk[m.slot] || 0;
      d.defForm = form.def[m.slot] || 0;
      d.front = !!form.def[m.slot];
      D[m.name] = d;
    });
    const rows = [];
    const deaths = [];
    const typeCount = t => team.filter(m => D[m.name].type === t).length;
    // 평타 순서: 파괴신(속공 100) 먼저, 영웅은 속공 높은 순 · 같으면 배치 칸 순
    const order = ['boss', ...HEROES.slice().sort((a, b) => (D[b].st.speed || 0) - (D[a].st.speed || 0) || D[a].slot - D[b].slot)];
    const events = AUTO ? {} : parseEvents(setup.events, HEROES);
    const sched = parseBossSched(setup.bossSched == null ? BOSS_SCHED_VIDEO : setup.bossSched, HEROES);
    const bossDef = setup.bossDef || BOSS.def, bossMaxHp = setup.bossMaxHp || BOSS.maxHp;
    const petPot = (setup.petPot || 0) / 100;
    const magicMult = 1 - (setup.magicCut == null ? 0.9 : setup.magicCut);
    const shieldMult = setup.shieldTurnMult || 1.5;
    const stTurns = n => Math.round(n * shieldMult);
    let ptr = 0;
    const bossDebuffs = [];
    const stackDefs = {};          // key → {val, n}
    const dots = { burn: [], bleed: [], poison: [] };
    const heroBuffs = {}; HEROES.forEach(h => heroBuffs[h] = []);
    const dead = new Set();
    let bossStacks = 0;
    const ringSum = (h, key) => D[h].rings.reduce((s, k) => s + (RINGS[k][key] || 0), 0);
    const ringHas = (h, key) => D[h].rings.some(k => RINGS[k][key]);
    const alive = () => HEROES.filter(h => !dead.has(h));
    const pasList = (k, pred) => {   // 살아있는 영웅의 패시브 중 종류 k
      const out = [];
      HEROES.forEach(src => { if (dead.has(src)) return; D[src].pas.forEach(p => { if (p.k === k && (!pred || pred(p, src))) out.push(p); }); });
      return out;
    };
    const sumP = (k, pred) => pasList(k, pred).reduce((s, p) => s + p.v, 0);
    const maxP = (k, pred) => pasList(k, pred).reduce((m, p) => Math.max(m, p.v), 0);
    const dtOk = (dt, magic) => !dt || dt === 'all' || (dt === 'magic') === !!magic;
    const selfP = (h, k) => D[h].pas.filter(p => p.k === k).reduce((s, p) => s + p.v, 0);
    const buffSum = (h, stat, magic) => heroBuffs[h].reduce((s, b) => s + (b.stat === stat && dtOk(b.dt, magic) ? b.val : 0), 0);

    // ---- 생존 상태 ----
    const L = {};
    HEROES.forEach(h => {
      const d = D[h], sv = d.surv;
      const maxHp = (d.st.hp || 0) + pet.hp;
      L[h] = { maxHp, hp: maxHp, shield: 0, shieldT: 0, empShield: 0, empShieldT: 0, immortalT: 0, immuneT: sv.startImmune || 0,
        nullify: sv.nullify || 0, empower: !!sv.empowerPassive || ringHas(h, 'empower'), empowerPassive: !!sv.empowerPassive,
        revivePassive: !!sv.revive, reviveRing: ringHas(h, 'revive'), immortalRing: ringHas(h, 'immortal'),
        dampHits: 0, dampVal: 0, attacks: 0, skillsUsed: 0, stacks: 0, lowHpUsed: {} };
    });
    // '공격력 상위 2명' 패시브: 스탯창 공격력 기준으로 미리 정함
    const TOP2 = Object.fromEntries(HEROES.map(src => [src, HEROES.filter(x => x !== src).sort((a, b) => D[b].st.atk - D[a].st.atk).slice(0, 2)]));
    const allyTypeStacks = h => { const sv = D[h].surv.stack; return sv && sv.perAllyType ? team.filter(m => m.name !== h && D[m.name].type === sv.perAllyType).length : 0; };

    function atkOf(h) {
      const d = D[h], st = d.st, magic = d.magic;
      const flat = st.atk + pet.atk + st.base * petPot + st.base * d.forma;
      let pct = (pet.atkPct || 0) + (magic ? (pet.magicAtk || 0) : (pet.physAtk || 0));
      // 아군 공격력 패시브: 같은 종류는 큰 값 하나 (자신 패시브 포함)
      pct += Math.max(
        maxP('allyAtk', (p, src) => dtOk(p.dt, magic) && !(p.exSelf && src === h) && (!p.top2 || TOP2[src].includes(h))),
        d.pas.filter(p => p.k === 'selfAtk' && dtOk(p.dt, magic)).reduce((m, p) => Math.max(m, p.v), 0));
      const sv = d.surv.stack;
      if (sv && sv.stat === 'atk') pct += L[h].stacks * sv.val;
      pct += buffSum(h, 'atk', magic);
      return flat * Math.max(1 + pct, 0.10);
    }
    function defDown() {
      const turnDef = Math.max(0, ...bossDebuffs.filter(d => d.type === 'turnDef').map(d => d.val));
      const stk = Object.values(stackDefs).reduce((s, x) => s + x.val * x.n, 0);
      return sumP('bossDef') + (pet.bossDef || 0) + (setup.stackSum === false ? Math.max(stk, turnDef) : stk + turnDef);
    }
    function defCoef(ignore) {
      const dd = defDown();
      const mult = setup.defFloor === false ? Math.max(1 - dd, 0) : Math.max(1 - dd, 0.10);
      const ig = Math.min(1, (ignore || 0) + sumP('ignore'));
      return 1 + bossDef * mult * (1 - ig) / DEF_DEN;
    }
    function vulnOf(magic) {
      let v = pet.vuln || 0;
      v += sumP('vuln', p => dtOk(p.dt, magic));
      const t = magic ? 'mvuln' : 'pvuln';
      v += Math.max(0, ...bossDebuffs.filter(d => d.type === t).map(d => d.val));
      return v;
    }
    function dotChance(kind) { return 1 - (dots[kind] || []).reduce((p, b) => p * (1 - b.p), 1); }
    function addDot(h, spec, du, amp) {
      let p = Math.min(1, spec.chance * (1 + selfP(h, 'effChance') + sumP('allyEffChance')));
      if (RANDOM) { if (rand() >= p) return; p = 1; }
      dots[spec.kind || 'burn'].push({ p, left: spec.turns, base: atkOf(h) * spec.pct * (1 + du) * amp, src: h });
    }
    function stateText() {
      const dd = defDown();
      const parts = [`방깎 ${Math.round(dd * 100)}%${setup.defFloor !== false && dd > 0.9 ? '→하한' : ''}`, `물리취약 ${Math.round(vulnOf(false) * 100)}%`];
      HEROES.forEach(h => { if (L[h].stacks) parts.push(`${h} 중첩 ${L[h].stacks}`); });
      return parts.join(' · ');
    }
    function giveShield(h, amount, turns) {          // 보호막은 하나만: 남은 양보다 클 때만 교체
      const l = L[h];
      if (l.immortalT > 0 || dead.has(h)) return;
      if (amount > l.shield) { l.shield = Math.floor(amount); l.shieldT = turns; }
    }
    function srcAmount(h, src, pct) {
      if (src === 'FromMaxHp') return L[h].maxHp * pct;
      if (src === 'FromDefense') return heroDef(h) * pct;
      return atkOf(h) * pct;
    }
    function heal(h, amt) { const l = L[h]; if (dead.has(h) || l.immortalT > 0 || l.hp <= 0) return; l.hp = Math.min(l.maxHp, l.hp + Math.floor(amt)); }
    function scopeTargets(h, scope, filter) {
      if (!scope || scope === 'Self') return [h];
      return alive().filter(x => !filter || D[x].type === filter);
    }
    function applyBuff(h, b) {
      const tg = b.who === 'self' ? [h] : alive().filter(x => !b.filter || D[x].type === b.filter);
      tg.forEach(x => {
        heroBuffs[x] = heroBuffs[x].filter(y => y.key !== b.key);
        heroBuffs[x].push({ key: b.key, stat: b.stat, dt: b.dt, val: b.val, left: b.turns || 0, hitsLeft: b.hits || 0, label: b.label || b.key });
      });
    }

    function heroDef(h) {
      const d = D[h], st = d.st;
      let def = (st.def || 0) + pet.def + (st.bdef || 0) * d.defForm;
      const pct = sumP('allyDefPct') + selfP(h, 'selfDefPct') + buffSum(h, 'defPct', false);
      return def * (1 + pct);
    }

    function attack(h, sk, t, kind) {
      const d = D[h], st = d.st;
      const magic = sk.magic != null ? sk.magic : d.magic;
      const hits = sk.hits || 1;
      const amp = 1 + (st.amp || 0) / 100;
      (sk.buffs || []).filter(b => b.pre).forEach(b => applyBuff(h, b));
      const eq = heroBuffs[h].find(b => b.key === '장비 강화');
      let du = (st.du || 0) / 100 + ringSum(h, 'du') + (sk.targets <= 3 ? ringSum(h, 'du13') : 0) + (eq ? 0.40 : 0)
        + sumP('allyDu') + selfP(h, 'selfDu') + (sk.targets === 1 ? sumP('allyDuSingle') : 0) + (pet.du || 0) + (sk.targets >= 4 ? (pet.du45 || 0) : 0)
        + buffSum(h, 'du', magic);
      const sv = d.surv.stack;
      if (sv && sv.stat === 'du') du += L[h].stacks * sv.val;
      const cc = Math.min(1, (Math.min(st.cc, 100) + ringSum(h, 'cc')) / 100 + sumP('allyCc') + selfP(h, 'selfCc') + (pet.cc || 0) + buffSum(h, 'cc', magic));
      let wc = Math.min(st.wc, 100) / 100 + ringSum(h, 'wc') / 100 + sumP('allyWc') + (eq ? 0.54 : 0) + selfP(h, 'selfWc') + (pet.wc || 0) + buffSum(h, 'wc', magic);
      wc = Math.min(1, wc);
      const cd = st.cd / 100 + sumP('allyCd') + selfP(h, 'selfCd') + (pet.cd || 0) + buffSum(h, 'cd', magic);
      const wk = (st.weakMult || 130) / 100 + sumP('allyWeakDmg') + selfP(h, 'selfWeakDmg') + (pet.weakDmg || 0) + buffSum(h, 'weakDmg', magic);
      (sk.pre || []).forEach(e => applyEffect(h, e, du, amp));
      const before = stateText();
      const tot = { n: 0, c: 0, w: 0, cw: 0 };
      let real = 0;
      const weakRoll = RANDOM && rand() < wc;          // 약점은 공격 단위로 판정
      const hitLog = [];
      for (let i = 0; i < hits; i++) {
        if (sk.preHitDot) addDot(h, sk.preHitDot, du, amp);
        const atk = atkOf(h);
        let coef = 0, defPart = 0, hpPart = 0;
        sk.comps.forEach(c => {
          if (c.atk) coef += c.atk;
          if (c.hp) coef += Math.min(c.hp * bossMaxHp, c.cap * atk) / atk;
          if (c.def) defPart += c.def * (st.def || 0);     // 방어력 계수: 스탯창 방어력
          if (c.selfHp) hpPart += c.selfHp * L[h].maxHp;
        });
        let bonus = 0;
        if (sk.bonus) bonus = sk.bonus.mode === 'always' ? sk.bonus.coef : sk.bonus.coef * dotChance(sk.bonus.kind);
        let raw = (coef + bonus) * atk + defPart + hpPart;
        if (sk.curHpBonus) raw *= 1 + sk.curHpBonus * ((setup.bossHpPct || 0) / 100);
        const mul = (1 + vulnOf(magic)) * (1 + du) * amp * (magic ? magicMult : 1) / defCoef(sk.ignore);
        const n = raw * mul;
        const nw = n + (sk.weakBonus || 0) * atk * mul;           // 약점 시 추가 계수
        const nc = (sk.critBonus || 0) * atk * mul;               // 치명 시 추가 계수
        tot.n += n; tot.c += (n + nc) * cd; tot.w += nw * wk; tot.cw += (nw + nc) * cd * wk;
        if (RANDOM) { const crit = rand() < cc; const v = ((weakRoll ? nw : n) + (crit ? nc : 0)) * (crit ? cd : 1) * (weakRoll ? wk : 1); real += v; hitLog.push({ v, crit }); }
        if (sk.stackDef) { const s = stackDefs[sk.stackDef.key] = stackDefs[sk.stackDef.key] || { val: sk.stackDef.val, n: 0 }; s.n = Math.min(sk.stackDef.max, s.n + 1); }
        if (sk.postHitDot) addDot(h, sk.postHitDot, du, amp);
      }
      (sk.post || []).forEach(e => applyEffect(h, e, du, amp));
      (sk.buffs || []).filter(b => !b.pre).forEach(b => applyBuff(h, b));
      if (kind === 'basic') {
        d.rings.forEach(k => {
          const dk = RINGS[k].dot; if (!dk) return;
          if (RANDOM && rand() >= 0.15) return;
          const base = atkOf(h) * (dk === 'burn' ? 0.80 : 0.60) * (1 + du) * amp;
          dots[dk].push({ p: RANDOM ? 1 : 0.15, left: 2, base, src: h });
        });
      }
      if (sk.dampHits) { L[h].dampHits = sk.dampHits.hits; L[h].dampVal = sk.dampHits.val; }
      const pc = cc, pw = wc;
      const evExp = (1 - pc) * (1 - pw) * tot.n + pc * (1 - pw) * tot.c + (1 - pc) * pw * tot.w + pc * pw * tot.cw;
      const ev = RANDOM ? real : evExp;
      const ev2 = (1 - pc) * (1 - pw) * tot.n ** 2 + pc * (1 - pw) * tot.c ** 2 + (1 - pc) * pw * tot.w ** 2 + pc * pw * tot.cw ** 2;
      const extra = [eq ? '장비강화' : '', `치확 ${Math.round(pc * 100)}% 약점 ${Math.round(pw * 100)}%`].filter(Boolean).join(' · ');
      rows.push({ t, h, label: sk.label, r: tot, ev, varr: RANDOM ? 0 : ev2 - evExp * evExp, state: before + ' · ' + extra, hitLog, weak: weakRoll, kind });
      afterAttack(h, t, kind);
    }
    function afterAttack(h, t, kind) {
      const d = D[h], l = L[h], sv = d.surv;
      if (kind !== 'support') l.attacks++;
      const isSkill = kind === 'skill' || kind === 'support';
      if (isSkill) l.skillsUsed++;
      // 공격 횟수 버프 차감
      heroBuffs[h].forEach(b => { if (b.hitsLeft > 0 && --b.hitsLeft === 0) b.left = -1; });
      heroBuffs[h] = heroBuffs[h].filter(b => b.left >= 0 || b.hitsLeft > 0);
      if (sv.stack && l.attacks % sv.stack.n === 0) l.stacks = Math.min(sv.stack.max, l.stacks + 1 + allyTypeStacks(h));
      if (sv.shieldEvery && l.attacks % sv.shieldEvery.n === 0 && AUTO) {
        scopeTargets(h, sv.shieldEvery.scope).forEach(x => giveShield(x, srcAmount(h, sv.shieldEvery.src, sv.shieldEvery.pct), stTurns(sv.shieldEvery.turns)));
      }
      (sv.heals || []).forEach(hl => {
        const cnt = hl.on === 'attack' ? l.attacks : l.skillsUsed;
        if ((hl.on === 'attack' ? kind !== 'support' : isSkill) && cnt % hl.n === 0 && AUTO) scopeTargets(h, hl.scope).forEach(x => heal(x, srcAmount(h, hl.src, hl.pct)));
      });
      if (isSkill) {
        if (AUTO) (sv.skillShields || []).forEach(s => scopeTargets(h, s.scope).forEach(x => giveShield(x, srcAmount(h, s.src, s.pct), stTurns(s.turns))));
        if (sv.skillDebuff) applyEffect(h, { debuff: sv.skillDebuff });
      }
      const fu = sv.followUp;
      if (fu && kind !== 'follow' && kind !== 'support' && (fu.on === 'attack' || kind === 'skill')) {
        const cnt = fu.on === 'attack' ? l.attacks : l.skillsUsed;
        if (cnt % fu.n === 0) attack(h, { label: fu.label, comps: [{ atk: fu.coef }], hits: fu.hits, targets: fu.targets }, t, 'follow');
      }
    }
    function applyEffect(h, e, du, amp) {
      if (e.dot) addDot(h, e.dot, du, amp);
      if (e.burn) addDot(h, Object.assign({ kind: 'burn' }, e.burn), du, amp);
      if (e.debuff) {
        const i = bossDebuffs.findIndex(d => d.key === e.debuff.key);
        if (i >= 0) bossDebuffs.splice(i, 1);
        bossDebuffs.push(Object.assign({}, e.debuff, { left: e.debuff.turns }));
      }
    }
    function castSupport(h, sk, t) {
      const parts = [];
      if (sk.buffOnly === 'equip') {   // 비스킷 장비 강화: 전투 공격력 상위 2명, 보스 피해 +40%·약점 +54%, 대상 평타 5회
        const cand = alive().filter(x => x !== h).map(x => [x, atkOf(x)]).sort((a, b) => b[1] - a[1]).slice(0, 2);
        cand.forEach(([x]) => { heroBuffs[x] = heroBuffs[x].filter(b => b.key !== '장비 강화'); heroBuffs[x].push({ key: '장비 강화', stat: 'none', val: 0, left: 5, hitsLeft: 0 }); });
        parts.push(`대상: ${cand.map(([x, a]) => x + ' ' + Math.round(a).toLocaleString()).join(', ')}`);
      }
      (sk.buffs || []).forEach(b => { applyBuff(h, b); parts.push(`${b.who === 'self' ? '자신' : '아군' + (b.filter ? '(' + b.filter + ')' : '')} ${b.stat} +${Math.round(b.val * 100)}%`); });
      (sk.post || []).forEach(e => applyEffect(h, e, 0, 1));
      rows.push({ t, h, label: sk.label, buffRow: true, state: parts.join(' · ') || '피해 없음' });
      afterAttack(h, t, 'support');
    }
    function supportExtras(h, sk) {   // 보호막·피해 면역·무효 (생존 판정용)
      if (!AUTO) return;
      (sk.shields || []).forEach(s => (s.who === 'self' ? [h] : alive().filter(x => !s.filter || D[x].type === s.filter)).forEach(x => giveShield(x, srcAmount(h, s.src, s.pct), stTurns(s.turns))));
      (sk.immune || []).forEach(s => (s.who === 'self' ? [h] : alive().filter(x => !s.filter || D[x].type === s.filter)).forEach(x => { L[x].immuneT = Math.max(L[x].immuneT, s.turns); }));
      (sk.nullify || []).forEach(s => (s.who === 'self' ? [h] : alive().filter(x => !s.filter || D[x].type === s.filter)).forEach(x => { L[x].nullify += s.hits; }));
    }
    function dotTick(t) {
      const dc = defCoef(0), v = vulnOf(false);
      const sums = {};
      let tot = 0;
      Object.keys(dots).forEach(k => { sums[k] = dots[k].reduce((s, b) => s + b.p * b.base / dc * (1 + v), 0); tot += sums[k]; });
      if (tot > 0) rows.push({ t, h: 'dot', label: '지속 피해', dot: true, ev: tot, varr: 0,
        state: `화상 ${fmt(sums.burn)} · 출혈 ${fmt(sums.bleed)}${sums.poison ? ' · 중독 ' + fmt(sums.poison) : ''} · 화상 유지 확률 ${Math.round(dotChance('burn') * 100)}%` });
    }
    function bossDurations() {
      [dots.burn, dots.bleed, dots.poison, bossDebuffs].forEach(list => {
        for (let i = list.length - 1; i >= 0; i--) { list[i].left--; if (list[i].left <= 0) list.splice(i, 1); }
      });
    }

    // ---- 사망·부활 ----
    function reorderRevive(h, t, why) {
      heroBuffs[h] = [];
      const nextActor = order[ptr];
      const idx = order.indexOf(h);
      order.splice(idx, 1);
      const nxt = nextActor === h ? order[idx % order.length] : nextActor;
      const ni = order.indexOf(nxt);
      order.splice(ni, 0, h);
      ptr = (ni + 1) % order.length;
      deaths.push({ t, h, kind: why });
      rows.push({ t, h, evt: true, label: `${h} ${why} (평타 순서: ${order.map(x => x === 'boss' ? BOSS.name : x).join(' > ')}, 다음 ${order[ptr] === 'boss' ? BOSS.name : order[ptr]})` });
      const sv = D[h].surv;
      if (sv.castOnRevive && D[h].skills[sv.castOnRevive]) attack(h, Object.assign({}, D[h].skills[sv.castOnRevive], { label: '부활 · ' + D[h].skills[sv.castOnRevive].label + ' (패시브 발동)', extra: null }), t, 'passive');
    }
    function permDeath(h, t) {
      if (dead.has(h)) return;
      heroBuffs[h] = [];
      const idx = order.indexOf(h);
      order.splice(idx, 1);
      if (idx < ptr) ptr--;
      ptr = ptr % order.length;
      dead.add(h);
      deaths.push({ t, h, kind: '완전 사망' });
      rows.push({ t, h, evt: true, label: `${h} 완전 사망 (평타 순서: ${order.map(x => x === 'boss' ? BOSS.name : x).join(' > ')}, 다음 ${order[ptr] === 'boss' ? BOSS.name : order[ptr]})` });
    }
    function resolveDeath(h, t) {                       // 쓰러짐: 부활(패시브→반지) → 불사 반지 → 완전 사망
      const l = L[h], sv = D[h].surv;
      l.shield = 0; l.shieldT = 0; l.empShield = 0; l.empShieldT = 0; l.immuneT = 0; l.nullify = 0;
      const back = () => { if (sv.immuneOnRevive) l.immuneT = sv.immuneOnRevive; if (sv.nullifyOnRevive) l.nullify = sv.nullifyOnRevive; };
      if (l.revivePassive) { l.revivePassive = false; l.hp = l.maxHp; back(); reorderRevive(h, t, '사망 → 부활'); return; }
      if (l.reviveRing) { l.reviveRing = false; l.hp = l.maxHp; back(); reorderRevive(h, t, '사망 → 부활(반지)'); return; }
      if (l.immortalRing) { l.immortalRing = false; l.hp = 1; l.immortalT = 3; reorderRevive(h, t, '사망 → 불사(3턴)'); return; }
      permDeath(h, t);
    }

    // ---- 보스 공격 ----
    function bossHit(h, coef, ignore, aoe, dying, pending) {
      const l = L[h], d = D[h], st = d.st;
      if (l.nullify > 0) { l.nullify--; return 0; }
      if (l.immuneT > 0) return 0;
      const def = heroDef(h);
      let damp = 0;
      if (aoe) damp += sumP('aoeDamp');
      if (l.dampHits > 0) { damp += l.dampVal; l.dampHits--; }
      damp += selfP(h, 'selfDamp') + sumP('allyDamp', p => !p.filter || p.filter === d.type);
      const bossDown = sumP('bossDown') + Math.max(0, ...bossDebuffs.filter(x => x.type === 'bossDown').map(x => x.val));
      const atkDown = sumP('bossAtkDown') + Math.max(0, ...bossDebuffs.filter(x => x.type === 'bossAtkDown').map(x => x.val));
      let x = BOSS.atk * Math.max(0.1, 1 + 0.10 * bossStacks - atkDown) * coef / (1 + def * (1 - ignore) / DEF_DEN) * Math.max(1 - damp, 0.1) * (1 - bossDown) * (1 - ((st.dr || 0) / 100 + selfP(h, 'selfDr')));
      const pb = Math.min(1, (st.block || 0) / 100 + sumP('allyBlock') + selfP(h, 'selfBlock'));   // 막기: 피해 50% 감소
      if (pb > 0) x *= RANDOM ? (rand() < pb ? 0.5 : 1) : 1 - 0.5 * pb;
      x = Math.floor(x);
      if (d.surv.blessing) x = Math.min(x, Math.floor(l.maxHp * d.surv.blessing));   // 축복: 한 번에 최대 생명력 n%까지
      let rest = x;
      const a1 = Math.min(rest, l.shield); l.shield -= a1; rest -= a1;
      const a2 = Math.min(rest, l.empShield); l.empShield -= a2; rest -= a2;
      if (l.immortalT > 0) { l.hp = Math.max(1, l.hp - rest); return x; }
      if (rest >= l.hp) {
        if (l.empower) { l.empower = false; l.hp = 1; pending.push(h); return x; }   // 권능: 생명력 1
        l.hp = 0; dying.add(h); return x;
      }
      l.hp -= rest;
      return x;
    }
    function lowHpChecks(t) {
      alive().forEach(h => {
        const l = L[h];
        (D[h].surv.lowHp || []).forEach((lh, i) => {
          if ((l.lowHpUsed[i] || 0) >= lh.max || l.hp <= 0 || l.hp / l.maxHp >= lh.th) return;
          l.lowHpUsed[i] = (l.lowHpUsed[i] || 0) + 1;
          if (lh.r === 'Heal') heal(h, srcAmount(h, lh.src, lh.pct));
          else if (lh.r === 'GrantShield') giveShield(h, srcAmount(h, lh.src, lh.pct), stTurns(lh.turns));
          else if (lh.r === 'GrantInvulnerability') l.nullify += lh.hits;
          else l.immuneT = Math.max(l.immuneT, lh.turns);
          rows.push({ t, h, evt: true, label: `${h} 생명력 ${Math.round(lh.th * 100)}% 미만 발동 (${({ Heal: '회복', GrantShield: '보호막', GrantInvulnerability: '무효' })[lh.r] || '피해 면역'})` });
        });
      });
    }
    function bossAction(t, name, coef, hits, ignore, aoe, targets) {
      const dying = new Set(), pending = [];
      const al = alive();
      const tg = targets ? targets.filter(h => al.includes(h)) : al;
      const dmgLog = {};
      for (let i = 0; i < hits; i++) tg.forEach(h => { if (!dying.has(h)) (dmgLog[h] = dmgLog[h] || []).push(bossHit(h, coef, ignore, aoe, dying, pending)); });
      rows.push({ t, h: 'boss', bossAct: true, label: `${BOSS.name} ${name}`, dmgLog, stacks: bossStacks });
      pending.forEach(h => {                           // 권능 발동 효과는 행동이 끝난 뒤
        const ep = D[h].surv.empowerPassive;
        if (L[h].empowerPassive && ep) {
          if (ep.heal) L[h].hp = Math.min(L[h].maxHp, 1 + Math.floor(atkOf(h) * ep.heal));
          if (ep.stack && D[h].surv.stack) L[h].stacks = Math.min(D[h].surv.stack.max, L[h].stacks + 1 + allyTypeStacks(h));
          if (ep.shield) { L[h].empShield = Math.floor(atkOf(h) * ep.shield.pct); L[h].empShieldT = stTurns(ep.shield.turns); }
          if (ep.nullify) L[h].nullify += ep.nullify;
        } else { L[h].empShield = Math.floor(atkOf(h) * 1.5); L[h].empShieldT = stTurns(4); }
        rows.push({ t, h, evt: true, label: `${h} 권능 발동 (${name})` });
      });
      return dying;
    }
    function pickBeamTargets() {
      const pool = alive().map(h => ({ h, w: D[h].front ? 1 : 0.56 }));
      const out = [];
      while (out.length < 3 && pool.length) {
        const sum = pool.reduce((s, p) => s + p.w, 0); let r = rand() * sum;
        const i = pool.findIndex(p => (r -= p.w) < 0); out.push(pool.splice(i < 0 ? pool.length - 1 : i, 1)[0].h);
      }
      return out;
    }
    function hpSnap(t, what) {
      rows.push({ t, h: 'boss', hp: true, label: `${BOSS.name} ${what} 뒤 생명력`,
        state: HEROES.map(h => `${h} ${dead.has(h) ? '—' : Math.max(0, L[h].hp).toLocaleString() + (L[h].shield ? '+🛡' + L[h].shield.toLocaleString() : '') + (L[h].immortalT ? ' 불사' + L[h].immortalT : '')}`).join(' · '),
        hpMap: Object.fromEntries(HEROES.map(h => [h, { hp: dead.has(h) ? 0 : Math.max(0, L[h].hp), max: L[h].maxHp, shield: L[h].shield + L[h].empShield, dead: dead.has(h), immortal: L[h].immortalT }])) });
    }
    function bossBasic(t) {
      if (!AUTO) return;
      const dying = bossAction(t, '평타', 1.0, 1, 0, true, null);
      bossStacks = Math.min(10, bossStacks + 1);
      HEROES.filter(h => dying.has(h)).forEach(h => resolveDeath(h, t));
      lowHpChecks(t);
      hpSnap(t, '평타');
    }
    function bossSkill(t) {
      const s = sched[t]; if (!s) return;
      const B = BOSS_SKILLS[s.skill];
      if (!AUTO) { rows.push({ t, h: 'boss', evt: true, label: `${BOSS.name} ${B.name}${s.targets ? ' → ' + s.targets.join('·') : ''}` }); return; }
      let dying;
      if (s.skill === '손길') {
        dying = bossAction(t, B.name, B.coef, B.hits, B.ignore, true, null);
        HEROES.forEach(h => { if (!dead.has(h) && !dying.has(h) && L[h].immortalT === 0) L[h].hp = Math.min(L[h].hp, Math.floor(L[h].maxHp * B.hpTo)); });
      } else if (s.skill === '빛') dying = bossAction(t, B.name, B.coef, B.hits, B.ignore, false, s.targets || pickBeamTargets());
      else dying = bossAction(t, B.name, B.coef, B.hits, B.ignore, true, null);
      HEROES.filter(h => dying.has(h)).forEach(h => resolveDeath(h, t));
      lowHpChecks(t);
      hpSnap(t, s.skill);
    }
    function heroTurnEnd(h, t) {                       // 평타 차례가 끝날 때 턴 감소
      heroBuffs[h].forEach(b => { if (b.permanent) return; if (b.left > 0) b.left--; else if (b.hitsLeft === 0) b.left = -1; });
      heroBuffs[h] = heroBuffs[h].filter(b => b.left > 0 || b.hitsLeft > 0 || (b.left === 0 && b.permanent));
      if (!AUTO) return;
      const l = L[h];
      if (l.shieldT > 0 && --l.shieldT === 0) l.shield = 0;
      if (l.empShieldT > 0 && --l.empShieldT === 0) l.empShield = 0;
      if (l.immuneT > 0) l.immuneT--;
      if (l.immortalT > 0 && --l.immortalT === 0) {     // 불사 종료 → 쓰러짐
        if (l.revivePassive || l.reviveRing) resolveDeath(h, t); else permDeath(h, t);
      }
    }

    // ---- 전투 시작 ----
    HEROES.forEach(h => {
      const sv = D[h].surv;
      if (AUTO && sv.shieldStart) giveShield(h, srcAmount(h, sv.shieldStart.src, sv.shieldStart.pct), stTurns(sv.shieldStart.turns));
      (sv.startBuffs || []).forEach(b => {
        const tg = b.who === 'self' ? [h] : alive().filter(x => !b.filter || D[x].type === b.filter);
        tg.forEach(x => heroBuffs[x].push({ key: b.key, stat: b.stat, dt: b.dt, val: b.val, left: b.turns || 0, hitsLeft: 0, permanent: !b.turns }));
      });
    });
    if (AUTO) hpSnap(FIRST_TURN, '전투 시작');
    const rot = setup.rotation || {};
    for (let t = FIRST_TURN; t <= LAST_TURN; t++) {
      if (t >= FIRST_BASIC) {
        const actor = order[ptr]; ptr = (ptr + 1) % order.length;
        if (actor === 'boss') { dotTick(t); bossBasic(t); bossDurations(); }
        else {
          const bsk = D[actor].skills.basic;
          if (bsk) { attack(actor, bsk, t, 'basic'); supportExtras(actor, bsk); }
          heroTurnEnd(actor, t);
        }
      }
      if (rot[t]) {
        const dot = rot[t].lastIndexOf('.');
        const h = rot[t].slice(0, dot), s = rot[t].slice(dot + 1);
        const sk = D[h] && D[h].skills[s];
        if (!sk) rows.push({ t, h: h || 'boss', evt: true, label: `${rot[t]} — 팀에 없는 스킬` });
        else if (dead.has(h)) rows.push({ t, h, evt: true, fail: true, label: `${h} ${sk.label} — 사망 상태라 사용 못 함` });
        else {
          if (sk.buffOnly || sk.noDamage) castSupport(h, sk, t); else attack(h, sk, t, 'skill');
          supportExtras(h, sk);
          if (sk.extra && D[h].skills[sk.extra] && !dead.has(h)) attack(h, D[h].skills[sk.extra], t, 'extra');
        }
      }
      if (t % 4 === 2) bossSkill(t);
      (events[t] || []).forEach(({ h, perm }) => { if (perm) permDeath(h, t); else reorderRevive(h, t, '사망 → 부활'); });
    }
    rows.deaths = deaths;
    rows.defs = D;
    rows.order0 = ['boss', ...HEROES.slice().sort((a, b) => (D[b].st.speed || 0) - (D[a].st.speed || 0) || D[a].slot - D[b].slot)];
    return rows;
  }

  function fmt(n) { return Math.round(n || 0).toLocaleString('en-US'); }

  function summarize(rows) {
    let total = 0, varr = 0; const byHero = {};
    rows.forEach(r => { if (r.ev != null) { total += r.ev; varr += r.varr || 0; byHero[r.h] = (byHero[r.h] || 0) + r.ev; } });
    return { total, sd: Math.sqrt(varr), byHero };
  }

  function monteCarlo(setup, n, seed0) {
    const totals = [], deathCount = {}, heroSum = {};
    const s2 = Object.assign({}, setup, { deathMode: 'auto' });
    for (let i = 0; i < n; i++) {
      const rows = simulate(s2, { random: true, seed: (seed0 || 1000) + i });
      let tot = 0;
      rows.forEach(r => { if (r.ev != null) { tot += r.ev; heroSum[r.h] = (heroSum[r.h] || 0) + r.ev; } });
      totals.push(tot);
      (rows.deaths || []).forEach(d => { const k = `${d.h} ${d.t}턴 ${d.kind}`; deathCount[k] = (deathCount[k] || 0) + 1; });
    }
    totals.sort((a, b) => a - b);
    const q = p => totals[Math.min(n - 1, Math.floor(p * n))];
    return { n, totals, avg: totals.reduce((s, v) => s + v, 0) / n, q, min: totals[0], max: totals[n - 1], deathCount, heroSum };
  }

  const API = { BOSS, FORMATIONS, PETS, RINGS, OVERRIDES, BOSS_SCHED_VIDEO, FIRST_TURN, LAST_TURN, buildDef, skillSlots, simulate, summarize, monteCarlo, fmt };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.SimEngine = API;
})(typeof window !== 'undefined' ? window : this);
