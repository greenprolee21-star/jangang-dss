// 치유 공법 과정 3D 디오라마. 흙 단면 블록 위에서 공법이 해마다 진행되는 모습을 보여준다.
// 색·게이지 수치는 Python 모형(P.total, P.expo)에서 오고, 장비·식물 모습은 개념 그림이다.

const S = 30, TOP = 1.2, SUB = 3.0, BASE = 1.0;      // 블록 크기(m), 표토·심토 두께(그림용 과장), 받침
const meth = P.method;
shadowBox(40, 0, 0);
scene.fog = new THREE.Fog(0xd6e6f2, 120, 400);
camera.position.set(-36, 26, 48); controls.target.set(0, 4, 0); controls.minDistance = 15; controls.maxDistance = 140;

// ---------- 주변 바닥 ----------
const ground = mesh(new THREE.PlaneGeometry(400, 400), std(0x8fb36a, { roughness: 1 }), 0, -0.02, 0);
ground.rotation.x = -Math.PI / 2; ground.castShadow = false;
for (let i = 0; i < 14; i++) {
  const a = (i / 14) * Math.PI * 2, r = 34 + (i % 3) * 6;
  tree(Math.cos(a) * r, 0, Math.sin(a) * r, 0.9 + (i % 4) * 0.15);
}

// ---------- 흙 단면 블록 (땅을 잘라낸 모습) ----------
const blk = new THREE.Group(); scene.add(blk);                    // 땅 위에 올려 둔 전시 블록
const soilTex = (base) => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 128; const g = cv.getContext('2d');
  g.fillStyle = base; g.fillRect(0, 0, 128, 128);
  for (let i = 0; i < 900; i++) { g.fillStyle = `rgba(0,0,0,${Math.random() * 0.25})`; g.fillRect(Math.random() * 128, Math.random() * 128, 2, 2); }
  const t = new THREE.CanvasTexture(cv); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(4, 4); t.colorSpace = THREE.SRGBColorSpace; return t;
};
const baseM = std(0x6b5843, { map: soilTex('#6b5843') });
box(S, BASE, S, baseM, 0, 0, 0, blk);
const subM = new THREE.MeshStandardMaterial({ map: soilTex('#a07850'), roughness: 1 });
const sub = box(S, SUB, S, subM, 0, BASE, 0, blk);
const topM = new THREE.MeshStandardMaterial({ map: soilTex('#8a6a48'), roughness: 1 });
const top = box(S, TOP, S, topM, 0, BASE + SUB, 0, blk);
const surfY = BASE + SUB + TOP + 0.01;                // 블록 윗면(지표) 높이
// 단면 눈금
label('표토 0~15 cm', S / 2 + 0.3, surfY - TOP / 2, S / 2, 'axis');
label('심토 15 cm~1 m', S / 2 + 0.3, surfY - TOP - SUB / 2, S / 2, 'axis');

