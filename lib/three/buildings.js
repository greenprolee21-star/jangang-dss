// 치유 후 시설 개념 모델 (실제 지형 위). common.js 다음에 이어 붙여 실행된다.

// ---------- 지형 (실제 DEM) ----------
function terrainMesh(dem) {
  const { w, h, step, elev } = dem;
  const geo = new THREE.PlaneGeometry((w - 1) * step, (h - 1) * step, w - 1, h - 1);
  geo.rotateX(-Math.PI / 2);
  const pos = geo.attributes.position, col = [];
  const cSea = new THREE.Color(0x2f6f99), cSand = new THREE.Color(0xd9c9a0), cLow = new THREE.Color(0x7aa35a),
    cHigh = new THREE.Color(0x3f6e33);
  for (let i = 0; i < pos.count; i++) {
    const gx = i % w, gy = Math.floor(i / w);
    const e = elev[(h - 1 - gy) * w + gx];               // 북쪽이 -z
    const sea = e <= 0.5;
    pos.setY(i, sea ? -0.6 : e);
    const n = (Math.sin(gx * 1.7) * Math.cos(gy * 2.3) + 1) * 0.04;
    const c = sea ? cSea.clone() : (e < 2 ? cSand.clone() : cLow.clone().lerp(cHigh, Math.min(1, e / 35) + n));
    col.push(c.r, c.g, c.b);
  }
  geo.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  geo.computeVertexNormals();
  const m = mesh(geo, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 1 }), 0, 0, 0);
  m.castShadow = false;
  const water = mesh(new THREE.PlaneGeometry(6000, 6000), M.water, 0, 0.15, 0);
  water.rotation.x = -Math.PI / 2; water.castShadow = false;
  return m;
}
function groundAt(x, z) {
  const d = P.dem, gx = Math.round(x / d.step + (d.w - 1) / 2), gy = Math.round(z / d.step + (d.h - 1) / 2);
  if (gx < 0 || gy < 0 || gx >= d.w || gy >= d.h) return 0;
  return Math.max(0.3, d.elev[(d.h - 1 - gy) * d.w + gx]);
}

// ---------- 건축 요소 ----------
function curtainWall(g, w, h, d, floorH = 4, mull = 3.2) {
  box(w, h, d, M.glass, 0, 0, 0, g);
  for (let y = floorH; y < h; y += floorH) box(w + 0.3, 0.35, d + 0.3, M.white, 0, y - 0.17, 0, g);
  box(w + 0.6, 0.6, d + 0.6, M.white, 0, h, 0, g);
  for (let x = -w / 2; x <= w / 2 + 0.01; x += mull) {
    box(0.18, h, 0.25, M.darkSteel, x, 0, d / 2, g); box(0.18, h, 0.25, M.darkSteel, x, 0, -d / 2, g);
  }
  for (let z = -d / 2; z <= d / 2 + 0.01; z += mull) {
    box(0.25, h, 0.18, M.darkSteel, w / 2, 0, z, g); box(0.25, h, 0.18, M.darkSteel, -w / 2, 0, z, g);
  }
}
function louvres(g, w, h, z, gap = 0.9) {
  for (let x = -w / 2 + 0.4; x < w / 2; x += gap) box(0.12, h - 0.6, 0.6, M.timber, x, 0.3, z, g);
}
function pvArray(g, w, d, y, tilt = 0.32, rowGap = 2.6) {
  const geo = new THREE.BoxGeometry(1.7, 0.06, 1.0), frame = new THREE.BoxGeometry(0.05, 0.6, 0.05);
  for (let z = -d / 2 + 1; z <= d / 2 - 1; z += rowGap) {
    for (let x = -w / 2 + 1; x <= w / 2 - 1; x += 1.8) {
      const p = mesh(geo, M.pv, x, y + 0.55, z, g); p.rotation.x = -tilt;
      mesh(frame, M.steel, x, y + 0.3, z + 0.35, g);
    }
  }
}
function greenRoof(g, w, d, y) {
  box(w, 0.5, d, M.green, 0, y, 0, g);
  const s = new THREE.IcosahedronGeometry(0.7, 0);
  for (let i = 0; i < w * d / 18; i++) {
    const m = mesh(s, i % 3 ? M.shrub : M.leaf, (Math.random() - .5) * (w - 2), y + 0.8, (Math.random() - .5) * (d - 2), g);
    m.scale.setScalar(0.6 + Math.random() * 0.9);
  }
  for (let x = -w / 2 + 3; x < w / 2; x += 12) tree(x, y + 0.5, (Math.random() - .5) * d * 0.5, 0.55, g);
}
function railing(g, w, d, y) {
  const mat = M.glass;
  box(w, 1.1, 0.06, mat, 0, y, d / 2, g); box(w, 1.1, 0.06, mat, 0, y, -d / 2, g);
}

