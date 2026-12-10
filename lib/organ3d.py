"""3D 인체 장기 뷰어: 반투명 몸 안에 실제 장기를 해부학적 위치 그대로 놓고, 장기를 누르면 연구 내용을 보여준다.

모형 출처: HuBMAP CCF 3D Reference Object Library v1.2 (CC BY 4.0).
  Browne, K., Schlehlein, H., Herr II, B. W., Quardokus, E., Bueckle, A., Börner, K. (2022).
  https://hubmapconsortium.github.io/ccf/pages/ccf-3d-reference-library.html
  대부분 Visible Human 데이터(미국 국립의학도서관)로 만들었고, 뇌만 Allen Human Reference Atlas–3D (2020)다.
  모형들이 같은 인체 좌표를 쓰기 때문에 그대로 불러오면 제자리에 놓인다 (위치를 따로 맞추지 않았다).
  모양은 고치지 않고 색·투명도만 바꿔 그린다.

파일은 static/organs/*.glb에 두고 Streamlit 정적 서빙으로 받는다.
경로는 실행 중에 알아낸다. 로컬은 /app/static/..., Streamlit Cloud는 /~/+/app/static/... 이다.
three.js는 jsDelivr CDN에서 불러오므로 인터넷 연결이 필요하다.
이 파일은 계산하지 않는다. lib/health.py가 만든 장기별 연구 목록을 받아 그린다.
"""
import html as _html
import json

THREE = "https://cdn.jsdelivr.net/npm/three@0.160.0"
BODY_FILE = "skin.glb"          # 몸 바깥 윤곽 (반투명 껍데기로 쓴다)
ORGAN_FILES = {"brain": "brain.glb", "lung": "lung.glb", "heart": "heart.glb", "liver": "liver.glb",
               "kidney": "kidney.glb", "gut": "colon.glb", "bladder": "bladder.glb"}
CREDIT = "3D 모형: HuBMAP CCF 3D Reference Object Library v1.2 (CC BY 4.0) · 뇌 Allen Human Reference Atlas–3D"


def html(organs: list, urine_jh: float, height: int = 460) -> str:
    return (_TEMPLATE.replace("__DATA__", json.dumps({o["organ"]: o for o in organs}, ensure_ascii=False))
            .replace("__FILES__", json.dumps(ORGAN_FILES)).replace("__BODYFILE__", BODY_FILE)
            .replace("__THREE__", THREE).replace("__URINE__", f"{urine_jh:g}")
            .replace("__CREDIT__", _html.escape(CREDIT)).replace("__H__", str(height)))


_TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8">
<link href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css" rel="stylesheet">
<style>
 :root{--bg:#ffffff;--line:#e5e7eb;--ink:#333333;--sub:#4b5563;--mute:#6b7280;--acc:#3b82f6}
 body{margin:0;font-family:Pretendard,sans-serif;background:#ffffff;color:var(--ink);overflow:hidden}
 .wrap{display:grid;grid-template-columns:1fr 290px;gap:12px;height:__H__px;padding:3px}
 .card{background:var(--bg);border:1px solid var(--line);border-radius:16px;padding:14px 16px;overflow:auto}
 #stage{padding:0;position:relative;overflow:hidden;background:radial-gradient(60% 70% at 50% 35%,#FFFFFF 0%,#f3f4f6 75%)}
 #cv{width:100%;height:100%;display:block;cursor:grab}
 #cv:active{cursor:grabbing}
 #load{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:var(--mute);font-size:13px;pointer-events:none}
 #cr{position:absolute;left:12px;bottom:9px;font-size:9px;color:var(--mute);max-width:72%;line-height:1.35}
 #tip{position:absolute;padding:4px 9px;border-radius:8px;background:rgba(255,255,255,.96);border:1px solid var(--line);
   font-size:12px;font-weight:700;pointer-events:none;opacity:0;transition:opacity .12s;white-space:nowrap}
 #legend{position:absolute;right:12px;top:12px;display:flex;flex-direction:column;gap:5px}
 .lg{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--sub)}
 .lg i{width:9px;height:9px;border-radius:3px;display:inline-block}
 .t{font-size:19px;font-weight:800;margin:0 0 6px}
 .tag{display:inline-block;padding:4px 10px;border-radius:9px;font-weight:700;font-size:12px;margin-bottom:10px;border:1px solid var(--line)}
 .r{padding:10px 12px;border-radius:12px;background:#f9fafb;border:1px solid var(--line);margin-bottom:8px}
 .r .k{font-size:11px;color:var(--mute);font-weight:700}
 .r .v{font-size:13.5px;margin-top:3px;line-height:1.55;color:var(--ink)}
 .r .v b{color:var(--acc)}
 .note{font-size:12px;color:var(--sub);line-height:1.6}
 .back{font-size:12px;color:var(--mute);cursor:pointer;margin-top:8px}
</style></head><body>
<div class="wrap">
 <div class="card" id="stage"><canvas id="cv"></canvas><div id="load">인체 모형을 불러오는 중…</div>
  <div id="tip"></div><div id="legend"></div><div id="cr">__CREDIT__</div></div>
 <div class="card" id="panel"></div>
</div>
<script type="importmap">{"imports":{"three":"__THREE__/build/three.module.js","three/addons/":"__THREE__/examples/jsm/"}}</script>
<script type="module">
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';

const O = __DATA__, FILES = __FILES__, URINE = __URINE__;
const IARC = {sufficient:["충분한 근거","#fb7185"], limited:["제한적 근거","#fbbf24"], none:["분류 없음","#60a5fa"]};
let sel = null, spin = true, bodyMesh = null;
const picks = {};
const stage = document.getElementById('stage'), cv = document.getElementById('cv'), tipEl = document.getElementById('tip');
const renderer = new THREE.WebGLRenderer({canvas:cv, antialias:true, alpha:true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const scene = new THREE.Scene();
const cam = new THREE.PerspectiveCamera(32, 1, 0.01, 50);
cam.position.set(0, 0, 1);
const rig = new THREE.Group(); scene.add(rig);
const ctr = new OrbitControls(cam, cv);
ctr.enableDamping = true; ctr.enablePan = false;
scene.add(new THREE.HemisphereLight(0xdbeafe, 0x0b0e14, 1.5));
const k1 = new THREE.DirectionalLight(0xffffff, 2.0); k1.position.set(2, 3, 4); scene.add(k1);
const k2 = new THREE.DirectionalLight(0x9ec5ff, .9); k2.position.set(-3, 1, 2); scene.add(k2);
const k3 = new THREE.DirectionalLight(0x34e5a0, .5); k3.position.set(0, 1, -4); scene.add(k3);
let fitRadius = 0;
function fit(){                       // 화면 비율을 보고 장기가 꽉 차게 카메라를 물린다
  if (!fitRadius) return;
  const vF = cam.fov * Math.PI / 180, hF = 2 * Math.atan(Math.tan(vF / 2) * cam.aspect);
  const d = fitRadius / Math.sin(Math.min(vF, hF) / 2) * .95;
  cam.position.setLength(d || 1); ctr.minDistance = d * .25; ctr.maxDistance = d * 2.4; ctr.update();}
// 칸 크기는 늦게 잡힌다. 0으로 잡히면 화면이 비므로 매 프레임 크기를 확인해 다시 맞춘다
let sw = 0, sh = 0;
function resize(){
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h || (w === sw && h === sh)) return;
  sw = w; sh = h;
  renderer.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); fit();}
new ResizeObserver(resize).observe(stage); resize();

// 앱이 어느 경로에 올라가 있는지 알아낸다. 로컬은 '/', Streamlit Cloud는 '/~/+/'라서
// '/app/static/...'으로 적으면 Cloud에서 껍데기 HTML이 돌아온다.
const APP_BASE = (() => {
  for (const u of [document.baseURI, (() => { try { return window.parent.location.href; } catch (e) { return ''; } })()]) {
    if (!u || u.startsWith('about:')) continue;
    try { return new URL('.', u).pathname; } catch (e) {}
  }
  return '/';
})();

const loader = new GLTFLoader();
const load = f => new Promise((res, rej)=>loader.load(APP_BASE + 'app/static/organs/' + f, g=>res(g.scene), undefined, rej));
// 반투명 껍데기. transmission(굴절)은 화면 크기가 잡히기 전에 만들면 빈 화면이 되어 쓰지 않는다
const bodyMat = new THREE.MeshStandardMaterial({color:0x9fb3cc, transparent:true, opacity:.11, roughness:.3,
  metalness:0, side:THREE.DoubleSide, depthWrite:false});

function tint(root, hex){
  const c = new THREE.Color(hex);
  root.traverse(o=>{if(o.isMesh) o.material = new THREE.MeshStandardMaterial({color:c, roughness:.45, metalness:.08,
    emissive:c, emissiveIntensity:.12});});
}
(async function build(){
  try {
    const body = await load('__BODYFILE__');
    body.traverse(o=>{if(o.isMesh){o.material = bodyMat; o.renderOrder = 2;}});
    bodyMesh = body; rig.add(body);
    document.getElementById('load').textContent = '장기를 불러오는 중…';
    for (const [k, f] of Object.entries(FILES)) {
      try {
        const g = await load(f);
        g.userData.organ = k;
        tint(g, IARC[(O[k] || {iarc:'none'}).iarc][1]);
        picks[k] = g; rig.add(g);
      } catch(e) {}
    }
    // 장기(몸통)에 맞춰 화면을 잡는다. 몸 전체를 잡으면 다리까지 들어와 장기가 너무 작아진다
    rig.updateMatrixWorld(true);
    const ob = new THREE.Box3();
    Object.values(picks).forEach(g=>ob.expandByObject(g));
    rig.position.sub(ob.getCenter(new THREE.Vector3()));
    rig.updateMatrixWorld(true);
    fitRadius = ob.getSize(new THREE.Vector3()).length() / 2;
    fit();
    document.getElementById('load').textContent = '';
    document.getElementById('legend').innerHTML = Object.values(IARC)
      .map(v=>`<span class="lg"><i style="background:${v[1]}"></i>${v[0]}</span>`).join('');
    paint();
  } catch(e) { document.getElementById('load').textContent = '모형을 불러오지 못했어요'; }
})();

const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
function hit(ev){
  const b = cv.getBoundingClientRect();
  ptr.x = ((ev.clientX - b.left) / b.width) * 2 - 1;
  ptr.y = -((ev.clientY - b.top) / b.height) * 2 + 1;
  ray.setFromCamera(ptr, cam);
  const hits = ray.intersectObjects(Object.values(picks), true);
  if (!hits.length) return null;
  let o = hits[0].object;
  while (o && !o.userData.organ) o = o.parent;
  return o ? o.userData.organ : null;
}
cv.addEventListener('pointermove', ev=>{
  const k = hit(ev);
  cv.style.cursor = k ? 'pointer' : 'grab';
  if (k && O[k]) {const b = cv.getBoundingClientRect();
    tipEl.textContent = O[k].organ_name; tipEl.style.opacity = 1;
    tipEl.style.left = (ev.clientX - b.left + 12) + 'px'; tipEl.style.top = (ev.clientY - b.top + 10) + 'px';}
  else tipEl.style.opacity = 0;
});
let down = null;
cv.addEventListener('pointerdown', ev=>{down = [ev.clientX, ev.clientY]; spin = false;});
cv.addEventListener('pointerup', ev=>{
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 4) return;
  const k = hit(ev);
  sel = k || (sel === 'skin' ? null : 'skin');        // 장기 밖을 누르면 피부
  paint();
});