// ---------- 공법별 소품 ----------
const props = {};
function fence() {
  const g = new THREE.Group(); scene.add(g);
  const post = new THREE.CylinderGeometry(0.08, 0.08, 1.6, 6);
  for (let i = -S / 2; i <= S / 2; i += 2.5) {
    [[i, -S / 2], [i, S / 2], [-S / 2, i], [S / 2, i]].forEach(([x, z]) => mesh(post, M.steel, x, surfY + 0.8, z, g));
  }
  [[0, -S / 2, 0], [0, S / 2, 0], [-S / 2, 0, 1], [S / 2, 0, 1]].forEach(([x, z, r]) => {
    const w = mesh(new THREE.BoxGeometry(S, 0.9, 0.03), new THREE.MeshStandardMaterial({ color: 0xcccccc, wireframe: true }), x, surfY + 1.0, z, g);
    if (r) w.rotation.y = Math.PI / 2;
  });
  box(2.4, 1.2, 0.1, M.yellow, -S / 2 + 3, surfY + 1.3, -S / 2 - 0.2, g);
  label('출입 관리', -S / 2 + 3, surfY + 3.2, -S / 2, 'tag', g);
  return g;
}
function grass(count = 900, scale = 1) {
  const geo = new THREE.ConeGeometry(0.06, 0.5, 3), im = new THREE.InstancedMesh(geo, M.green, count), d = new THREE.Object3D();
  for (let i = 0; i < count; i++) {
    d.position.set((Math.random() - .5) * (S - 1), surfY + 0.25, (Math.random() - .5) * (S - 1));
    d.rotation.set((Math.random() - .5) * 0.3, Math.random() * 3, 0); d.scale.setScalar(scale); d.updateMatrix(); im.setMatrixAt(i, d.matrix);
  }
  im.castShadow = true; im.frustumCulled = false; scene.add(im); return im;
}
// 고사리(Pteris vittata) 잎: 깃꼴 잎을 캔버스로 그린 투명 텍스처
function fernGeometry() {
  const cv = document.createElement('canvas'); cv.width = 64; cv.height = 256; const g = cv.getContext('2d');
  g.strokeStyle = '#2f6b25'; g.lineWidth = 3; g.beginPath(); g.moveTo(32, 256); g.lineTo(32, 6); g.stroke();
  g.fillStyle = '#4e9a35';
  for (let y = 20; y < 250; y += 9) {
    const L = 26 * Math.sin((y / 256) * Math.PI) + 4;
    [-1, 1].forEach(s => { g.beginPath(); g.ellipse(32 + s * L / 2, y, L / 2, 3, s * -0.35, 0, Math.PI * 2); g.fill(); });
  }
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.MeshStandardMaterial({ map: tex, alphaTest: 0.5, side: THREE.DoubleSide, roughness: 0.9 });
  const parts = [];
  for (let k = 0; k < 9; k++) {
    const f = new THREE.PlaneGeometry(0.35, 1.3, 1, 6);
    const pos = f.attributes.position;
    for (let i = 0; i < pos.count; i++) { const y = pos.getY(i) + 0.65; pos.setZ(i, 0.28 * y * y); pos.setY(i, y); }
    f.rotateX(-0.35 - (k % 3) * 0.15); f.rotateY((k / 9) * Math.PI * 2);
    parts.push(f);
  }
  return [mergeGeometries(parts), mat];
}
function ferns(spacing = 2) {
  const [geo, mat] = fernGeometry(), pts = [];
  for (let x = -S / 2 + 1; x < S / 2; x += spacing) for (let z = -S / 2 + 1; z < S / 2; z += spacing) pts.push([x, z]);
  const im = new THREE.InstancedMesh(geo, mat, pts.length); im.castShadow = true; im.frustumCulled = false; scene.add(im);
  // 앞 단면에 뿌리
  const roots = new THREE.Group(); scene.add(roots);
  const rm = new THREE.LineBasicMaterial({ color: 0xe8d7b0 });
  pts.filter(([, z]) => z > S / 2 - spacing).forEach(([x]) => {
    for (let r = 0; r < 4; r++) {
      const pts3 = [new THREE.Vector3(x, surfY, S / 2 + 0.03)];
      for (let k = 1; k <= 5; k++) pts3.push(new THREE.Vector3(x + (Math.random() - .5) * 0.8 * k * 0.3, surfY - k * TOP * 0.22, S / 2 + 0.03));
      roots.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts3), rm));
    }
  });
  return { im, pts, roots };
}
function setFerns(f, scale) {
  const d = new THREE.Object3D();
  f.pts.forEach(([x, z], i) => {
    d.position.set(x, surfY, z); d.rotation.y = (i * 2.4) % 6.28; d.scale.setScalar(Math.max(scale, 0.001) * 1.8 * (0.85 + (i % 5) * 0.06));
    d.updateMatrix(); f.im.setMatrixAt(i, d.matrix);
  });
  f.im.instanceMatrix.needsUpdate = true; f.roots.visible = scale > 0.15;
}
function tractor() {
  const g = new THREE.Group(); scene.add(g);
  rbox(2.6, 1.6, 1.8, 0.25, std(0x2e7d32, { metalness: 0.3, roughness: 0.5 }), 0, 0.8, 0, g);
  rbox(1.3, 1.3, 1.4, 0.2, M.glassDark, -0.4, 2.3, 0, g);
  [[-0.8, 0.9], [0.9, 0.6]].forEach(([x, r]) => [-1.0, 1.0].forEach(z => {
    const w = mesh(new THREE.CylinderGeometry(r, r, 0.5, 20), M.black, x, r, z, g); w.rotation.x = Math.PI / 2;
  }));
  rbox(2.2, 1.0, 2.6, 0.15, std(0x546e7a), 2.6, 0.9, 0, g);       // 살포기 호퍼
  return g;
}
function particles(count, colors) {
  const geo = new THREE.IcosahedronGeometry(0.13, 0), im = new THREE.InstancedMesh(geo, std(0xffffff), count);
  const c = new THREE.Color();
  for (let i = 0; i < count; i++) im.setColorAt(i, c.set(colors[i % colors.length]));
  im.frustumCulled = false; scene.add(im); return im;
}
function excavator() {
  const g = new THREE.Group(); scene.add(g);
  rbox(3.4, 0.8, 2.4, 0.2, M.black, 0, 0, 0, g);
  rbox(3, 1.8, 2.2, 0.25, M.yellow, 0, 0.8, 0, g);
  rbox(1.2, 1.4, 1.2, 0.2, M.glassDark, -0.6, 2.6, 0.4, g);
  const boom = new THREE.Group(); boom.position.set(1.2, 2.2, 0); g.add(boom);
  box(4.5, 0.4, 0.4, M.yellow, 2.2, 0, 0, boom).rotation.z = 0.5;
  box(3, 0.35, 0.35, M.yellow, 4.6, -0.6, 0, boom).rotation.z = -0.9;
  box(0.9, 0.8, 1.1, M.darkSteel, 5.6, -2.1, 0, boom);
  return { g, boom };
}
function washPlant() {
  const g = new THREE.Group(); g.position.set(S / 2 + 9, 0, -4); scene.add(g);
  const drum = mesh(new THREE.CylinderGeometry(1.6, 1.6, 6, 24), M.steel, 0, 2.6, 0, g); drum.rotation.z = Math.PI / 2;
  box(7, 1.4, 3.6, M.darkSteel, 0, 0, 0, g);
  const belt = box(10, 0.3, 1.2, M.black, -7, 1.6, 0, g); belt.rotation.z = -0.25;
  for (let i = 0; i < 6; i++) { const m = mesh(new THREE.CylinderGeometry(0.35, 0.35, 3.2, 16), M.white, 6 + i * 0.9, 1.9, 4, g); m.rotation.x = Math.PI / 2; }
  box(6, 0.6, 4, M.darkSteel, 8.2, 0, 4, g);
  cyl(1.6, 1.6, 3.4, M.steel, 9.5, 0, -3, g);
  label('세척 드럼', 0, 5.6, 0, 'tag', g); label('막(멤브레인) 처리', 8.2, 4.6, 4, 'tag', g); label('세척수 저장', 9.5, 5, -3, 'tag', g);
  return { g, drum };
}
function capAndPV() {
  const g = new THREE.Group(); scene.add(g);
  const geo = box(S, 0.12, S, std(0xe5e5e5, { roughness: 0.9 }), 0, surfY, 0, g);              // 차단 섬유층
  const clean = box(S, 0.5, S, std(0x8b6b4a, { map: soilTex('#8b6b4a') }), 0, surfY + 0.12, 0, g);  // 깨끗한 흙
  const pv = new THREE.Group(); g.add(pv);
  const panel = new THREE.BoxGeometry(1.7, 0.06, 1.0), leg = new THREE.CylinderGeometry(0.05, 0.05, 1.1, 6);
  for (let x = -S / 2 + 2; x < S / 2 - 1; x += 1.9) for (let z = -S / 2 + 2; z < S / 2 - 1; z += 3.2) {
    const p = mesh(panel, M.pv, x, surfY + 1.5, z, pv); p.rotation.x = -0.45;
    mesh(leg, M.steel, x, surfY + 1.1, z + 0.3, pv);
  }
  return { g, clean, geo, pv };
}