// ---------- 시설 ----------
const BUILD = {
  eco(g) {   // 습지로 내려가는 3단 테라스, 유리 커튼월, 목재 루버, 녹색지붕, 원형 아트리움
    const t1 = new THREE.Group(); g.add(t1); curtainWall(t1, 64, 12, 18); louvres(t1, 64, 12, 9.4);
    pvArray(t1, 60, 16, 12.6);
    const t2 = new THREE.Group(); t2.position.z = 20; g.add(t2);
    box(52, 8, 18, M.timber, 0, 0, 0, t2); box(52.4, 2.6, 18.4, M.glassDark, 0, 2.4, 0, t2);
    greenRoof(t2, 52, 18, 8); railing(t2, 52, 18, 8.5);
    const t3 = new THREE.Group(); t3.position.z = 40; g.add(t3);
    box(40, 4, 18, M.timber, 0, 0, 0, t3); box(40.4, 2.2, 18.4, M.glassDark, 0, 0.9, 0, t3);
    greenRoof(t3, 40, 18, 4);
    for (let i = 0; i < 8; i++) box(6, 0.5, 1.2, M.concrete, -22, i * 1, 29 + i * 1.3, g);        // 지붕 잇는 계단
    const at = new THREE.Group(); at.position.set(38, 0, 10); g.add(at);
    cyl(11, 11, 14, M.glass, 0, 0, 0, at, 48, true);
    for (let a = 0; a < Math.PI * 2; a += Math.PI / 12) cyl(0.18, 0.18, 14, M.white, Math.cos(a) * 11, 0, Math.sin(a) * 11, at, 6);
    const dome = mesh(new THREE.SphereGeometry(11.2, 48, 16, 0, Math.PI * 2, 0, Math.PI / 2.6), M.glass, 0, 14, 0, at);
    box(70, 0.25, 30, M.paving, 0, 0, -26, g);                                                   // 앞마당
    for (let x = -30; x <= 30; x += 10) tree(x, 0.25, -36, 0.9, g);
    const pts = []; for (let i = 0; i < 26; i++) pts.push([(Math.random() - .5) * 60, 0.25, -18 - Math.random() * 18]);
    people(pts, g);
    label('장항 에코센터', 0, 22, 0, 'fac', g);
  },
  heritage(g) {   // 내후성강 톱날지붕 갤러리 + 격자 전망탑
    for (let x = -36; x <= 36; x += 12) {
      const s = new THREE.Shape(); s.moveTo(-6, 0); s.lineTo(6, 0); s.lineTo(6, 2.4); s.lineTo(-6, 0);
      const pr = mesh(new THREE.ExtrudeGeometry(s, { depth: 13, bevelEnabled: false }), M.corten, x, 6, -6.5, g);
      const gl = box(0.2, 2.4, 13, M.glass, x + 5.9, 6, 0, g);
    }
    box(84, 6, 13, M.corten, 0, 0, 0, g); box(84.2, 2.6, 13.2, M.glassDark, 0, 0.6, 0, g);
    const tw = new THREE.Group(); tw.position.set(50, 0, 6); g.add(tw);
    const leg = new THREE.BoxGeometry(0.5, 30, 0.5), br = new THREE.BoxGeometry(0.25, 0.25, 9);
    [[-4, -4], [4, -4], [4, 4], [-4, 4]].forEach(([x, z]) => mesh(leg, M.darkSteel, x, 15, z, tw));
    for (let y = 3; y < 30; y += 3) {
      mesh(br, M.darkSteel, 4, y, 0, tw); mesh(br, M.darkSteel, -4, y, 0, tw);
      mesh(br, M.darkSteel, 0, y, 4, tw).rotation.y = Math.PI / 2; mesh(br, M.darkSteel, 0, y, -4, tw).rotation.y = Math.PI / 2;
    }
    box(14, 3.2, 14, M.glass, 0, 30, 0, tw); box(15, 0.4, 15, M.white, 0, 30, 0, tw); box(15, 0.4, 15, M.white, 0, 33.2, 0, tw);
    people([[0, 30.4, 3], [3, 30.4, -2], [-4, 30.4, 1]], tw);
    for (let x = -40; x <= 40; x += 16) tree(x, 0, -14, 0.8, g);
    people([[-20, 0, -10], [-5, 0, -11], [12, 0, -9], [30, 0, -12]], g);
    label('산업유산 갤러리·전망탑', 0, 38, 0, 'fac', g);
  },
  biorefinery(g) {   // 아치형 유리온실 6동 + 처리동(태양광 지붕) + 저장탱크 + 배관
    for (let i = 0; i < 6; i++) {
      const x = -45 + i * 10;
      const arch = mesh(new THREE.CylinderGeometry(5, 5, 30, 24, 1, true, 0, Math.PI), M.glass, x, 4, 0, g);
      arch.rotation.z = Math.PI / 2; arch.rotation.y = Math.PI / 2;
      for (let z = -15; z <= 15; z += 3) {
        const rib = mesh(new THREE.TorusGeometry(5, 0.08, 6, 24, Math.PI), M.white, x, 4, z, g);
      }
      box(10, 4, 30, M.glass, x, 0, 0, g);
      for (let z = -12; z <= 12; z += 3) box(7, 0.6, 1.2, M.green, x, 0.6, z, g);
    }
    const pb = new THREE.Group(); pb.position.set(30, 0, 0); g.add(pb);
    box(26, 9, 20, M.concrete, 0, 0, 0, pb); box(26.3, 3, 20.3, M.glassDark, 0, 3, 0, pb); pvArray(pb, 24, 18, 9);
    [[48, -6], [48, 4], [56, -1]].forEach(([x, z]) => { cyl(3.2, 3.2, 12, M.steel, x, 0, z, g); mesh(new THREE.SphereGeometry(3.2, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), M.steel, x, 12, z, g); });
    const path = new THREE.CatmullRomCurve3([new THREE.Vector3(43, 7, 0), new THREE.Vector3(46, 9, -3), new THREE.Vector3(48, 10, -6)]);
    mesh(new THREE.TubeGeometry(path, 20, 0.35, 8), M.steel, 0, 0, 0, g);
    const truck = new THREE.Group(); truck.position.set(18, 0, 18); g.add(truck);
    rbox(4, 3, 2.4, 0.3, M.white, -3, 0.6, 0, truck); rbox(7, 2.6, 2.4, 0.2, M.green, 2.5, 0.6, 0, truck);
    label('바이오리파이너리·스마트온실', 0, 16, 0, 'fac', g);
  },
  canopy(g) {   // 태양광 캐노피 + 전기차 주차
    for (let x = -36; x <= 36; x += 12) for (const z of [-10, 10]) cyl(0.25, 0.3, 4, M.steel, x, 0, z, g, 10);
    box(86, 0.35, 34, M.darkSteel, 0, 4, 0, g); pvArray(g, 84, 32, 4.2, 0.08, 2.0);
    const cols = [0xffffff, 0x1f2937, 0xb91c1c, 0x2563eb, 0x9ca3af, 0x065f46];
    for (let x = -38; x <= 38; x += 4.2) for (const z of [-7, 7]) {
      if (Math.random() < 0.25) continue;
      const c = new THREE.Group(); c.position.set(x, 0, z); g.add(c);
      rbox(2, 1.1, 4.4, 0.35, std(cols[Math.floor(Math.random() * cols.length)], { metalness: 0.6, roughness: 0.3 }), 0, 0.35, 0, c);
      rbox(1.7, 0.7, 2.4, 0.3, M.glassDark, 0, 1.3, -0.2, c);
    }
    for (let x = -36; x <= 36; x += 12) box(0.5, 1.6, 0.4, M.white, x, 0, 0, g);   // 충전기
    box(90, 0.2, 38, M.paving, 0, 0, 0, g);
    label('태양광 캐노피 주차장', 0, 9, 0, 'fac', g);
  },
};

