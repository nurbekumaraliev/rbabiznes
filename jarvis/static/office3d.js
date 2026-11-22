import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const TEAM_SCREEN = {
  boss: 'chat',
  marketing: 'chart',
  video: 'timeline',
  sales: 'chart',
  it: 'code',
  eng: 'code',
  finance: 'chart',
  research: 'browser'
};

const SKIN_TONES = ['#f2c9a0', '#e6b58a', '#cf9567', '#a86f4b', '#7d4f35', '#f7dcc0'];
const HAIR_TONES = ['#2b2320', '#4a3427', '#6b4a2f', '#1c1a1a', '#8a5a3b', '#3d3a44'];
const SOFA_COLORS = ['#c96f5a', '#d9a05b', '#6f8f7a', '#8a6fa8', '#b06b7a', '#5f8fa6'];

function hashStr(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function pseudo(i, seed) {
  const x = Math.sin(i * 127.1 + seed * 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function makeSkyTexture() {
  const c = document.createElement('canvas');
  c.width = 8;
  c.height = 512;
  const ctx = c.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, '#6fa8e8');
  g.addColorStop(0.45, '#b9d7f2');
  g.addColorStop(0.78, '#f3e2c8');
  g.addColorStop(1, '#ffd9a8');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 8, 512);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function makeNightSky() {
  const c = document.createElement('canvas');
  c.width = 512; c.height = 512;
  const ctx = c.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, '#060b1f'); g.addColorStop(0.6, '#16224a'); g.addColorStop(1, '#3a3157');
  ctx.fillStyle = g; ctx.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 260; i++) {
    const x = pseudo(i, 7) * 512, y = pseudo(i, 13) * 330, r = 0.4 + pseudo(i, 29) * 1.3;
    ctx.fillStyle = `rgba(255,255,255,${0.35 + pseudo(i, 41) * 0.6})`;
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
  ctx.fillStyle = '#fdf6d8'; ctx.beginPath(); ctx.arc(400, 80, 18, 0, Math.PI * 2); ctx.fill();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function createTextSprite(text, accent, worldHeight) {
  const c = document.createElement('canvas');
  const ctx = c.getContext('2d');
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
  const sprite = new THREE.Sprite(mat);
  sprite.renderOrder = 20;
  const font = 'bold 40px "Segoe UI Emoji", "Apple Color Emoji", sans-serif';
  ctx.font = font;
  c.width = Math.min(1200, Math.max(220, Math.ceil(ctx.measureText(text).width) + 60));
  c.height = 96;
  ctx.font = font;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  roundRect(ctx, 2, 2, c.width - 4, c.height - 4, 22);
  ctx.fillStyle = 'rgba(20,26,36,0.86)';
  ctx.fill();
  ctx.lineWidth = 5;
  ctx.strokeStyle = accent;
  ctx.stroke();
  ctx.fillStyle = '#ffffff';
  ctx.fillText(text, c.width / 2, c.height / 2 + 2, c.width - 30);
  tex.needsUpdate = true;
  const h = worldHeight || 1.1;
  sprite.scale.set(h * c.width / c.height, h, 1);
  return { sprite, tex, mat };
}

function createNameplate(name, accent) {
  const c = document.createElement('canvas');
  c.width = 384;
  c.height = 96;
  const ctx = c.getContext('2d');
  roundRect(ctx, 2, 2, 380, 92, 14);
  ctx.fillStyle = '#f7f1e6';
  ctx.fill();
  ctx.lineWidth = 6;
  ctx.strokeStyle = accent;
  ctx.stroke();
  ctx.fillStyle = '#2c3542';
  ctx.font = 'bold 40px "Segoe UI", sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(name.slice(0, 16), 192, 50, 350);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.DoubleSide });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.92, 0.23), mat);
  mesh.position.set(0.5, 0.87, 0.52);
  return mesh;
}

function createFloatingLabel() {
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 72;
  const ctx = c.getContext('2d');
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
  const sprite = new THREE.Sprite(mat);
  sprite.renderOrder = 30;
  sprite.position.y = 2.55;
  function setText(text, accent) {
    const font = 'bold 32px "Segoe UI Emoji", "Apple Color Emoji", sans-serif';
    ctx.font = font;
    const w = Math.min(1100, Math.max(200, Math.ceil(ctx.measureText(text).width) + 44));
    c.width = w;
    c.height = 72;
    ctx.font = font;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    roundRect(ctx, 2, 2, w - 4, 68, 16);
    ctx.fillStyle = 'rgba(18,24,34,0.86)';
    ctx.fill();
    ctx.lineWidth = 4;
    ctx.strokeStyle = accent;
    ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, w / 2, 37, w - 22);
    tex.needsUpdate = true;
    const h = 0.6;
    sprite.scale.set(h * w / c.height, h, 1);
    sprite.userData.base = [h * w / c.height, h];
  }
  return { sprite, setText, tex, mat };
}

function drawMonitor(ctx, type, accent, t, seed) {
  const w = ctx.canvas.width;
  const h = ctx.canvas.height;
  const label = { code: 'main.js', timeline: 'Premiere', chart: 'Analytics', chat: 'Teams', browser: 'Browser' }[type] || 'App';
  ctx.fillStyle = '#0c1119';
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = '#1a2230';
  ctx.fillRect(0, 0, w, 17);
  ['#ff6b6b', '#ffd166', '#4ecdc4'].forEach((c, i) => {
    ctx.fillStyle = c;
    ctx.beginPath();
    ctx.arc(9 + i * 11, 9, 3, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.font = '10px monospace';
  ctx.fillStyle = '#7f8ca3';
  ctx.textAlign = 'left';
  ctx.fillText(label, w - 66, 12);
  ctx.textBaseline = 'alphabetic';

  if (type === 'code') {
    const lines = [
      'const scene = new Scene();',
      'function build(room) {',
      '  const desk = new Desk();',
      '  return desk.update(t);',
      '}',
      'let agents = [A, B, C];',
      'if (busy) agents.work();',
      'export default build;'
    ];
    const off = Math.floor(t * 1.6) % lines.length;
    ctx.font = '12px monospace';
    for (let i = 0; i < 9; i++) {
      const y = 32 + i * 14;
      ctx.fillStyle = '#46536a';
      ctx.fillText(String((i + off) % 99).padStart(2, '0'), 6, y);
      ctx.fillStyle = i % 3 === 0 ? '#c792ea' : i % 3 === 1 ? '#82aaff' : '#c3e88d';
      ctx.fillText(lines[(i + off) % lines.length], 34, y);
    }
    ctx.fillStyle = '#e6e6e6';
    ctx.fillRect(34 + Math.sin(t * 6) * 0 + 90, 32 + 4 * 14 - 10, 7, 13);
  } else if (type === 'timeline') {
    ctx.fillStyle = '#131b28';
    ctx.fillRect(0, 17, w, h - 17);
    for (let x = 0; x < w; x += 26) {
      ctx.fillStyle = '#29374c';
      ctx.fillRect(x, 22, 1, h - 28);
    }
    const colors = ['#ff6b6b', '#4ecdc4', '#ffd166'];
    for (let i = 0; i < 3; i++) {
      ctx.fillStyle = colors[i] + 'aa';
      ctx.fillRect(14 + i * 4, 32 + i * 34, 70 + pseudo(i, seed) * 120, 20);
      ctx.fillStyle = colors[i] + '66';
      ctx.fillRect(110 + pseudo(i + 5, seed) * 60, 32 + i * 34, 40 + pseudo(i + 9, seed) * 70, 20);
    }
    ctx.fillStyle = '#0b0f16';
    ctx.fillRect(12, h - 26, w - 24, 16);
    for (let i = 0; i < 20; i++) {
      ctx.fillStyle = '#3d5474';
      ctx.fillRect(15 + i * 11, h - 23 + pseudo(i, seed) * 3, 7, 10);
    }
    const px = 16 + ((t * 42) % (w - 30));
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(px, 19, 2, h - 24);
  } else if (type === 'chart') {
    ctx.fillStyle = '#f3f5f8';
    ctx.fillRect(0, 17, w, h - 17);
    ctx.fillStyle = '#2c3542';
    ctx.font = 'bold 13px sans-serif';
    ctx.fillText('Sales / week', 10, 36);
    for (let i = 0; i < 7; i++) {
      const v = 0.2 + 0.65 * pseudo(i, seed) + 0.12 * Math.sin(t * 2 + i);
      const bh = Math.max(4, (h - 58) * v);
      ctx.fillStyle = i % 2 ? accent : '#4ecdc4';
      ctx.fillRect(16 + i * 33, h - 20 - bh, 22, bh);
      ctx.fillStyle = '#8a93a3';
      ctx.font = '9px sans-serif';
      ctx.fillText(['M', 'T', 'W', 'T', 'F', 'S', 'S'][i], 22 + i * 33, h - 7);
    }
  } else if (type === 'chat') {
    ctx.fillStyle = '#eef2f7';
    ctx.fillRect(0, 17, w, h - 17);
    const msgs = [['Salom team!', 0], ['Loyiha tayyor 🚀', 1], ['Tekshiraman', 0], ['Bugun ship!', 1]];
    for (let i = 0; i < msgs.length; i++) {
      const y = 30 + i * 30;
      const right = msgs[i][1] === 1;
      const bw = 90 + pseudo(i, seed) * 50;
      const bx = right ? w - bw - 12 : 12;
      ctx.fillStyle = right ? accent : '#d9e2ee';
      roundRect(ctx, bx, y, bw, 22, 10);
      ctx.fill();
      ctx.fillStyle = right ? '#ffffff' : '#2c3542';
      ctx.font = '11px sans-serif';
      ctx.fillText(msgs[i][0], bx + 9, y + 15, bw - 16);
    }
    ctx.fillStyle = pseudo(Math.floor(t * 2), seed) > 0.5 ? accent : '#a8b4c5';
    ctx.beginPath();
    ctx.arc(w - 16, h - 12, 4, 0, Math.PI * 2);
    ctx.fill();
  } else {
    ctx.fillStyle = '#eef1f6';
    ctx.fillRect(0, 17, w, h - 17);
    ctx.fillStyle = '#d6deea';
    ctx.fillRect(0, 17, w, 15);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(8, 20, 96, 10);
    ctx.fillStyle = accent;
    ctx.fillRect(116, 36, w - 128, 12);
    for (let i = 0; i < 7; i++) {
      ctx.fillStyle = '#b9c4d6';
      const bw = w - 60 - pseudo(i, seed) * 90;
      ctx.fillRect(12, 62 + i * 14, bw, 7);
    }
    ctx.fillStyle = '#8fa0b8';
    ctx.fillRect(12, 62 + 7 * 14, 70, 18);
  }
}

function drawTV(ctx, t) {
  const w = ctx.canvas.width;
  const h = ctx.canvas.height;
  const g = ctx.createLinearGradient(0, 0, 0, h);
  g.addColorStop(0, '#2b3a67');
  g.addColorStop(0.5, '#d96f78');
  g.addColorStop(1, '#f6c56b');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, w, h);
  const sy = h * 0.52 + Math.sin(t * 0.35) * 8;
  ctx.fillStyle = '#ffe6a7';
  ctx.beginPath();
  ctx.arc(w * 0.72, sy, 34, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#34446b';
  ctx.beginPath();
  ctx.moveTo(0, h);
  ctx.lineTo(0, h * 0.62);
  ctx.lineTo(w * 0.25, h * 0.38);
  ctx.lineTo(w * 0.5, h * 0.66);
  ctx.lineTo(w * 0.78, h * 0.42);
  ctx.lineTo(w, h * 0.7);
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = '#26324f';
  ctx.beginPath();
  ctx.moveTo(0, h);
  ctx.lineTo(0, h * 0.8);
  ctx.lineTo(w * 0.3, h * 0.58);
  ctx.lineTo(w * 0.62, h * 0.82);
  ctx.lineTo(w, h * 0.62);
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = 'rgba(255,255,255,0.06)';
  for (let i = 0; i < 6; i++) ctx.fillRect(0, (i * 61 + t * 9) % h, w, 2);
}

export function createOffice3D(container, data) {
  const teams = Array.isArray(data && data.teams) ? data.teams : [];
  const agentData = Array.isArray(data && data.agents) ? data.agents : [];

  const scene = new THREE.Scene();
  const skyTexture = makeSkyTexture();
  scene.background = skyTexture;
  scene.fog = new THREE.FogExp2(0xe9d8bd, 0.0055);

  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 400);
  camera.position.set(40, 35, 46);

  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  container.appendChild(renderer.domElement);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 1, 3);
  controls.enableDamping = true;
  controls.dampingFactor = 0.06;
  controls.minPolarAngle = 0.28;
  controls.maxPolarAngle = 1.28;
  controls.minDistance = 3;
  controls.maxDistance = 115;
  controls.autoRotate = false;
  controls.update();

  const hemi = new THREE.HemisphereLight(0xc4ddff, 0xc3a07a, 1.25);
  scene.add(hemi);
  const sun = new THREE.DirectionalLight(0xffe4b8, 2.1);
  sun.position.set(28, 44, 26);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.camera.left = -48;
  sun.shadow.camera.right = 48;
  sun.shadow.camera.top = 48;
  sun.shadow.camera.bottom = -48;
  sun.shadow.camera.near = 1;
  sun.shadow.camera.far = 130;
  sun.shadow.bias = -0.00035;
  sun.shadow.radius = 3;
  scene.add(sun);
  scene.add(new THREE.AmbientLight(0xffffff, 0.22));

  const mat = {
    wood: new THREE.MeshStandardMaterial({ color: '#b98b5e', roughness: 0.9 }),
    woodDark: new THREE.MeshStandardMaterial({ color: '#8a6242', roughness: 0.9 }),
    carpet: new THREE.MeshStandardMaterial({ color: '#587079', roughness: 1 }),
    carpetWarm: new THREE.MeshStandardMaterial({ color: '#9a7f70', roughness: 1 }),
    wall: new THREE.MeshStandardMaterial({ color: '#f2eadc', roughness: 0.95 }),
    glass: new THREE.MeshStandardMaterial({ color: '#bfe2f0', transparent: true, opacity: 0.16, roughness: 0.12, metalness: 0.05, depthWrite: false, side: THREE.DoubleSide }),
    metal: new THREE.MeshStandardMaterial({ color: '#6d7682', roughness: 0.5, metalness: 0.45 }),
    dark: new THREE.MeshStandardMaterial({ color: '#232a34', roughness: 0.7 }),
    screenBezel: new THREE.MeshStandardMaterial({ color: '#151a22', roughness: 0.6 }),
    white: new THREE.MeshStandardMaterial({ color: '#f6f3ec', roughness: 0.8 }),
    plantPot: new THREE.MeshStandardMaterial({ color: '#b5674a', roughness: 0.85 }),
    leaf: new THREE.MeshStandardMaterial({ color: '#4f8a5b', roughness: 0.9, flatShading: true }),
    leaf2: new THREE.MeshStandardMaterial({ color: '#6ba368', roughness: 0.9, flatShading: true }),
    eye: new THREE.MeshStandardMaterial({ color: '#1a1a1f', roughness: 0.4 }),
    lampShade: new THREE.MeshStandardMaterial({ color: '#ffd98a', emissive: '#ffb347', emissiveIntensity: 0.65, roughness: 0.6 }),
    shoe: new THREE.MeshStandardMaterial({ color: '#2e3440', roughness: 0.9 })
  };

  function box(w, h, d, material, x, y, z, cast) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
    m.position.set(x, y, z);
    m.castShadow = !!cast;
    m.receiveShadow = true;
    return m;
  }

  function wallPiece(group, x, z, w, d, accent) {
    group.add(box(w, 1.2, d, mat.wall, x, 0.6, z, true));
    group.add(box(w, 0.08, d, accent, x, 1.22, z, false));
    const glass = box(w, 2.0, d, mat.glass, x, 2.25, z, false);
    glass.receiveShadow = false;
    group.add(glass);
  }

  function addPlant(group, x, z, scale) {
    const s = scale || 1;
    const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.32 * s, 0.24 * s, 0.5 * s, 8), mat.plantPot);
    pot.position.set(x, 0.25 * s, z);
    pot.castShadow = true;
    group.add(pot);
    for (let i = 0; i < 4; i++) {
      const leaf = new THREE.Mesh(new THREE.ConeGeometry(0.28 * s, 0.9 * s, 5), i % 2 ? mat.leaf : mat.leaf2);
      leaf.position.set(x + Math.cos(i * 1.6) * 0.18 * s, 0.8 * s + (i % 2) * 0.2 * s, z + Math.sin(i * 1.6) * 0.18 * s);
      leaf.rotation.z = Math.cos(i * 2.1) * 0.35;
      leaf.rotation.x = Math.sin(i * 2.1) * 0.35;
      leaf.castShadow = true;
      group.add(leaf);
    }
  }

  const building = new THREE.Group();
  scene.add(building);

  const corridor = new THREE.Group();
  building.add(corridor);
  corridor.add(box(5, 0.1, 48, mat.carpetWarm, 0, -0.05, -6));
  corridor.add(box(2.1, 0.02, 44, new THREE.MeshStandardMaterial({ color: '#c98f6b', roughness: 1 }), 0, 0.01, -6));
  [-26, -14, -2, 10].forEach((z, i) => addPlant(corridor, i % 2 ? 1.9 : -1.9, z, 0.75));

  const rooms = [];
  const halfW = 5.75;
  const halfD = 6;
  const roomZs = [-24, -12, 0, 12];

  teams.slice(0, 8).forEach((team, index) => {
    const side = index < 4 ? 'left' : 'right';
    const cx = side === 'left' ? -8.25 : 8.25;
    const cz = roomZs[index % 4];
    const color = new THREE.Color(team.color || '#e07a5f');
    const accent = new THREE.MeshStandardMaterial({ color, roughness: 0.7 });

    const g = new THREE.Group();
    building.add(g);
    const floorMat = index % 3 === 1 ? mat.carpet : mat.wood;
    g.add(box(halfW * 2, 0.1, halfD * 2, floorMat, cx, -0.05, cz));

    const minX = cx - halfW;
    const maxX = cx + halfW;
    const minZ = cz - halfD;
    const maxZ = cz + halfD;
    const doorHalf = 1.6;

    const outerX = side === 'left' ? minX : maxX;
    wallPiece(g, outerX, cz, 0.2, halfD * 2, accent);
    wallPiece(g, cx, minZ, halfW * 2, 0.2, accent);
    wallPiece(g, cx, maxZ, halfW * 2, 0.2, accent);

    const doorX = side === 'left' ? maxX : minX;
    const segA = (minZ + (cz - doorHalf)) / 2;
    const lenA = (cz - doorHalf) - minZ;
    const segB = ((cz + doorHalf) + maxZ) / 2;
    const lenB = maxZ - (cz + doorHalf);
    wallPiece(g, doorX, segA, 0.2, lenA, accent);
    wallPiece(g, doorX, segB, 0.2, lenB, accent);

    g.add(box(1.4, 0.02, 3.2, accent, doorX + (side === 'left' ? -0.9 : 0.9), 0.02, cz));

    const label = createTextSprite(`${team.emoji || '•'} ${team.title || team.id}`, `#${color.getHexString()}`, 1.15);
    label.sprite.position.set(cx, 4.5, cz);
    g.add(label.sprite);

    rooms.push({ team, cx, cz, side, doorX, color, accent, group: g, index });
  });

  const rest = new THREE.Group();
  building.add(rest);
  rest.add(box(28, 0.1, 18, mat.woodDark, 0, -0.05, 27));
  const rug = new THREE.Mesh(new THREE.CylinderGeometry(8.5, 8.5, 0.04, 40), new THREE.MeshStandardMaterial({ color: '#c4795f', roughness: 1 }));
  rug.position.set(0, 0.01, 28);
  rug.receiveShadow = true;
  rest.add(rug);
  const rugInner = new THREE.Mesh(new THREE.CylinderGeometry(7.4, 7.4, 0.045, 40), new THREE.MeshStandardMaterial({ color: '#e0a884', roughness: 1 }));
  rugInner.position.set(0, 0.025, 28);
  rest.add(rugInner);

  const restAccent = new THREE.MeshStandardMaterial({ color: '#d9a05b', roughness: 0.7 });
  wallPiece(rest, -14, 27, 0.2, 18, restAccent);
  wallPiece(rest, 14, 27, 0.2, 18, restAccent);
  wallPiece(rest, 0, 36, 28, 0.2, restAccent);
  wallPiece(rest, -9.2, 18, 9.6, 0.2, restAccent);
  wallPiece(rest, 9.2, 18, 9.6, 0.2, restAccent);
  const restLabel = createTextSprite('☕ Dam olish xonasi', '#ffd166', 1.5);
  restLabel.sprite.position.set(0, 5.1, 27);
  rest.add(restLabel.sprite);

  const sofaSeats = [];
  const sofaRows = [20.5, 24.5, 28.5, 32.5];
  const sofaCols = [-9.5, 0, 9.5];
  sofaRows.forEach((sz, r) => {
    sofaCols.forEach((sx, c) => {
      const sg = new THREE.Group();
      sg.position.set(sx, 0, sz);
      rest.add(sg);
      const cColor = new THREE.MeshStandardMaterial({ color: SOFA_COLORS[(r + c) % SOFA_COLORS.length], roughness: 0.95 });
      sg.add(box(6, 0.45, 1.5, cColor, 0, 0.35, 0, true));
      sg.add(box(6, 0.85, 0.35, cColor, 0, 0.85, -0.6, true));
      sg.add(box(0.35, 0.6, 1.5, cColor, -2.85, 0.6, 0, true));
      sg.add(box(0.35, 0.6, 1.5, cColor, 2.85, 0.6, 0, true));
      [-1.9, 0, 1.9].forEach((off) => {
        sg.add(box(1.7, 0.14, 1.2, mat.white, off, 0.62, 0.12, false));
        sofaSeats.push(new THREE.Vector3(sx + off, 0, sz + 0.15));
      });
      if (r < 3) {
        const table = new THREE.Group();
        table.position.set(sx, 0, sz + 2.0);
        rest.add(table);
        table.add(box(1.9, 0.12, 1.0, mat.wood, 0, 0.44, 0, true));
        table.add(box(0.12, 0.44, 0.12, mat.metal, -0.7, 0.22, -0.35, false));
        table.add(box(0.12, 0.44, 0.12, mat.metal, 0.7, 0.22, 0.35, false));
        const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.09, 0.18, 10), mat.white);
        cup.position.set(0.4, 0.59, 0.05);
        table.add(cup);
      }
    });
  });

  [[-12.4, 34.4], [12.4, 34.4], [-12.4, 20.2], [12.4, 20.2]].forEach(([x, z]) => addPlant(rest, x, z, 1.15));

  [[-5.6, 31.8], [5.6, 31.8], [-3.2, 33.6], [3.2, 33.6]].forEach(([x, z], i) => {
    const bean = new THREE.Mesh(new THREE.SphereGeometry(0.85, 12, 8), new THREE.MeshStandardMaterial({ color: ['#e07a5f', '#81b29a', '#f2cc8f', '#8a6fa8'][i], roughness: 1 }));
    bean.position.set(x, 0.6, z);
    bean.scale.set(1, 0.75, 1);
    bean.castShadow = true;
    rest.add(bean);
  });

  const tvCanvas = document.createElement('canvas');
  tvCanvas.width = 512;
  tvCanvas.height = 288;
  const tvCtx = tvCanvas.getContext('2d');
  const tvTex = new THREE.CanvasTexture(tvCanvas);
  tvTex.colorSpace = THREE.SRGBColorSpace;
  const tvMat = new THREE.MeshStandardMaterial({ color: '#000000', emissive: '#ffffff', emissiveMap: tvTex, emissiveIntensity: 1.0, roughness: 1 });
  rest.add(box(8.4, 4.9, 0.28, mat.dark, 0, 3.1, 35.6, true));
  const tvScreen = new THREE.Mesh(new THREE.PlaneGeometry(7.8, 4.35), tvMat);
  tvScreen.position.set(0, 3.1, 35.43);
  tvScreen.rotation.y = Math.PI;
  rest.add(tvScreen);
  rest.add(box(1.2, 0.25, 0.6, mat.dark, 0, 0.45, 34.8, true));

  const coffee = new THREE.Group();
  coffee.position.set(11.5, 0, 34.2);
  rest.add(coffee);
  coffee.add(box(2.0, 0.9, 1.0, mat.wood, 0, 0.45, 0, true));
  coffee.add(box(0.8, 1.0, 0.6, mat.dark, 0, 1.35, -0.1, true));
  coffee.add(box(0.55, 0.25, 0.4, mat.metal, 0, 1.05, 0.28, false));
  coffee.add(box(0.3, 0.12, 0.08, mat.dark, 0, 1.52, 0.24, false));
  const coffeeCup = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.1, 0.2, 10), mat.white);
  coffeeCup.position.set(0, 0.42, 0.55);
  coffee.add(coffeeCup);

  const agents = [];
  const byId = new Map();

  function buildDesk(worldX, worldZ, agent, room) {
    const g = new THREE.Group();
    g.position.set(worldX, 0, worldZ);
    room.group.add(g);
    g.add(box(2.2, 0.12, 1.2, mat.wood, 0, 0.76, 0, true));
    [-0.95, 0.95].forEach((x) => {
      [-0.45, 0.45].forEach((z) => g.add(box(0.12, 0.72, 0.12, mat.metal, x, 0.37, z, false)));
    });

    const c = document.createElement('canvas');
    c.width = 256;
    c.height = 160;
    const ctx = c.getContext('2d');
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const screenMat = new THREE.MeshStandardMaterial({ color: '#000000', emissive: '#ffffff', emissiveMap: tex, emissiveIntensity: 1.05, roughness: 1 });
    g.add(box(0.12, 0.35, 0.12, mat.metal, 0, 0.99, -0.36, false));
    g.add(box(0.7, 0.06, 0.36, mat.metal, 0, 0.84, -0.36, false));
    g.add(box(1.34, 0.88, 0.07, mat.screenBezel, 0, 1.38, -0.4, true));
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(1.22, 0.76), screenMat);
    screen.position.set(0, 1.38, -0.36);
    g.add(screen);

    g.add(box(0.9, 0.04, 0.3, mat.dark, 0, 0.84, 0.2, false));
    const mouse = new THREE.Mesh(new THREE.SphereGeometry(0.07, 8, 6), mat.dark);
    mouse.position.set(0.55, 0.85, 0.2);
    g.add(mouse);
    g.add(createNameplate(agent.name || agent.id, `#${room.color.getHexString()}`));

    const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.05, 10), mat.metal);
    lampBase.position.set(-0.82, 0.85, -0.35);
    g.add(lampBase);
    g.add(box(0.05, 0.5, 0.05, mat.metal, -0.82, 1.1, -0.35, false));
    const shade = new THREE.Mesh(new THREE.ConeGeometry(0.24, 0.26, 10, 1, true), mat.lampShade);
    shade.position.set(-0.82, 1.36, -0.33);
    shade.rotation.x = Math.PI;
    g.add(shade);

    g.add(box(0.62, 0.12, 0.6, mat.dark, 0, 0.5, 1.15, true));
    g.add(box(0.62, 0.75, 0.12, mat.dark, 0, 0.9, 1.44, true));
    g.add(box(0.08, 0.45, 0.08, mat.metal, 0, 0.26, 1.15, false));
    const chairBase = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.06, 10), mat.dark);
    chairBase.position.set(0, 0.06, 1.15);
    g.add(chairBase);

    return {
      canvas: c,
      ctx,
      tex,
      type: TEAM_SCREEN[room.team.id] || 'browser',
      seed: hashStr(agent.id || String(agents.length)),
      seat: new THREE.Vector3(worldX, 0, worldZ + 1.15)
    };
  }

  /* ===== Jonli odamchalar: bo'g'imli skelet (son, tizza, yelka, tirsak, bo'yin), yuz, soch turmagi, kiyim ===== */
  const G = {
    cap: (r, l) => new THREE.CapsuleGeometry(r, l, 6, 14),
    sph: (r, ws = 18, hs = 14) => new THREE.SphereGeometry(r, ws, hs),
  };
  const geo = {
    thigh: G.cap(0.098, 0.3), shin: G.cap(0.082, 0.28), upper: G.cap(0.072, 0.17), fore: G.cap(0.062, 0.16),
    hand: G.sph(0.062, 12, 10), shoe: new THREE.BoxGeometry(0.16, 0.1, 0.3), shoulder: G.sph(0.1, 14, 10),
    chest: new THREE.CylinderGeometry(0.25, 0.2, 0.56, 18, 1), hips: new THREE.CylinderGeometry(0.2, 0.215, 0.24, 18, 1),
    neck: new THREE.CylinderGeometry(0.058, 0.065, 0.14, 12), head: G.sph(0.2, 24, 18),
    eyeW: G.sph(0.042, 12, 10), iris: G.sph(0.027, 10, 8), glint: G.sph(0.008, 6, 4), nose: G.sph(0.03, 10, 8),
    ear: G.sph(0.045, 10, 8), brow: new THREE.BoxGeometry(0.075, 0.014, 0.02),
    mouth: new THREE.TorusGeometry(0.045, 0.011, 6, 16, Math.PI), collar: new THREE.TorusGeometry(0.105, 0.028, 8, 20),
    curl: G.sph(0.07, 10, 8), cup: new THREE.CylinderGeometry(0.055, 0.045, 0.11, 14), phone: new THREE.BoxGeometry(0.11, 0.2, 0.018),
    book: new THREE.BoxGeometry(0.3, 0.2, 0.04), tie: new THREE.BoxGeometry(0.05, 0.3, 0.02),
    lens: new THREE.TorusGeometry(0.045, 0.008, 6, 16), band: new THREE.TorusGeometry(0.215, 0.014, 6, 24, Math.PI),
    cupE: new THREE.SphereGeometry(0.05, 10, 8),
  };
  const matCache = new Map();
  function M(color, opts = {}) {
    const key = color + JSON.stringify(opts);
    if (!matCache.has(key)) matCache.set(key, new THREE.MeshStandardMaterial({ color, roughness: 0.78, ...opts }));
    return matCache.get(key);
  }
  const PANTS3 = ['#2d3a55', '#3b3f46', '#4a3b2e', '#26323f', '#5a5f6b', '#2f3b33'];
  const TOPS = ['shirt', 'shirt', 'sweater', 'hoodie', 'polo'];
  function mesh(g, m, parent, x = 0, y = 0, z = 0, shadow = false) {
    const o = new THREE.Mesh(g, m);
    o.position.set(x, y, z);
    if (shadow) o.castShadow = true;
    parent.add(o);
    return o;
  }

  function buildPerson(agent, room) {
    const root = new THREE.Group();
    const person = new THREE.Group();
    root.add(person);
    scene.add(root);
    const seed = hashStr(agent.id || agent.name || 'a');
    const female = agent.look === 'f';
    const skinHex = SKIN_TONES[seed % SKIN_TONES.length];
    const skin = M(skinHex, { roughness: 0.6 });
    const hairM = M(HAIR_TONES[(seed >>> 3) % HAIR_TONES.length], { roughness: 0.55 });
    const teamHex = `#${room.color.getHexString()}`;
    const top = TOPS[(seed >>> 5) % TOPS.length];
    const formal = room.team.id === 'boss' || room.team.id === 'finance';
    const shirtM = M(formal ? '#f4f6fa' : teamHex, { roughness: top === 'sweater' ? 0.95 : 0.7 });
    const jacketM = M(formal ? (room.team.id === 'boss' ? '#2b2f3a' : '#3b3f4c') : teamHex);
    const sleeveM = formal ? jacketM : shirtM;
    const pantsM = M(PANTS3[(seed >>> 7) % PANTS3.length], { roughness: 0.85 });
    const shoeM = M((seed >>> 9) % 3 ? '#2b2b30' : '#6b4a32', { roughness: 0.5 });

    // tos va oyoqlar
    const pelvis = new THREE.Group(); pelvis.position.y = 0.92; person.add(pelvis);
    mesh(geo.hips, pantsM, pelvis, 0, 0, 0, true).scale.z = 0.78;
    function leg(sign) {
      const hip = new THREE.Group(); hip.position.set(sign * 0.105, -0.06, 0); pelvis.add(hip);
      mesh(geo.thigh, pantsM, hip, 0, -0.21, 0, true);
      const knee = new THREE.Group(); knee.position.y = -0.43; hip.add(knee);
      mesh(geo.shin, pantsM, knee, 0, -0.19, 0);
      const ankle = new THREE.Group(); ankle.position.y = -0.4; knee.add(ankle);
      const shoe = mesh(geo.shoe, shoeM, ankle, 0, -0.02, 0.06, true);
      shoe.geometry = geo.shoe;
      return { hip, knee };
    }
    const legL = leg(-1), legR = leg(1);

    // tana
    const spine = new THREE.Group(); spine.position.y = 0.1; pelvis.add(spine);
    const chest = mesh(geo.chest, formal ? jacketM : shirtM, spine, 0, 0.29, 0, true); chest.scale.z = 0.7;
    if (formal) {  // ko'ylak + galstuk
      const v = mesh(new THREE.PlaneGeometry(0.12, 0.26), shirtM, spine, 0, 0.42, 0.155); v.rotation.x = -0.1;
      mesh(geo.tie, M(shade3(teamHex, 0.75)), spine, 0, 0.36, 0.165);
    } else if (top === 'hoodie') {
      const hood = mesh(geo.collar, shirtM, spine, 0, 0.56, -0.05); hood.scale.set(1.5, 1.5, 2.2); hood.rotation.x = Math.PI / 2;
      mesh(new THREE.BoxGeometry(0.16, 0.08, 0.02), M(shade3(teamHex, 0.8)), spine, 0, 0.16, 0.155);
    } else {
      const col = mesh(geo.collar, top === 'polo' ? M(shade3(teamHex, 0.8)) : M('#ffffff'), spine, 0, 0.565, 0.0);
      col.rotation.x = Math.PI / 2; col.scale.set(1, 1, 0.6);
    }
    mesh(geo.shoulder, sleeveM, spine, -0.24, 0.5, 0, true); mesh(geo.shoulder, sleeveM, spine, 0.24, 0.5, 0, true);
    mesh(geo.neck, skin, spine, 0, 0.63, 0);

    // qo'llar
    function arm(sign) {
      const sh = new THREE.Group(); sh.position.set(sign * 0.29, 0.5, 0); spine.add(sh);
      mesh(geo.upper, sleeveM, sh, 0, -0.14, 0, true);
      const elbow = new THREE.Group(); elbow.position.y = -0.29; sh.add(elbow);
      mesh(geo.fore, (seed >>> 11) % 3 === 0 && !formal ? skin : sleeveM, elbow, 0, -0.12, 0);
      const wrist = new THREE.Group(); wrist.position.y = -0.25; elbow.add(wrist);
      const hand = mesh(geo.hand, skin, wrist, 0, -0.03, 0); hand.scale.set(0.85, 1.15, 0.7);
      return { sh, elbow, wrist };
    }
    const armL = arm(-1), armR = arm(1);

    // bosh va yuz
    const neckPivot = new THREE.Group(); neckPivot.position.y = 0.68; spine.add(neckPivot);
    const headGroup = new THREE.Group(); headGroup.position.y = 0.17; neckPivot.add(headGroup);
    const headM = mesh(geo.head, skin, headGroup, 0, 0, 0, true); headM.scale.set(0.95, 1.06, 0.97);
    mesh(geo.ear, skin, headGroup, -0.19, -0.01, 0).scale.set(0.5, 1, 0.8);
    mesh(geo.ear, skin, headGroup, 0.19, -0.01, 0).scale.set(0.5, 1, 0.8);
    const eyes = new THREE.Group(); eyes.position.set(0, 0.01, 0.168); headGroup.add(eyes);
    const irisM = M(['#3b2a1d', '#2a4a6b', '#2f5a3a', '#1d1d22'][(seed >>> 13) % 4], { roughness: 0.25 });
    const pupils = [];
    for (const x of [-0.07, 0.07]) {
      const e = new THREE.Group(); e.position.x = x; eyes.add(e);
      mesh(geo.eyeW, M('#fbfbf8', { roughness: 0.3 }), e).scale.set(1, 1.05, 0.55);
      const ir = mesh(geo.iris, irisM, e, 0, 0, 0.018); ir.scale.z = 0.5;
      mesh(geo.glint, M('#ffffff', { emissive: '#ffffff', emissiveIntensity: 0.6 }), ir, 0.009, 0.01, 0.02);
      pupils.push(ir);
    }
    const browM = M(shade3(HAIR_TONES[(seed >>> 3) % HAIR_TONES.length], 0.9));
    const brows = [-0.07, 0.07].map((x) => { const b = mesh(geo.brow, browM, headGroup, x, 0.075, 0.178); b.rotation.z = x > 0 ? -0.12 : 0.12; return b; });
    mesh(geo.nose, M(shade3(skinHex, 0.94), { roughness: 0.6 }), headGroup, 0, -0.035, 0.195).scale.set(0.8, 1, 0.9);
    const mouth = mesh(geo.mouth, M('#a5523f'), headGroup, 0, -0.085, 0.17); mouth.rotation.z = Math.PI; mouth.scale.set(1, 0.6, 1);
    if (female) {
      for (const x of [-0.11, 0.11]) mesh(geo.ear, M('#f29a8a', { transparent: true, opacity: 0.35 }), headGroup, x, -0.05, 0.15).scale.set(0.7, 0.4, 0.3);
    }
    // soch turmagi
    const style = female ? ['long', 'bun', 'bob', 'long'][(seed >>> 15) % 4] : ['short', 'side', 'curly', 'buzz'][(seed >>> 15) % 4];
    const capTheta = style === 'buzz' ? 0.42 : style === 'bob' ? 0.62 : 0.5;
    const cap = mesh(new THREE.SphereGeometry(0.212, 24, 16, 0, Math.PI * 2, 0, Math.PI * capTheta), hairM, headGroup, 0, 0.012, -0.008);
    cap.scale.set(0.98, 1.08, 1.02); cap.rotation.x = -0.18;
    if (style === 'side') { const f = mesh(new THREE.BoxGeometry(0.26, 0.06, 0.08), hairM, headGroup, 0.03, 0.15, 0.13); f.rotation.set(-0.5, 0, -0.2); }
    if (style === 'curly') for (let i = 0; i < 9; i++) { const an = (i / 9) * Math.PI * 2; mesh(geo.curl, hairM, headGroup, Math.cos(an) * 0.15, 0.14 + Math.sin(i) * 0.02, Math.sin(an) * 0.13); }
    if (style === 'bun') mesh(geo.curl, hairM, headGroup, 0, 0.17, -0.15).scale.setScalar(1.35);
    if (style === 'long' || style === 'bob') {
      const back = mesh(G.cap(0.17, style === 'long' ? 0.28 : 0.08), hairM, headGroup, 0, style === 'long' ? -0.13 : -0.04, -0.07);
      back.scale.set(1.12, 1, 0.75);
      for (const x of [-0.17, 0.17]) mesh(G.cap(0.045, style === 'long' ? 0.26 : 0.1), hairM, headGroup, x, style === 'long' ? -0.1 : -0.02, 0.06);
    }
    if ((seed >>> 17) % 4 === 0) {  // ko'zoynak
      const gm = M('#1d1d22', { roughness: 0.3, metalness: 0.4 });
      for (const x of [-0.07, 0.07]) mesh(geo.lens, gm, eyes, x, 0, 0.03);
      mesh(new THREE.BoxGeometry(0.05, 0.008, 0.008), gm, eyes, 0, 0.005, 0.03);
    }
    let headset = null;
    if (agent.id === 'telefon') {
      headset = new THREE.Group(); headGroup.add(headset);
      const hm = M('#1d1d22', { roughness: 0.4 });
      const b = mesh(geo.band, hm, headset, 0, 0.02, 0); b.rotation.y = Math.PI / 2;
      mesh(geo.ear, hm, headset, -0.2, -0.01, 0).scale.set(0.6, 1.2, 1.1);
      mesh(geo.ear, hm, headset, 0.2, -0.01, 0).scale.set(0.6, 1.2, 1.1);
      const mic = mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.16, 6), hm, headset, -0.14, -0.1, 0.1); mic.rotation.set(0.6, 0, 0.9);
    }
    // qo'ldagi buyumlar
    const cup = new THREE.Group(); armR.wrist.add(cup); cup.position.set(0.02, -0.09, 0.05);
    mesh(geo.cup, M('#f4f1ea', { roughness: 0.4 }), cup);
    mesh(new THREE.CylinderGeometry(0.048, 0.048, 0.005, 14), M('#5a3416'), cup, 0, 0.05, 0);
    const phoneScreenM = new THREE.MeshStandardMaterial({ color: '#0a0a0a', emissive: '#5fb8ff', emissiveIntensity: 0.9 });
    const phone = new THREE.Group(); armR.wrist.add(phone); phone.position.set(-0.05, -0.08, 0.05);
    mesh(geo.phone, M('#16181d', { roughness: 0.3 }), phone);
    mesh(new THREE.PlaneGeometry(0.095, 0.18), phoneScreenM, phone, 0, 0, 0.0095);
    const book = new THREE.Group(); spine.add(book); book.position.set(0, 0.22, 0.4);
    mesh(geo.book, M('#b8322a'), book); mesh(new THREE.BoxGeometry(0.28, 0.18, 0.042), M('#f6efdc'), book, 0, 0, 0.002);
    cup.visible = phone.visible = book.visible = false;

    const label = createFloatingLabel();
    root.add(label.sprite);
    return {
      root, person, pelvis, spine, neckPivot, headGroup, eyes, pupils, brows, mouth, headset, cup, phone, book,
      legL, legR, armL, armR, label, seed, phoneScreenM,
      pose: null, blinkAt: 2 + (seed % 50) / 10, style,
    };
  }
  function shade3(hex, k) {
    const c = new THREE.Color(hex); c.multiplyScalar(k); return `#${c.getHexString()}`;
  }

  agentData.slice(0, 64).forEach((dataAgent, i) => {
    const room = rooms.find((r) => r.team.id === dataAgent.team) || rooms[i % Math.max(1, rooms.length)];
    if (!room) return;
    const seat = sofaSeats[i % sofaSeats.length];
    const parts = buildPerson(dataAgent, room);
    parts.root.position.copy(seat);

    const withinRoom = room.team.agents ? room.team.agents.indexOf(dataAgent.id) : -1;
    // 6 tagacha — 2 ustun; ko'proq bo'lsa 3 ustun × 3 qator (9 tagacha stol)
    const roomSize = room.team.agents ? room.team.agents.length : 6;
    const cols = roomSize > 6 ? 3 : 2;
    const slot = (withinRoom >= 0 ? withinRoom : i) % (cols * 3);
    const col = slot % cols;
    const row = Math.floor(slot / cols) % 3;
    const dx = room.cx + (cols === 3 ? (col - 1) * 3.6 : (col ? 2.8 : -2.8));
    const dz = room.cz + (row - 1) * 3.6;
    const screen = buildDesk(dx, dz, dataAgent, room);

    const aisleX = seat.x < -1 ? -4.75 : 4.75;
    const standZ = seat.z + 0.9;
    const crossZ = seat.z + 2.0;
    const toDesk = [
      new THREE.Vector3(seat.x, 0, standZ),
      new THREE.Vector3(aisleX, 0, crossZ),
      new THREE.Vector3(aisleX, 0, 19.2),
      new THREE.Vector3(0, 0, 19.2),
      new THREE.Vector3(0, 0, 16.4),
      new THREE.Vector3(0, 0, room.cz),
      new THREE.Vector3(room.doorX, 0, room.cz),
      new THREE.Vector3(screen.seat.x, 0, screen.seat.z + 0.9),
      new THREE.Vector3(screen.seat.x, 0, screen.seat.z)
    ];
    const toSofa = [
      new THREE.Vector3(screen.seat.x, 0, screen.seat.z + 0.9),
      new THREE.Vector3(room.doorX, 0, room.cz),
      new THREE.Vector3(0, 0, room.cz),
      new THREE.Vector3(0, 0, 16.4),
      new THREE.Vector3(0, 0, 19.2),
      new THREE.Vector3(aisleX, 0, 19.2),
      new THREE.Vector3(aisleX, 0, crossZ),
      new THREE.Vector3(seat.x, 0, standZ),
      new THREE.Vector3(seat.x, 0, seat.z)
    ];

    const a = {
      data: dataAgent,
      id: dataAgent.id,
      name: dataAgent.name || dataAgent.id,
      task: dataAgent.task || '...',
      status: dataAgent.status === 'rest' ? 'rest' : 'work',
      look: dataAgent.look,
      room, seat: seat.clone(), screen, parts,
      paths: { toDesk, toSofa },
      path: null, wpIndex: 0, dest: null,
      state: 'SOFA', deskTimer: 0, phase: 0,
      sitting: true
    };
    agents.push(a);
    byId.set(a.id, a);
    refreshLabel(a);
  });

  function refreshLabel(a) {
    const text = a.status === 'work' ? `💻 ${a.name}: ${a.task}` : `☕ ${a.name}: dam olish`;
    a.parts.label.setText(text, `#${a.room.color.getHexString()}`);
  }

  function startWalk(a, path, dest) {
    a.path = path;
    a.dest = dest;
    let best = 0;
    let bestD = Infinity;
    for (let i = 0; i < path.length; i++) {
      const d = a.parts.root.position.distanceToSquared(path[i]);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    }
    a.wpIndex = Math.min(best + 1, path.length - 1);
    a.state = 'WALK';
    a.sitting = false;
  }

  function evaluate(a) {
    const wantDesk = a.status === 'work';
    if (a.state === 'WALK') {
      if ((a.dest === 'DESK') !== wantDesk) {
        startWalk(a, wantDesk ? a.paths.toDesk : a.paths.toSofa, wantDesk ? 'DESK' : 'SOFA');
      }
      return;
    }
    if (a.state === 'SOFA' && wantDesk) startWalk(a, a.paths.toDesk, 'DESK');
    if (a.state === 'DESK' && !wantDesk && a.deskTimer >= 3) startWalk(a, a.paths.toSofa, 'SOFA');
  }

  function moveAlong(a, dt) {
    const target = a.path[a.wpIndex];
    const p = a.parts.root.position;
    const dx = target.x - p.x;
    const dz = target.z - p.z;
    const dist = Math.hypot(dx, dz);
    if (dist < 0.09) {
      a.wpIndex++;
      if (a.wpIndex >= a.path.length) {
        a.state = a.dest;
        a.deskTimer = 0;
        a.sitting = true;
        a.parts.root.rotation.y = a.dest === 'DESK' ? Math.PI : 0;
      }
      return;
    }
    const step = Math.min(1.2 * dt, dist);
    p.x += (dx / dist) * step;
    p.z += (dz / dist) * step;
    const want = Math.atan2(dx, dz);
    let diff = want - a.parts.root.rotation.y;
    while (diff > Math.PI) diff -= Math.PI * 2;
    while (diff < -Math.PI) diff += Math.PI * 2;
    a.parts.root.rotation.y += diff * Math.min(1, dt * 9);
    a.phase += dt * 8;
  }

  /* ===== Animatsiya: holatlar orasida silliq o'tish (pozalar aralashtiriladi) ===== */
  const JOINTS = ['py', 'pz', 'prx', 'pry', 'sx', 'sy', 'sz', 'hx', 'hy', 'hz', 'tL', 'tR', 'kL', 'kR',
                  'aLx', 'aRx', 'aLz', 'aRz', 'eL', 'eR', 'wL', 'wR'];
  function basePose() {
    return { py: 0.92, pz: 0, prx: 0, pry: 0, sx: 0, sy: 0, sz: 0, hx: 0, hy: 0, hz: 0, tL: 0, tR: 0, kL: 0, kR: 0,
             aLx: 0.05, aRx: 0.05, aLz: 0.08, aRz: -0.08, eL: -0.12, eR: -0.12, wL: 0, wR: 0 };
  }
  const restActs = ['coffee', 'phone', 'talk', 'tv', 'read', 'coffee', 'phone', 'tv'];
  function restActivity(a, t) {
    const s = a.parts.seed;
    if (a.restSince && t - a.restSince > 240 && s % 4 === 0) return 'sleep';
    return restActs[(s + Math.floor(t / 35 + (s % 97) / 97)) % restActs.length];
  }
  function deskActivity(a, t) {
    const s = a.parts.seed, c = (t + (s % 60)) % 60;
    if (c < 3) return 'stretch';
    if (c > 30 && c < 34) return 'think';
    if (c > 45 && c < 47.5) return 'glance';
    return 'type';
  }
  function targetPose(a, t) {
    const p = basePose(), s = a.parts.seed;
    const breathe = Math.sin(t * 1.6 + s) * 0.012;
    a.parts.cup.visible = a.parts.phone.visible = a.parts.book.visible = false;
    a.talking = false; a.restAct = '';
    if (a.state === 'WALK') {
      const ph = a.phase, sw = Math.sin(ph);
      p.py = 0.92 + Math.abs(Math.cos(ph)) * 0.035 - 0.015;
      p.pry = -sw * 0.07; p.sy = sw * 0.11; p.sx = 0.05; p.hy = -sw * 0.05;
      p.tL = -sw * 0.5; p.tR = sw * 0.5;
      p.kL = Math.max(0, Math.sin(ph + 1.6)) * 0.85 + 0.05; p.kR = Math.max(0, -Math.sin(ph + 1.6)) * 0.85 + 0.05;
      p.aLx = sw * 0.42; p.aRx = -sw * 0.42; p.eL = -0.3 - Math.max(0, sw) * 0.25; p.eR = -0.3 - Math.max(0, -sw) * 0.25;
      return p;
    }
    if (a.state === 'DESK') {
      p.py = 0.67; p.pz = -0.05; p.tL = p.tR = -1.5; p.kL = p.kR = 1.5; p.sx = 0.13 + breathe;
      const act = deskActivity(a, t);
      if (act === 'stretch') {
        p.sx = -0.15; p.aLx = p.aRx = -2.9; p.aLz = 0.25; p.aRz = -0.25; p.eL = p.eR = -0.2; p.hx = -0.25;
      } else if (act === 'think') {
        p.aLx = -0.75; p.eL = -1.2; p.aRx = -1.25; p.aRz = 0.2; p.eR = -2.25; p.wR = 0.3; p.hz = 0.12; p.hx = 0.05;
        p.hy = Math.sin(t * 0.7) * 0.15;
      } else {
        const k1 = Math.sin(t * 15 + s) * 0.07, k2 = Math.sin(t * 13 + s + 1.4) * 0.07;
        p.aLx = -0.72; p.aRx = -0.72; p.aLz = 0.18; p.aRz = -0.18; p.eL = -0.95 + k1; p.eR = -0.95 + k2;
        p.wL = 0.25; p.wR = 0.25;
        p.hx = 0.12 + Math.sin(t * 0.8 + s) * 0.03;
        p.hy = act === 'glance' ? 0.55 : Math.sin(t * 0.37 + s) * 0.08;
      }
      if (a.id === 'telefon') { a.talking = true; p.hz = Math.sin(t * 0.9) * 0.05; }
      return p;
    }
    // divanda
    p.py = 0.78; p.pz = 0.05; p.tL = p.tR = -1.45; p.kL = p.kR = 1.4; p.sx = -0.17 + breathe;
    p.aLx = -0.45; p.aRx = -0.45; p.aLz = 0.12; p.aRz = -0.12; p.eL = -0.65; p.eR = -0.65;
    const act = restActivity(a, t);
    a.restAct = act;
    if (act === 'coffee') {
      a.parts.cup.visible = true;
      const sip = ((t + s % 9) % 9) < 2.2;
      if (sip) { p.aRx = -1.15; p.aRz = 0.35; p.eR = -2.1; p.hx = -0.1; }
      else { p.aRx = -0.6; p.eR = -1.0; }
    } else if (act === 'phone') {
      a.parts.phone.visible = true;
      p.aLx = p.aRx = -0.7; p.aLz = 0.42; p.aRz = -0.32; p.eL = p.eR = -1.45; p.hx = 0.42; p.hy = 0.05;
      p.wR = 0.4;
      a.parts.phoneScreenM.emissive.setHSL(((t * 0.05 + s % 10 / 10) % 1), 0.6, 0.55);
    } else if (act === 'read') {
      a.parts.book.visible = true;
      p.aLx = p.aRx = -0.85; p.aLz = 0.35; p.aRz = -0.35; p.eL = p.eR = -1.2; p.hx = 0.32;
    } else if (act === 'talk') {
      a.talking = true;
      const dir = (s % 2) ? 1 : -1;
      p.hy = dir * 0.6 + Math.sin(t * 0.8) * 0.1; p.sy = dir * 0.15; p.hx = Math.sin(t * 3.1) * 0.05;
      p.aRx = -0.9 + Math.sin(t * 2.4 + s) * 0.25; p.aRz = -0.25; p.eR = -1.3 + Math.sin(t * 3.3) * 0.3;
    } else if (act === 'tv') {
      p.hx = -0.08; p.hy = Math.sin(t * 0.2 + s) * 0.12;
      const laugh = ((t + s % 13) % 13) < 1.2;
      if (laugh) { p.sx = -0.1 + Math.abs(Math.sin(t * 14)) * 0.05; p.hx = -0.2; a.talking = true; }
    } else if (act === 'sleep') {
      p.sx = -0.24 + Math.sin(t * 0.9 + s) * 0.015; p.hz = 0.38; p.hx = 0.22; p.aLx = p.aRx = -0.3; p.eL = p.eR = -0.4;
    }
    return p;
  }
  function applyPose(a, dt, t) {
    const P = a.parts;
    const tgt = targetPose(a, t);
    if (!P.pose) P.pose = tgt;
    const k = 1 - Math.exp(-dt * (a.state === 'WALK' ? 14 : 5));
    for (const j of JOINTS) P.pose[j] += (tgt[j] - P.pose[j]) * k;
    const p = P.pose;
    P.pelvis.position.y = p.py; P.pelvis.position.z = p.pz;
    P.pelvis.rotation.set(p.prx, p.pry, 0);
    P.spine.rotation.set(p.sx, p.sy, p.sz);
    P.neckPivot.rotation.set(p.hx, p.hy, p.hz);
    P.legL.hip.rotation.x = p.tL; P.legR.hip.rotation.x = p.tR;
    P.legL.knee.rotation.x = p.kL; P.legR.knee.rotation.x = p.kR;
    P.armL.sh.rotation.set(p.aLx, 0, p.aLz); P.armR.sh.rotation.set(p.aRx, 0, p.aRz);
    P.armL.elbow.rotation.x = p.eL; P.armR.elbow.rotation.x = p.eR;
    P.armL.wrist.rotation.x = p.wL; P.armR.wrist.rotation.x = p.wR;
    // ko'z qirpish, qarash, gapirish
    const sleeping = a.state === 'SOFA' && a.restAct === 'sleep';
    if (t > P.blinkAt) P.blinkAt = t + 2.5 + ((P.seed + Math.floor(t)) % 40) / 10;
    const blinking = sleeping || (P.blinkAt - t) < 0.12;
    P.eyes.scale.y += ((blinking ? 0.08 : 1) - P.eyes.scale.y) * Math.min(1, dt * 30);
    const look = Math.sin(t * 0.6 + P.seed) * 0.006;
    for (const ir of P.pupils) ir.position.x = look;
    P.mouth.scale.y = a.talking ? 0.6 + Math.abs(Math.sin(t * 11 + P.seed)) * 1.4 : (sleeping ? 0.3 : 0.6);
    P.brows.forEach((b, i) => { b.position.y = 0.075 + (a.talking ? Math.abs(Math.sin(t * 5)) * 0.008 : 0); });
  }
  function animateParts(a, dt, t) {
    if (a.state === 'SOFA') { if (!a.restSince) a.restSince = t; } else a.restSince = 0;
    if (a.human) humanTick(a, dt, t); else applyPose(a, dt, t);
    const lab = a.parts.label.sprite;
    lab.visible = a.status === 'work' || a.state === 'WALK';
    lab.position.y = a.state === 'WALK' ? 2.55 : 2.25;
    const b = lab.userData.base;
    if (b) {  // yaqinlashganda yozuv ekranni to'sib qo'ymasin
      const f = Math.min(1, Math.max(0.28, camera.position.distanceTo(a.parts.root.position) / 22));
      lab.scale.set(b[0] * f, b[1] * f, 1);
    }
  }

  agents.forEach((a) => evaluate(a));

  /* ===== Haqiqiy odamlar: Quaternius CC0 modellari (yuz, ko'z, soch) + tayyor animatsiyalar (yurish, o'tirish) =====
     Modellar ichki kiyimda keladi — kiyimni shader'da "kiydiramiz": tananing dam holatidagi koordinatasiga qarab
     ko'ylak, shim, poyabzal, galstuk bo'yaladi. Yuklanmasa (internet/xato) — oddiy odamchalar qoladi. */
  const HUMAN_SCALE = 1.14;
  const HAIR_HEX = ['#2a1d16', '#3b2618', '#14110f', '#5a3a22', '#7a5230', '#1f1a1a', '#8a6a48'];
  const CLOTH_GLSL = `
    float clothK = 0.0;
    {
      vec3 rp = vRest; float y = rp.y / uHs; float ax = abs(rp.x) / uXs; vec3 cc = uShirt; float k = 0.0;
      if (y < 0.10) { k = 1.0; cc = uShoe; }
      else if (y < 1.0 && ax < 0.30) { k = 1.0; cc = uPants; if (y > 0.965) cc = uBelt; }
      else if (y < 1.49 && ax < 0.215) {
        k = 1.0; cc = uShirt;
        if (rp.z > 0.02 && y > 1.36 && ax < (y - 1.36) * 0.75) k = 0.0;           // V-yoqa
        if (uFormal > 0.5 && rp.z > 0.03) {                                      // kostyum: oq ko'ylak + galstuk
          if (ax < (y - 1.0) * 0.22) cc = vec3(0.93, 0.94, 0.96);
          if (ax < 0.022 && y > 1.06 && y < 1.40) cc = uTie;
        }
      }
      else if (y > 1.22 && y < 1.66 && ax >= 0.17 && ax < uSleeve) { k = 1.0; cc = uShirt; }
      if (k > 0.5) {
        float lum = dot(diffuseColor.rgb, vec3(0.299, 0.587, 0.114));
        float fold = 0.97 + 0.03 * sin(rp.y * 60.0 + rp.x * 25.0);
        diffuseColor.rgb = cc * (0.78 + 0.42 * lum) * fold;
        clothK = 1.0;
      }
    }
  `;
  function clothMaterial(base, opts) {
    const m = base.clone();
    if (opts.map) m.map = opts.map;
    m.normalScale = new THREE.Vector2(0.75, 0.75);
    const U = {
      uShirt: { value: new THREE.Color(opts.shirt) }, uPants: { value: new THREE.Color(opts.pants) },
      uShoe: { value: new THREE.Color(opts.shoe) }, uBelt: { value: new THREE.Color('#1c1c20') },
      uTie: { value: new THREE.Color(opts.tie) }, uFormal: { value: opts.formal ? 1 : 0 },
      uSleeve: { value: opts.sleeve }, uHs: { value: opts.hs }, uXs: { value: opts.xs },
    };
    m.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, U);
      sh.vertexShader = sh.vertexShader
        .replace('#include <common>', '#include <common>\nvarying vec3 vRest;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvRest = position;');
      sh.fragmentShader = sh.fragmentShader
        .replace('#include <common>', '#include <common>\nvarying vec3 vRest; uniform vec3 uShirt, uPants, uShoe, uBelt, uTie;\nuniform float uFormal, uSleeve, uHs, uXs;')
        .replace('#include <map_fragment>', '#include <map_fragment>\n' + CLOTH_GLSL)
        .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = normalize(mix(normal, nonPerturbedNormal, clothK * 0.8));')
        .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.92, clothK);');
    };
    m.customProgramCacheKey = () => 'jarvis-cloth';
    return m;
  }
  function bindSkinned(srcScene, bones, parent, color) {
    srcScene.traverse((o) => {
      if (!o.isSkinnedMesh) return;
      const mat = o.material.clone();
      if (color) mat.color.set(color);
      const m = new THREE.SkinnedMesh(o.geometry, mat);
      const list = o.skeleton.bones.map((b) => bones[b.name] || bones.Head);
      m.bind(new THREE.Skeleton(list, o.skeleton.boneInverses), o.bindMatrix);
      m.frustumCulled = false;
      parent.add(m);
    });
  }
  let humanLib = null;
  async function loadHumans(base) {
    const [{ GLTFLoader }, SkeletonUtils] = await Promise.all([
      import('three/addons/loaders/GLTFLoader.js'), import('three/addons/utils/SkeletonUtils.js')]);
    const loader = new GLTFLoader();
    const L = (f) => loader.loadAsync(base + f);
    const [male, female, anims, hLong, hBuns, hParted, hBuzz, hBuzzF, beard] = await Promise.all([
      L('male.gltf'), L('female.gltf'), L('anims.glb'), L('hair_long.gltf'), L('hair_buns.gltf'), L('hair_parted.gltf'),
      L('hair_buzzed.gltf'), L('hair_buzzed_f.gltf'), L('beard.gltf')]);
    const tl = new THREE.TextureLoader();
    const tex = async (f) => { const t = await tl.loadAsync(base + f); t.flipY = false; t.colorSpace = THREE.SRGBColorSpace; return t; };
    const [mLight, fLight] = await Promise.all([tex('m_light.jpg'), tex('f_light.jpg')]);
    const clips = {};
    for (const c of anims.animations) clips[c.name] = c;
    humanLib = { SkeletonUtils, male, female, clips, mLight, fLight,
                 hair: { long: hLong, buns: hBuns, parted: hParted, buzz: hBuzz, buzzf: hBuzzF, beard } };
    for (const a of agents) makeHuman(a);
  }
  // kiyim rangi teri rangiga o'xshab qolmasin: to'q va to'yingan qilamiz
  function clothColor(tc, s) {
    const hsl = {}; tc.getHSL(hsl);
    const warm = hsl.h < 0.13 || hsl.h > 0.95;
    const l = (warm ? 0.3 : 0.36) + ((s >>> 4) % 3) * 0.05;
    return new THREE.Color().setHSL(hsl.h, Math.max(0.6, hsl.s), l);
  }
  function makeHuman(a) {
    const lib = humanLib, female = a.look === 'f', s = a.parts.seed;
    const model = lib.SkeletonUtils.clone((female ? lib.female : lib.male).scene);
    model.scale.setScalar(HUMAN_SCALE);
    const bones = {};
    let body = null;
    model.traverse((o) => {
      if (o.isBone) bones[o.name] = o;
      if (o.isSkinnedMesh) {
        o.frustumCulled = false;
        if (/superhero/i.test(o.name) || o.geometry.attributes.position.count > 5000) body = o;
      }
    });
    if (!body) return;
    const team = a.room.team.id, formal = team === 'boss' || team === 'finance';
    const tc = new THREE.Color(`#${a.room.color.getHexString()}`);
    const shirt = formal ? new THREE.Color(team === 'boss' ? '#262a35' : '#3a3f4d')
                         : clothColor(tc, s);
    const pants = new THREE.Color(['#23293a', '#33363c', '#4a3b2e', '#1f2a36', '#55504a'][(s >>> 7) % 5]);
    body.material = clothMaterial(body.material, {
      map: (s >>> 2) % 2 ? (female ? lib.fLight : lib.mLight) : null,
      shirt, pants, shoe: (s >>> 9) % 3 ? '#1d1d20' : '#5a3a26', tie: tc.clone().multiplyScalar(0.7), formal,
      sleeve: formal || (s >>> 11) % 3 ? (female ? 0.62 : 0.70) : (female ? 0.33 : 0.37),
      hs: female ? 1.77 / 1.81 : 1, xs: female ? 0.83 / 0.93 : 1,
    });
    body.castShadow = true;
    const hairCol = HAIR_HEX[(s >>> 3) % HAIR_HEX.length];
    const styles = female ? ['long', 'buns', 'long', 'buzzf'] : ['parted', 'buzz', 'parted', 'buzz'];
    bindSkinned(lib.hair[styles[(s >>> 15) % styles.length]].scene, bones, body.parent, hairCol);
    if (!female && (s >>> 18) % 3 === 0) bindSkinned(lib.hair.beard.scene, bones, body.parent, hairCol);
    const mixer = new THREE.AnimationMixer(model);
    const act = {};
    for (const n of ['Idle_Loop', 'Walk_Loop', 'Sitting_Idle_Loop', 'Sitting_Talking_Loop', 'Idle_Talking_Loop']) {
      if (lib.clips[n]) act[n] = mixer.clipAction(lib.clips[n]);
    }
    // qo'ldagi krujka va telefon — kaft suyagiga biriktiriladi
    const hand = bones.hand_r;
    const cup = new THREE.Group(), phone = new THREE.Group();
    if (hand) {
      const cm = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.034, 0.09, 14), new THREE.MeshStandardMaterial({ color: '#f4f1ea', roughness: 0.4 }));
      cup.add(cm); hand.add(cup); cup.position.set(0.0, 0.08, 0.04); cup.visible = false;
      const pm = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.15, 0.012), new THREE.MeshStandardMaterial({ color: '#111', emissive: '#5fb8ff', emissiveIntensity: 0.8 }));
      phone.add(pm); hand.add(phone); phone.position.set(0.0, 0.09, 0.03); phone.visible = false;
    }
    a.parts.root.add(model);
    a.parts.person.visible = false;
    a.human = { model, mixer, act, bones, cur: null, cup, phone, seed: s, offset: (s % 100) / 100 };
    a.human.mixer.setTime(a.human.offset * 3);
  }
  function playClip(h, name, fade = 0.45, speed = 1) {
    const next = h.act[name] || h.act.Idle_Loop;
    if (!next) return;
    next.timeScale = speed;
    if (h.cur === next) return;
    next.reset().setEffectiveWeight(1).play();
    if (h.cur) h.cur.crossFadeTo(next, fade, false);
    h.cur = next;
  }
  const qTmp = new THREE.Quaternion(), eTmp = new THREE.Euler();
  function boneNudge(bone, x, y, z) {
    if (!bone) return;
    qTmp.setFromEuler(eTmp.set(x, y, z));
    bone.quaternion.multiply(qTmp);
  }
  function humanTick(a, dt, t) {
    const h = a.human;
    let lift = 0, fwd = 0;
    h.cup.visible = h.phone.visible = false;
    if (a.state === 'WALK') playClip(h, 'Walk_Loop', 0.3, 0.95);
    else if (a.state === 'DESK') { playClip(h, a.id === 'telefon' ? 'Sitting_Talking_Loop' : 'Sitting_Idle_Loop'); lift = 0.04; fwd = 0.34; }
    else {
      const act = restActivity(a, t); a.restAct = act;
      playClip(h, act === 'talk' ? 'Sitting_Talking_Loop' : 'Sitting_Idle_Loop');
      lift = 0.2; fwd = 0.42;   // divan o'rindig'i baland va chuqur — chetiga o'tiradi
      if (act === 'coffee') h.cup.visible = true;
      if (act === 'phone') h.phone.visible = true;
    }
    h.mixer.update(dt);
    const kk = Math.min(1, dt * 6);
    h.model.position.y += (lift - h.model.position.y) * kk;
    h.model.position.z += (fwd - h.model.position.z) * kk;
    const B = h.bones;
    // ish stolida: qo'llar klaviaturada, bosh monitorga qaragan
    if (a.state === 'DESK' && a.status === 'work' && a.id !== 'telefon') {
      const k1 = Math.sin(t * 14 + h.seed) * 0.06, k2 = Math.sin(t * 12 + h.seed + 1.3) * 0.06;
      boneNudge(B.upperarm_l, 0, 0, -0.55); boneNudge(B.upperarm_r, 0, 0, -0.55);
      boneNudge(B.lowerarm_l, 0, 0, -0.5 + k1); boneNudge(B.lowerarm_r, 0, 0, -0.5 + k2);
      boneNudge(B.Head, 0, 0, 0.12);
    } else if (a.state === 'SOFA') {
      if (a.restAct === 'phone') { boneNudge(B.Head, 0, 0, 0.35); boneNudge(B.lowerarm_r, 0, 0, -0.9); }
      if (a.restAct === 'coffee' && ((t + h.seed % 9) % 9) < 2.2) boneNudge(B.lowerarm_r, 0, 0, -1.4);
      if (a.restAct === 'sleep') boneNudge(B.Head, 0.35, 0, 0.25);
      if (a.restAct === 'tv') boneNudge(B.Head, 0, Math.sin(t * 0.2 + h.seed) * 0.12, -0.05);
    }
  }
  if (data.assetBase) loadHumans(data.assetBase).catch((e) => console.warn('Odam modellari yuklanmadi:', e));

  /* ===== 4D: jonli vaqt (haqiqiy kun/tun), havo zarrachalari, kofe bug'i, konfetti, ovozlar, kino-kamera ===== */
  const fx = { on: false, sound: false, tour: false };
  const nightSky = makeNightSky();
  const dayFog = scene.fog.color.clone(), nightFog = new THREE.Color('#1b2442'), sunDay = sun.color.clone();
  const sunset = new THREE.Color('#ff9a5a');
  let lastSkyNight = null, dayAcc = 99;
  function daylight() {
    const d = new Date(), h = d.getHours() + d.getMinutes() / 60;
    return Math.max(0, Math.min(1, Math.sin(((h - 6) / 12) * Math.PI) * 1.5));
  }
  function updateDaylight() {
    const L = fx.on ? daylight() : 1;
    const d = new Date(), h = d.getHours() + d.getMinutes() / 60;
    const ang = fx.on ? Math.max(0.08, Math.min(Math.PI - 0.08, ((h - 6) / 12) * Math.PI)) : Math.PI * 0.32;
    sun.position.set(Math.cos(ang) * 50, 8 + Math.sin(ang) * 42, 26);
    sun.intensity = 0.3 + 1.8 * L;
    hemi.intensity = 0.7 + 0.55 * L;   // kechasi ham ofis chiroqlari yoniq
    sun.color.copy(sunDay).lerp(sunset, fx.on ? Math.max(0, 1 - L * 1.6) * 0.8 : 0);
    scene.fog.color.copy(dayFog).lerp(nightFog, 1 - L);
    const night = L < 0.3;
    if (night !== lastSkyNight) { scene.background = night ? nightSky : skyTexture; lastSkyNight = night; }
    mat.lampShade.emissiveIntensity = 0.65 + (1 - L) * 2.2;
    renderer.toneMappingExposure = 0.95 + 0.17 * L;
    dust.material.opacity = 0.18 + 0.4 * L;
  }
  // havodagi chang zarrachalari (quyosh nurida suzadi)
  const DUST = 420;
  const dustPos = new Float32Array(DUST * 3), dustSeed = new Float32Array(DUST);
  for (let i = 0; i < DUST; i++) {
    dustPos[i * 3] = (Math.random() - 0.5) * 30; dustPos[i * 3 + 1] = 0.4 + Math.random() * 5.5;
    dustPos[i * 3 + 2] = -31 + Math.random() * 67; dustSeed[i] = Math.random() * 100;
  }
  const dustGeo = new THREE.BufferGeometry(); dustGeo.setAttribute('position', new THREE.BufferAttribute(dustPos, 3));
  const dust = new THREE.Points(dustGeo, new THREE.PointsMaterial({ color: '#fff1d0', size: 0.07, transparent: true, opacity: 0.5,
    depthWrite: false, blending: THREE.AdditiveBlending }));
  dust.visible = false; scene.add(dust);
  // kofe bug'i va konfetti — bitta zarracha tizimi
  const PCOUNT = 260;
  const pPos = new Float32Array(PCOUNT * 3), pCol = new Float32Array(PCOUNT * 3), pVel = new Float32Array(PCOUNT * 3);
  const pLife = new Float32Array(PCOUNT), pMax = new Float32Array(PCOUNT), pKind = new Uint8Array(PCOUNT);
  const pBase = new Float32Array(PCOUNT * 3);
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute('position', new THREE.BufferAttribute(pPos, 3)); pGeo.setAttribute('color', new THREE.BufferAttribute(pCol, 3));
  const fxParts = new THREE.Points(pGeo, new THREE.PointsMaterial({ size: 0.12, vertexColors: true, transparent: true, opacity: 0.95,
    depthWrite: false, blending: THREE.AdditiveBlending }));
  fxParts.visible = false; fxParts.frustumCulled = false; scene.add(fxParts);
  for (let i = 0; i < PCOUNT; i++) pPos[i * 3 + 1] = -50;
  let pNext = 0;
  function spawn(x, y, z, vx, vy, vz, life, r, g, b, kind) {
    const i = pNext; pNext = (pNext + 1) % PCOUNT;
    pPos.set([x, y, z], i * 3); pVel.set([vx, vy, vz], i * 3); pBase.set([r, g, b], i * 3);
    pLife[i] = life; pMax[i] = life; pKind[i] = kind;
  }
  const machinePos = new THREE.Vector3(11.5, 1.65, 34.5), tmpV = new THREE.Vector3();
  let steamAcc = 0;
  function particlesTick(dt) {
    steamAcc += dt;
    if (steamAcc > 0.12) {
      steamAcc = 0;
      spawn(machinePos.x + (Math.random() - 0.5) * 0.2, machinePos.y, machinePos.z, (Math.random() - 0.5) * 0.08, 0.35, 0, 2.2, 0.55, 0.55, 0.55, 0);
      for (const a of agents) {
        if (a.parts.cup.visible && Math.random() < 0.5) {
          a.parts.cup.getWorldPosition(tmpV);
          spawn(tmpV.x + (Math.random() - 0.5) * 0.05, tmpV.y + 0.08, tmpV.z, (Math.random() - 0.5) * 0.05, 0.22, 0, 1.4, 0.45, 0.45, 0.45, 0);
        }
      }
    }
    for (let i = 0; i < PCOUNT; i++) {
      if (pLife[i] <= 0) { pPos[i * 3 + 1] = -50; continue; }
      pLife[i] -= dt;
      const k = Math.max(0, pLife[i] / pMax[i]);
      if (pKind[i] === 1) pVel[i * 3 + 1] -= 4.5 * dt;                // konfetti tushadi
      else { pVel[i * 3] += Math.sin(time * 3 + i) * 0.02 * dt; }       // bug' tebranib ko'tariladi
      pPos[i * 3] += pVel[i * 3] * dt; pPos[i * 3 + 1] += pVel[i * 3 + 1] * dt; pPos[i * 3 + 2] += pVel[i * 3 + 2] * dt;
      const fade = pKind[i] === 1 ? Math.min(1, k * 2) : Math.sin(k * Math.PI) * 0.8;
      pCol[i * 3] = pBase[i * 3] * fade; pCol[i * 3 + 1] = pBase[i * 3 + 1] * fade; pCol[i * 3 + 2] = pBase[i * 3 + 2] * fade;
    }
    pGeo.attributes.position.needsUpdate = true; pGeo.attributes.color.needsUpdate = true;
    // chang
    for (let i = 0; i < DUST; i++) {
      const s = dustSeed[i];
      dustPos[i * 3] += Math.sin(time * 0.3 + s) * 0.004; dustPos[i * 3 + 1] += Math.sin(time * 0.21 + s * 2) * 0.003;
      dustPos[i * 3 + 2] += Math.cos(time * 0.25 + s) * 0.004;
    }
    dustGeo.attributes.position.needsUpdate = true;
  }
  const CONF = [[1, 0.42, 0.42], [1, 0.82, 0.4], [0.31, 0.82, 1], [0.24, 0.86, 0.59], [0.78, 0.42, 0.98]];
  function celebrate(a) {
    a.doneUntil = time + 3.2;
    a.parts.label.setText(`✅ ${a.name}: bajarildi!`, '#3ddc97');
    a.parts.label.sprite.visible = true;
    if (!fx.on) return;
    const p = a.parts.root.position;
    for (let i = 0; i < 46; i++) {
      const c = CONF[i % CONF.length], an = Math.random() * Math.PI * 2, sp = 0.6 + Math.random() * 1.4;
      spawn(p.x, 2.3, p.z, Math.cos(an) * sp, 2 + Math.random() * 2.2, Math.sin(an) * sp, 1.6 + Math.random() * 0.8, c[0], c[1], c[2], 1);
    }
    sfx('ding');
  }
  // ovozlar (fayl yo'q — brauzerning o'zida sintez qilinadi)
  let audio = null;
  function initAudio() {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const master = ctx.createGain(); master.gain.value = 0.55; master.connect(ctx.destination);
    const len = ctx.sampleRate * 4, buf = ctx.createBuffer(1, len, ctx.sampleRate), d = buf.getChannelData(0);
    let last = 0;
    for (let i = 0; i < len; i++) { const w = Math.random() * 2 - 1; last = (last + 0.02 * w) / 1.02; d[i] = last * 3.2; }
    const amb = ctx.createBufferSource(); amb.buffer = buf; amb.loop = true;
    const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 420;
    const ag = ctx.createGain(); ag.gain.value = 0.06; amb.connect(lp).connect(ag).connect(master); amb.start();
    const cb = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.03), ctx.sampleRate), cd = cb.getChannelData(0);
    for (let i = 0; i < cd.length; i++) cd[i] = (Math.random() * 2 - 1) * Math.exp(-i / (ctx.sampleRate * 0.004));
    audio = { ctx, master, cb };
  }
  function sfx(kind, vol = 1) {
    if (!audio || !fx.sound) return;
    const { ctx, master, cb } = audio, now = ctx.currentTime;
    if (kind === 'click') {
      const s = ctx.createBufferSource(); s.buffer = cb; s.playbackRate.value = 0.8 + Math.random() * 0.7;
      const f = ctx.createBiquadFilter(); f.type = 'highpass'; f.frequency.value = 1600;
      const g = ctx.createGain(); g.gain.value = 0.05 * vol; s.connect(f).connect(g).connect(master); s.start();
    } else if (kind === 'step') {
      const o = ctx.createOscillator(); o.frequency.setValueAtTime(95, now); o.frequency.exponentialRampToValueAtTime(45, now + 0.09);
      const g = ctx.createGain(); g.gain.setValueAtTime(0.05 * vol, now); g.gain.exponentialRampToValueAtTime(0.0001, now + 0.12);
      o.connect(g).connect(master); o.start(now); o.stop(now + 0.13);
    } else if (kind === 'ding') {
      [880, 1320].forEach((f, i) => {
        const o = ctx.createOscillator(); o.type = 'sine'; o.frequency.value = f;
        const g = ctx.createGain(); g.gain.setValueAtTime(0.0001, now + i * 0.12);
        g.gain.exponentialRampToValueAtTime(0.09, now + i * 0.12 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.12 + 0.6);
        o.connect(g).connect(master); o.start(now + i * 0.12); o.stop(now + i * 0.12 + 0.65);
      });
    }
  }
  function soundTick(dt) {
    if (!audio || !fx.sound) return;
    let typing = 0;
    for (const a of agents) {
      if (a.state === 'DESK' && a.status === 'work') typing++;
      if (a.state === 'WALK') {
        const st = Math.floor(a.phase / Math.PI);
        if (st !== a.lastStep) { a.lastStep = st; sfx('step', 0.6); }
      }
    }
    const want = typing * dt * 7;
    if (Math.random() < want) sfx('click', 0.7 + Math.random() * 0.6);
  }
  // kino-kamera: ishlayotgan agentlarni navbat bilan yaqindan ko'rsatadi
  let tourFocus = null, tourUntil = 0, userHold = 0, tourAng = 0.6;
  const tourTarget = new THREE.Vector3(), tourCam = new THREE.Vector3();
  renderer.domElement.addEventListener('pointerdown', () => { userHold = time + 25; });
  renderer.domElement.addEventListener('wheel', () => { userHold = time + 25; }, { passive: true });
  function tourTick(dt) {
    if (!fx.tour || time < userHold) return;
    if (time > tourUntil || (tourFocus && tourFocus.status !== 'work' && tourFocus.state !== 'WALK')) {
      const busy = agents.filter((a) => a.status === 'work' || a.state === 'WALK');
      const walking = busy.filter((a) => a.state === 'WALK');
      const pool = walking.length ? walking : busy;
      tourFocus = pool.length && Math.random() < 0.85 ? pool[Math.floor(Math.random() * pool.length)] : null;
      tourUntil = time + (tourFocus ? 10 : 7);
    }
    if (tourFocus) tourTarget.copy(tourFocus.parts.root.position).add(tmpV.set(0, 1.1, 0));
    else tourTarget.set(0, 1, 27);
    tourAng += dt * 0.11;
    const dist = tourFocus ? 9 : 22;
    tourCam.set(tourTarget.x + Math.sin(tourAng) * dist, tourTarget.y + dist * 0.65, tourTarget.z + Math.cos(tourAng) * dist);
    controls.target.lerp(tourTarget, 1 - Math.exp(-dt * 1.6));
    camera.position.lerp(tourCam, 1 - Math.exp(-dt * 0.9));
  }
  function fxTick(dt) {
    dayAcc += dt;
    if (dayAcc > 2) { dayAcc = 0; updateDaylight(); }
    if (fx.on) particlesTick(dt);
    else if (fxParts.visible) particlesTick(dt);   // konfetti tugashi uchun
    soundTick(dt);
    tourTick(dt);
  }
  function setFx(on) {
    fx.on = !!on; dust.visible = fx.on; fxParts.visible = fx.on; dayAcc = 99;
    if (!on) { setSound(false); setTour(false); }
  }
  function setSound(on) {
    fx.sound = !!on;
    if (on && !audio) initAudio();
    if (audio) (on ? audio.ctx.resume() : audio.ctx.suspend()).catch(() => {});
  }
  function setTour(on) { fx.tour = !!on; tourUntil = 0; userHold = 0; }

  let raf = 0;
  let last = performance.now();
  let screenAcc = 1;
  let time = 0;
  let disposed = false;

  function frame(now) {
    if (disposed) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    time += dt;
    for (const a of agents) {
      if (a.state === 'DESK') a.deskTimer += dt;
      evaluate(a);
      if (a.state === 'WALK') moveAlong(a, dt);
      animateParts(a, dt, time);
    }
    screenAcc += dt;
    if (screenAcc >= 0.1) {
      screenAcc = 0;
      drawTV(tvCtx, time);
      tvTex.needsUpdate = true;
      for (const a of agents) {
        drawMonitor(a.screen.ctx, a.screen.type, `#${a.room.color.getHexString()}`, time, a.screen.seed);
        a.screen.tex.needsUpdate = true;
      }
    }
    fxTick(dt);
    controls.update();
    renderer.render(scene, camera);
  }

  function start() {
    if (!raf && !disposed) {
      last = performance.now();
      raf = requestAnimationFrame(frame);
    }
  }

  function onVisibility() {
    if (document.hidden) {
      cancelAnimationFrame(raf);
      raf = 0;
    } else {
      start();
    }
  }

  function onResize() {
    const w = Math.max(1, container.clientWidth);
    const h = Math.max(1, container.clientHeight);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
  }

  window.addEventListener('resize', onResize);
  document.addEventListener('visibilitychange', onVisibility);
  let observer = null;
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(onResize);
    observer.observe(container);
  }
  onResize();
  start();

  function update(agent) {
    if (!agent || !agent.id) return false;
    const a = byId.get(agent.id);
    if (!a) return false;
    let changed = false;
    const wasWork = a.status === 'work';
    if (agent.status === 'work' || agent.status === 'rest') {
      if (agent.status !== a.status) {
        a.status = agent.status;
        changed = true;
      }
    }
    if (agent.task !== undefined && agent.task !== a.task) {
      a.task = agent.task;
      changed = true;
    }
    if (agent.name && agent.name !== a.name) {
      a.name = agent.name;
      changed = true;
    }
    if (changed) {
      refreshLabel(a);
      evaluate(a);
      if (wasWork && a.status === 'rest') celebrate(a);
    }
    return true;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    cancelAnimationFrame(raf);
    raf = 0;
    window.removeEventListener('resize', onResize);
    document.removeEventListener('visibilitychange', onVisibility);
    if (observer) observer.disconnect();
    controls.dispose();
    const geos = new Set();
    const materials = new Set();
    const textures = new Set();
    scene.traverse((o) => {
      if (o.geometry) geos.add(o.geometry);
      const list = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
      for (const m of list) {
        materials.add(m);
        for (const key of ['map', 'emissiveMap', 'alphaMap']) {
          if (m[key]) textures.add(m[key]);
        }
      }
    });
    geos.forEach((g) => g.dispose());
    materials.forEach((m) => m.dispose());
    textures.forEach((t) => t.dispose());
    skyTexture.dispose();
    if (audio) audio.ctx.close().catch(() => {});
    nightSky.dispose();
    renderer.dispose();
    if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement);
  }

  function focus(id, dist = 5, angle = null) {
    const a = byId.get(id); if (!a) return false;
    userHold = time + 30;
    const p = a.parts.root.position;
    controls.target.set(p.x, 1.2, p.z);
    const desk = a.state === 'DESK';
    const ang = angle != null ? angle : desk ? 0.75 : 0.6;   // stolda — yelkasi ortidan (ekrani ko'rinadi), divanda — yuzidan
    camera.position.set(p.x + Math.sin(ang) * dist, 1.2 + dist * (desk ? 0.75 : 0.45), p.z + Math.cos(ang) * dist);
    return true;
  }
  return { update, dispose, setFx, setSound, setTour, focus };
}