// ---------- 공법별 장면 ----------
if (meth === 'A') { props.fence = fence(); props.grass = grass(900, 0.8); }
if (meth === 'B') { props.tr = tractor(); props.dust = particles(500, ['#151515', '#151515', '#7a2e1a']); props.mixed = particles(1400, ['#111', '#111', '#6b2a16']); props.grass = grass(500, 0.7); }
if (meth === 'C') { props.ferns = ferns(2); props.truck = tractor(); }
if (meth === 'D') { props.ex = excavator(); props.ex.g.position.set(-4, surfY, -8); props.plant = washPlant(); }
if (meth === 'E') { props.cap = capAndPV(); }

// ---------- 화면 위 정보 ----------
const ui = document.getElementById('ui');
const yearEl = document.getElementById('year'), playEl = document.getElementById('play');
yearEl.max = P.years[P.years.length - 1];
let playing = false, tYear = 0;
playEl.onclick = () => { playing = !playing; playEl.textContent = playing ? '⏸ 멈춤' : '▶ 재생'; if (tYear >= +yearEl.max) tYear = 0; };
yearEl.oninput = () => { tYear = +yearEl.value; playing = false; playEl.textContent = '▶ 재생'; };

function interp(arr, t) {
  const i = Math.min(Math.floor(t), arr.length - 1), j = Math.min(i + 1, arr.length - 1), f = t - i;
  return arr[i] + (arr[j] - arr[i]) * f;
}
function stageText(t) {
  for (let k = P.stages.length - 1; k >= 0; k--) if (t >= P.stages[k][0]) return P.stages[k][1];
  return '';
}
function bar(id, ratio) {
  const el = document.getElementById(id), w = Math.min(100, Math.log10(Math.max(ratio, 0.3) / 0.3) / Math.log10(20 / 0.3) * 100);
  el.querySelector('.fill').style.width = w + '%'; el.querySelector('.fill').style.background = '#' + ratioColor(ratio).getHexString();
  el.querySelector('.val').textContent = ratio.toFixed(1) + '배';
}