function boardwalk(path) {
  const plank = new THREE.BoxGeometry(2.6, 0.18, 0.5), post = new THREE.CylinderGeometry(0.12, 0.12, 1.4, 6);
  for (let i = 0; i < path.length - 1; i++) {
    const a = new THREE.Vector3(...path[i]), b = new THREE.Vector3(...path[i + 1]);
    const n = Math.ceil(a.distanceTo(b) / 0.6);
    for (let k = 0; k < n; k++) {
      const p = a.clone().lerp(b, k / n), m = mesh(plank, M.timber, p.x, p.y, p.z);
      m.lookAt(b.x, p.y, b.z); m.rotateY(Math.PI / 2);
      if (k % 6 === 0) mesh(post, M.timberDark, p.x, p.y - 0.7, p.z);
    }
  }
  const reed = new THREE.ConeGeometry(0.08, 2.2, 4);
  path.forEach(([x, y, z], i) => {
    for (let k = 0; k < 6; k++) mesh(reed, M.reed, x + (Math.random() - .5) * 12, y + 0.6, z + (Math.random() - .5) * 12);
  });
  const mid = path[Math.floor(path.length / 2)];
  people([[mid[0], mid[1], mid[2]], [path[3][0], path[3][1], path[3][2]]]);
  label('습지 관찰 데크', mid[0], mid[1] + 6, mid[2], 'fac');
}

