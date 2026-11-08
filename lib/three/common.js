// 공통 3D 엔진 (three.js r160, MIT). 장면·조명·재질·도우미 함수.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const P = JSON.parse(document.getElementById('payload').textContent);
const root = document.getElementById('root');
const W = () => root.clientWidth, H = () => root.clientHeight;

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(W(), H());
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
renderer.outputColorSpace = THREE.SRGBColorSpace;
root.appendChild(renderer.domElement);
const labelR = new CSS2DRenderer();
labelR.setSize(W(), H());
labelR.domElement.className = 'labels';
root.appendChild(labelR.domElement);

const scene = new THREE.Scene();
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.background = skyTexture();
scene.fog = new THREE.Fog(0xd6e6f2, 500, 2200);
const camera = new THREE.PerspectiveCamera(38, W() / H(), 0.3, 6000);
const controls = new OrbitControls(camera, labelR.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.49;
scene.add(new THREE.HemisphereLight(0xe0efff, 0x4a4a3a, 0.75));
const sun = new THREE.DirectionalLight(0xfff4e0, 2.4);
sun.position.set(-160, 240, 120);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.bias = -0.0004;
scene.add(sun, sun.target);
function shadowBox(size, cx = 0, cz = 0) {
  const c = sun.shadow.camera;
  c.left = -size; c.right = size; c.top = size; c.bottom = -size; c.near = 1; c.far = size * 6;
  sun.target.position.set(cx, 0, cz);
  sun.position.set(cx - size * 0.7, size * 1.2, cz + size * 0.5);
  c.updateProjectionMatrix();
}

function skyTexture() {
  const cv = document.createElement('canvas'); cv.width = 2; cv.height = 512;
  const g = cv.getContext('2d'), gr = g.createLinearGradient(0, 0, 0, 512);
  gr.addColorStop(0, '#5b8fd6'); gr.addColorStop(0.55, '#a9cbee'); gr.addColorStop(1, '#eaf2f8');
  g.fillStyle = gr; g.fillRect(0, 0, 2, 512);
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; return t;
}

const std = (color, o = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.8, ...o });
const M = {
  glass: new THREE.MeshPhysicalMaterial({ color: 0x8fbfd8, metalness: 0.15, roughness: 0.04, transparent: true,
    opacity: 0.42, envMapIntensity: 1.6, clearcoat: 1 }),
  glassDark: new THREE.MeshPhysicalMaterial({ color: 0x3d6b85, metalness: 0.3, roughness: 0.06, envMapIntensity: 1.4,
    clearcoat: 1 }),
  timber: std(0xb5824f, { roughness: 0.75 }), timberDark: std(0x7a5232),
  concrete: std(0xd8d4cb, { roughness: 0.92 }), white: std(0xf2f2ef, { roughness: 0.6 }),
  corten: std(0xa0522d, { roughness: 0.65, metalness: 0.25 }), steel: std(0x9aa5ae, { metalness: 0.75, roughness: 0.3 }),
  darkSteel: std(0x3b434b, { metalness: 0.6, roughness: 0.4 }),
  pv: new THREE.MeshPhysicalMaterial({ color: 0x10205a, metalness: 0.55, roughness: 0.18, clearcoat: 1, envMapIntensity: 1.5 }),
  green: std(0x5d9b46, { roughness: 1 }), shrub: std(0x3f7d34, { roughness: 1 }), leaf: std(0x4f8f3a, { roughness: 0.95 }),
  trunk: std(0x6b4a2f), water: new THREE.MeshStandardMaterial({ color: 0x2f6f99, metalness: 0.25, roughness: 0.08,
    transparent: true, opacity: 0.92 }), paving: std(0xcfc8bb, { roughness: 0.95 }), reed: std(0x9fae5a),
  red: std(0xd94b3d), yellow: std(0xf4c430), black: std(0x1c1c1c, { roughness: 0.95 }),
};

function mesh(geo, mat, x = 0, y = 0, z = 0, parent = scene) {
  const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true;
  parent.add(m); return m;
}
const box = (w, h, d, mat, x, y, z, parent) => mesh(new THREE.BoxGeometry(w, h, d), mat, x, y + h / 2, z, parent);
const rbox = (w, h, d, r, mat, x, y, z, parent) => mesh(new RoundedBoxGeometry(w, h, d, 3, r), mat, x, y + h / 2, z, parent);
const cyl = (rt, rb, h, mat, x, y, z, parent, seg = 32, open = false) =>
  mesh(new THREE.CylinderGeometry(rt, rb, h, seg, 1, open), mat, x, y + h / 2, z, parent);

function label(text, x, y, z, cls = '', parent = scene) {
  const d = document.createElement('div'); d.className = 'lbl ' + cls; d.innerHTML = text;
  const o = new CSS2DObject(d); o.position.set(x, y, z); parent.add(o); return o;
}

function tree(x, y, z, s = 1, parent = scene) {
  const g = new THREE.Group(); g.position.set(x, y, z); g.userData.tree = true; parent.add(g);
  cyl(0.25 * s, 0.35 * s, 3 * s, M.trunk, 0, 0, 0, g, 8);
  const a = new THREE.IcosahedronGeometry(2.2 * s, 1);
  mesh(a, M.leaf, 0, 4.2 * s, 0, g); mesh(a, M.shrub, 1.1 * s, 3.4 * s, 0.6 * s, g).scale.setScalar(0.75);
  mesh(a, M.leaf, -0.9 * s, 3.6 * s, -0.7 * s, g).scale.setScalar(0.7);
  return g;
}

const PEOPLE_COLORS = [0xe76f51, 0x2a9d8f, 0xf4a261, 0x264653, 0xe9c46a, 0x8ab17d, 0x6d597a, 0xb5838d];
function people(points, parent = scene) {
  const geo = new THREE.CapsuleGeometry(0.28, 1.1, 4, 8);
  points.forEach(([x, y, z], i) => {
    const p = mesh(geo, std(PEOPLE_COLORS[i % PEOPLE_COLORS.length]), x, y + 0.85, z, parent);
    const h = mesh(new THREE.SphereGeometry(0.22, 10, 8), std(0xe8c4a0), 0, 0.85, 0, p);
  });
}

// 기준 대비 배수 → 색 (지도와 같은 그라데이션)
const STOPS = P.stops || [];
function ratioColor(r) {
  const lr = Math.log(Math.max(r, 1e-6));
  for (let i = 1; i < STOPS.length; i++) {
    const [x1, c1] = STOPS[i];
    if (lr <= Math.log(x1)) {
      const [x0, c0] = STOPS[i - 1], t = (lr - Math.log(x0)) / (Math.log(x1) - Math.log(x0) || 1);
      return new THREE.Color(`rgb(${c0.map((c, k) => Math.round(c + (c1[k] - c) * t)).join(',')})`);
    }
  }
  const c = STOPS.length ? STOPS[STOPS.length - 1][1] : [200, 50, 50];
  return new THREE.Color(`rgb(${c.join(',')})`);
}

const ticks = [];
function animate() {
  requestAnimationFrame(animate);
  const t = performance.now() / 1000;
  ticks.forEach(f => f(t));
  controls.update();
  renderer.render(scene, camera);
  labelR.render(scene, camera);
}
window.addEventListener('resize', () => {
  camera.aspect = W() / H(); camera.updateProjectionMatrix();
  renderer.setSize(W(), H()); labelR.setSize(W(), H());
});