function paint(){
  for (const [k, g] of Object.entries(picks)) {
    const dim = sel && sel !== k;
    g.traverse(o=>{if(o.isMesh){o.material.transparent = dim; o.material.opacity = dim ? .16 : 1;
      o.material.emissiveIntensity = (k === sel) ? .45 : .12;}});
  }
  if (bodyMesh) bodyMesh.traverse(o=>{if(o.isMesh) o.material.opacity = (sel === 'skin') ? .4 : .11;});
  const pn = document.getElementById('panel');
  if (!sel) {
    pn.innerHTML = `<div class="t">어느 장기와 관련이 보고됐을까요?</div>
      <div class="note">국제암연구소(IARC)는 무기 비소를 1군 발암물질로 분류하고
      <b style="color:#fb7185">폐·방광·피부</b>에 충분한 근거가 있다고 봤어요. <b style="color:#fbbf24">간·신장</b>은 제한적 근거예요.</div>
      <div class="r" style="margin-top:10px"><div class="k">보는 법</div><div class="v">장기를 누르면 그 장기의 실험 연구가 나와요.
      몸 바깥을 누르면 피부예요. 끌어서 돌리고 휠로 확대할 수 있어요.</div></div>
      <div class="note">⚠️ 연구에서 보고된 내용이고, 특정 지역 주민의 건강 상태를 뜻하지 않아요.</div>`;
    return;
  }
  const o = O[sel], [lab, col] = IARC[o.iarc], has = o.conc_low_um != null;
  const rng = has ? (o.conc_low_um === o.conc_high_um ? `${o.conc_low_um} µM` : `${o.conc_low_um}~${o.conc_high_um} µM`) : '';
  pn.innerHTML = `<div class="t">${o.organ_name}</div>
    <span class="tag" style="color:${col}">IARC ${lab}</span>
    <div class="r"><div class="k">실험 모델</div><div class="v">${has ? o.model : '사람 오가노이드 연구를 찾지 못했어요'}</div></div>
    ${has ? `<div class="r"><div class="k">변화가 나타난 농도</div><div class="v"><b>${rng}</b> (약 ${(o.conc_low_um*74.922).toFixed(0)} µg/L)<br>${o.effect}</div></div>
    <div class="r"><div class="k">주민 실측값과 비교</div><div class="v">실험 농도는 주민 소변 비소(${URINE} µg/L)의 <b>약 ${o.ratio}배</b></div></div>
    <div class="r"><div class="k">주의할 점</div><div class="v">${o.caveat}</div></div>`
    : `<div class="r"><div class="k">대신 알려진 것</div><div class="v">${o.effect}. ${o.caveat}</div></div>`}
    <div class="back" id="back">← 전체 보기</div>`;
  document.getElementById('back').onclick = ()=>{sel = null; paint();};
}
(function loop(){requestAnimationFrame(loop); resize();
  if (spin) rig.rotation.y += .003; ctr.update(); renderer.render(scene, cam);})();
paint();
</script></body></html>"""