// ---------- 장면 구성 ----------
terrainMesh(P.dem);
const MATNAME = new Map([[M.glass, '유리 외피·커튼월'], [M.glassDark, '창호·유리띠'], [M.timber, '목재 외장·루버'],
  [M.timberDark, '목재 외장·루버'], [M.white, '슬래브·구조 프레임'], [M.concrete, '콘크리트 구조동'], [M.corten, '내후성강 외피'],
  [M.steel, '철골 구조'], [M.darkSteel, '철골 구조'], [M.pv, '태양광 패널'], [M.green, '녹색지붕·조경'], [M.shrub, '녹색지붕·조경'],
  [M.leaf, '녹색지붕·조경'], [M.trunk, '녹색지붕·조경'], [M.paving, '외부 포장']]);
const ORDER = ['외부 포장', '외부 조경', '콘크리트 구조동', '슬래브·구조 프레임', '철골 구조', '유리 외피·커튼월', '창호·유리띠', '목재 외장·루버',
  '내후성강 외피', '녹색지붕·조경', '태양광 패널'];
const GAP = 7;                                             // 분해 보기에서 층 사이 간격(m)
const groups = {};
P.facilities.forEach(f => {
  const g = new THREE.Group(); g.position.set(f.x, groundAt(f.x, f.z) + 0.1, f.z); g.rotation.y = f.rot * Math.PI / 180;
  g.userData = { key: f.key, explode: 0, target: 0, labels: [] };
  scene.add(g); BUILD[f.key](g); groups[f.key] = g;
  const seen = new Set();
  g.traverse(o => {
    if (!o.isMesh) return;
    let part = MATNAME.get(o.material) || '';
    if (o.parent.userData.tree && o.parent.position.y < 2) part = '외부 조경';      // 땅 위 나무는 제자리
    o.userData.part = part; o.userData.baseY = o.position.y; o.userData.idx = Math.max(0, ORDER.indexOf(part));
    if (part) seen.add(part);
  });
  [...seen].sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b)).forEach(part => {
    const l = label(part, -52, 4 + ORDER.indexOf(part) * GAP, 0, 'part', g);
    l.element.style.opacity = 0; l.element.style.transition = 'opacity .4s'; g.userData.labels.push(l);
  });
});
if (P.deck) boardwalk(P.deck.map(([x, z]) => [x, groundAt(x, z) + 1.2, z]));
P.landmarks.forEach(l => {
  const y = groundAt(l.x, l.z);
  cyl(2.2, 3.4, 40, std(0x8a5a44), l.x, y, l.z, scene, 16);
  label(l.name, l.x, y + 46, l.z, 'mark');
});