let last = performance.now();
ticks.push(() => {
  const now = performance.now(), dt = (now - last) / 1000; last = now;
  if (playing) { tYear = Math.min(+yearEl.max, tYear + dt * 0.8); yearEl.value = tYear; if (tYear >= +yearEl.max) { playing = false; playEl.textContent = '▶ 재생'; } }
  const tot = interp(P.total, tYear), exp = interp(P.expo, tYear), frac = tYear - Math.floor(tYear);
  document.getElementById('yr').textContent = tYear.toFixed(1) + '년';
  document.getElementById('stage').textContent = stageText(tYear);
  bar('b-total', tot); bar('b-expo', exp);
  const extra = P.counters ? P.counters.map(c => `<div><span>${c[0]}</span><b>${(c[3] ? c[1][Math.min(Math.floor(tYear), c[1].length - 1)] : interp(c[1], tYear)).toLocaleString('ko-KR', { maximumFractionDigits: 1 })} ${c[2]}</b></div>`).join('') : '';
  document.getElementById('counters').innerHTML = extra;
  // 흙 색: 단면 옆면은 총량, 지표는 노출 정도
  top.material.color.copy(ratioColor(meth === 'B' || meth === 'A' || meth === 'E' ? exp : tot)).lerp(new THREE.Color(0xffffff), 0.15);
  sub.material.color.copy(ratioColor(tot * P.subRatio)).lerp(new THREE.Color(0xffffff), 0.2);

  if (meth === 'A') {
    const g = Math.min(1, tYear);
    props.grass.scale.set(1, 0.2 + g, 1); props.fence.visible = tYear > 0.05;
  }
  if (meth === 'B') {
    const pass = Math.min(1, tYear);                 // 1년차 안에 살포·혼합
    const x = -S / 2 + 2 + pass * (S - 6);
    props.tr.position.set(x, surfY, -6 + 12 * ((Math.floor(pass * 4) % 2)));
    props.tr.visible = tYear < 1.05;
    const d = new THREE.Object3D();
    for (let i = 0; i < 500; i++) {
      const fall = ((now / 700 + i * 0.37) % 1);
      d.position.set(x + 2.6 + (Math.random() - .5) * 1.8, surfY + 1.6 - fall * 1.6, props.tr.position.z + (Math.random() - .5) * 2.4);
      d.scale.setScalar(tYear < 1 ? 1 : 0); d.updateMatrix(); props.dust.setMatrixAt(i, d.matrix);
    }
    props.dust.instanceMatrix.needsUpdate = true;
    for (let i = 0; i < 1400; i++) {
      const px = -S / 2 + ((i * 7.31) % S), pz = -S / 2 + ((i * 3.77) % S);
      const shown = px < x - S / 2 + S / 2 + 2 || tYear >= 1;
      d.position.set(px, surfY + 0.02 - ((i * 0.13) % TOP) * (i % 2), i % 2 ? S / 2 + 0.03 : pz);
      d.scale.setScalar(shown ? 1.2 : 0); d.updateMatrix(); props.mixed.setMatrixAt(i, d.matrix);
    }
    props.mixed.instanceMatrix.needsUpdate = true;
    props.grass.scale.set(1, Math.max(0.05, Math.min(1, tYear - 1)), 1);
  }
  if (meth === 'C') {
    // 해마다 봄 식재 → 여름 성장 → 가을 수확(벰) → 이듬해 다시 자람
    const grow = tYear < 0.15 ? 0 : frac < 0.75 ? Math.min(1, (frac + 0.1) / 0.75) : Math.max(0.12, 1 - (frac - 0.75) * 6);
    setFerns(props.ferns, tYear < 0.1 ? 0 : grow);
    const harvesting = frac > 0.75 && tYear > 0.5;
    props.truck.visible = harvesting;
    props.truck.position.set(-S / 2 + (frac - 0.75) * 4 * S, 0, S / 2 + 4);
  }
  if (meth === 'D') {
    const work = tYear < P.washStart;
    props.ex.g.visible = work; props.plant.g.visible = true;
    props.ex.boom.rotation.z = Math.sin(now / 500) * 0.25; props.ex.g.rotation.y = Math.sin(now / 1500) * 0.6;
    props.plant.drum.rotation.y += work ? 0.04 : 0;
    top.scale.y = work ? Math.max(0.35, 1 - tYear / P.washStart * 0.6) : 1;
  }
  if (meth === 'E') {
    const b = Math.min(1, tYear);
    props.cap.geo.visible = b > 0.1; props.cap.clean.scale.y = Math.max(0.01, b); props.cap.clean.visible = b > 0.1;
    props.cap.pv.visible = tYear >= 1;
  }
});
animate();