// ---------- 카메라 이동·분해 애니메이션 ----------
let fly = null;
function flyTo(pos, tgt, dur = 1.3) {
  fly = { p0: camera.position.clone(), t0: controls.target.clone(), p1: pos, t1: tgt, s: performance.now(), d: dur * 1000 };
}
ticks.push(() => {
  if (fly) {
    const k = Math.min(1, (performance.now() - fly.s) / fly.d), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    camera.position.lerpVectors(fly.p0, fly.p1, e); controls.target.lerpVectors(fly.t0, fly.t1, e);
    if (k >= 1) fly = null;
  }
  Object.values(groups).forEach(g => {
    const u = g.userData;
    if (Math.abs(u.explode - u.target) < 0.002) return;
    u.explode += (u.target - u.explode) * 0.08;
    g.traverse(o => { if (o.isMesh && o.userData.part) o.position.y = o.userData.baseY + o.userData.idx * GAP * u.explode; });
    u.labels.forEach(l => { l.element.style.opacity = u.explode > 0.5 ? 1 : 0; });
  });
});

// ---------- 정보 패널 ----------
const panel = document.getElementById('panel');
let current = null;
const fmt = (v, d = 0) => Number(v ?? 0).toLocaleString('ko-KR', { maximumFractionDigits: d, minimumFractionDigits: d });
function bars(monthly, demand) {
  const mx = Math.max(...monthly, demand || 0) || 1;
  const b = monthly.map((v, i) => '<div class="mb" title="' + (i + 1) + '월 ' + fmt(v, 1) + ' MWh"><div class="gen" style="height:' +
    (v / mx * 100) + '%"></div><span>' + (i + 1) + '</span></div>').join('');
  const line = demand ? '<div class="dline" style="bottom:' + (demand / mx * 100) + '%"><em>월평균 수요 ' + fmt(demand, 1) + ' MWh</em></div>' : '';
  return '<div class="sub">월별 태양광 발전 (MWh)</div><div class="months">' + b + line + '</div>';
}
function cell(k, v, cls = '') { return '<div><span>' + k + '</span><b class="' + cls + '">' + v + '</b></div>'; }
function overview() {
  flyTo(new THREE.Vector3(P.center[0] - 140, 330, P.center[1] + 360), new THREE.Vector3(P.center[0], 8, P.center[1]));
  shadowBox(330, P.center[0], P.center[1]);
  Object.values(groups).forEach(g => { g.userData.target = 0; });
  panel.style.display = 'none'; current = null;
}
function select(key, move = true) {
  const g = groups[key], d = P.info[key];
  if (!g || !d) return;
  current = key;
  Object.values(groups).forEach(o => { if (o !== g) o.userData.target = 0; });
  if (move) {
    const c = g.position.clone();
    flyTo(new THREE.Vector3(c.x - 85, c.y + 55, c.z + 100), new THREE.Vector3(c.x, c.y + 8, c.z));
    shadowBox(120, c.x, c.z);
  }
  const ss = d.self_suff == null ? '—' : fmt(d.self_suff * 100) + '%';
  const net = (d.net_mwh >= 0 ? '+' : '') + fmt(d.net_mwh, 1) + ' MWh';
  panel.innerHTML =
    '<div class="ph"><h3>' + d.name + '</h3><button id="close">✕</button></div>' +
    '<div class="idea">' + d.idea + '</div>' +
    '<div class="btns"><button id="explode">' + (g.userData.target ? '원래대로 모으기' : '분해해서 보기') + '</button>' +
    '<button id="all" class="ghost">전체 배치로</button></div>' +
    '<div class="sec">☀ 태양광</div><div class="grid">' +
    cell('모듈 수', fmt(d.modules) + '장') + cell('설비용량', fmt(d.kwp, 1) + ' kWp') +
    cell('연간 발전', fmt(d.gen_mwh, 1) + ' MWh') + cell('kWp당 발전', fmt(d.yield_kwh_kwp) + ' kWh') + '</div>' +
    bars(d.monthly_mwh, d.demand_monthly_mwh) +
    '<div class="sec">⚡ 전력 수요와 수지</div><div class="grid">' +
    cell('연면적', fmt(d.gfa_m2) + ' m²') + cell('연간 수요', d.demand_mwh ? fmt(d.demand_mwh, 1) + ' MWh' : '—') +
    cell('자립률', ss) + cell('연간 수지', net, d.net_mwh >= 0 ? 'pos' : 'neg') +
    cell('온실가스 감축', fmt(d.co2_t, 1) + ' tCO₂eq') + cell('동시 수용', d.people ? fmt(d.people) + '명' : '—') + '</div>' +
    '<div class="sec">🧱 구성 요소</div><div class="comps">' +
    d.components.map(c => '<div><b>' + c['구성요소'] + '</b><span>' + fmt(c['면적(m²)']) + ' m²</span><p>' + c['역할'] + '</p></div>').join('') +
    '</div>' + (g.userData.target ? '<div class="sec">⬆ 분해 순서 (아래 → 위)</div><div class="comps">' +
      g.userData.labels.map((l, i) => '<div><b>' + (i + 1) + '. ' + l.element.textContent + '</b></div>').join('') + '</div>' : '') +
    '<div class="foot">개념 모델 · 수치는 실측 월별 일사량과 출처 확인 계수로 계산 · 월 수요는 연간 수요 ÷ 12 (계절 변동 미반영)</div>';
  panel.style.display = 'block';
  document.getElementById('close').onclick = () => { panel.style.display = 'none'; };
  document.getElementById('all').onclick = overview;
  document.getElementById('explode').onclick = () => {
    g.userData.target = g.userData.target ? 0 : 1;
    const c = g.position, up = g.userData.target ? 1 : 0;      // 분해하면 위로 쌓인 층이 다 보이게 뒤로 물러남
    flyTo(new THREE.Vector3(c.x - 85 - 45 * up, c.y + 55 + 45 * up, c.z + 100 + 60 * up), new THREE.Vector3(c.x, c.y + 8 + 28 * up, c.z));
    select(key, false);
  };
}

// ---------- 클릭으로 시설 고르기 ----------
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
let down = null;
function pick(ev) {
  const r = labelR.domElement.getBoundingClientRect();
  ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const hit = ray.intersectObjects(Object.values(groups), true)[0];
  if (!hit) return null;
  let o = hit.object;
  while (o && !(o.userData && o.userData.key)) o = o.parent;
  return o ? o.userData.key : null;
}
labelR.domElement.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
labelR.domElement.addEventListener('pointerup', e => {
  if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5) { const k = pick(e); if (k) select(k); }
  down = null;
});
labelR.domElement.addEventListener('pointermove', e => { if (!down) labelR.domElement.style.cursor = pick(e) ? 'pointer' : 'grab'; });

const focus = P.facilities.find(f => f.key === P.focus);
if (focus) {
  const c = groups[focus.key].position;
  controls.target.set(c.x, c.y + 8, c.z); camera.position.set(c.x - 85, c.y + 55, c.z + 100); shadowBox(120, c.x, c.z);
  select(focus.key, false);
} else {
  controls.target.set(P.center[0], 8, P.center[1]); camera.position.set(P.center[0] - 140, 330, P.center[1] + 360);
  shadowBox(330, P.center[0], P.center[1]);
}
window.__select = select; window.__groups = groups;   // 디버그·테스트용
animate();
