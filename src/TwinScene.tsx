import { useEffect, useRef, useState } from 'react';
import { Box, Focus, Grid2X2, Minus, Plus, RotateCcw } from 'lucide-react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import {
  calibratedPoint,
  files,
  glyph,
  kinds,
  squares,
  squareAt,
  type Kind,
  type Side,
  type Station,
  type XYZ,
} from './game';
import { armRig, robotPointToWorld } from './rig';

type View = 'station' | 'top';
interface Props {
  station?: Station;
  selected: string | null;
  legal: string[];
  lastMove?: string;
  checkSquare?: string | null;
  onSquare: (square: string) => void;
  onClock: () => void;
  clockEnabled: boolean;
}
const metal = (color: string, metalness = 0.08) =>
  new THREE.MeshStandardMaterial({ color, roughness: 0.57, metalness });
const normal = new THREE.Vector3(0, 1, 0);
const plus = (p: THREE.Vector3, v: THREE.Vector3, d: number) => p.clone().addScaledVector(v, d);

function boardFrame(station?: Station) {
  const a1 = robotPointToWorld(squareAt(station, 'a1')),
    h1 = robotPointToWorld(squareAt(station, 'h1')),
    a8 = robotPointToWorld(squareAt(station, 'a8'));
  const ex = h1.clone().sub(a1).normalize(),
    ey = a8.clone().sub(a1).normalize();
  const ez = ex.clone().cross(ey).normalize();
  const center = h1.clone().add(a8).multiplyScalar(0.5);
  return { center, ex, ey, ez, basis: new THREE.Matrix4().makeBasis(ex, ey, ez) };
}

function edgeText(text: string, dark: boolean) {
  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext('2d')!;
  ctx.fillStyle = dark ? '#e7e9df' : '#475d61';
  ctx.font = 'bold 54px Arial';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, 32, 34);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, depthWrite: false }));
  sprite.scale.set(0.006, 0.006, 1);
  return sprite;
}

export default function TwinScene(props: Props) {
  const host = useRef<HTMLDivElement>(null),
    current = useRef(props);
  current.current = props;
  const controls = useRef<{ view: (v: View) => void; zoom: (n: number) => void } | null>(null);
  const [view, setView] = useState<View>('station');
  const [loaded, setLoaded] = useState(false),
    [error, setError] = useState(''),
    [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!host.current) return;
    const container = host.current;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
    } catch {
      setError('เบราว์เซอร์เปิด WebGL ไม่สำเร็จ');
      return;
    }
    setLoaded(false);
    setError('');
    const canvas = renderer.domElement;
    canvas.setAttribute('aria-label', 'สถานี MG400 และกระดานหมากรุกสามมิติ');
    container.append(canvas);
    renderer.setPixelRatio(Math.min(1.75, window.devicePixelRatio || 1));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.04;
    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.005, 8);
    const orbit = new OrbitControls(camera, canvas);
    orbit.enableDamping = true;
    orbit.minZoom = 0.65;
    orbit.maxZoom = 5;
    orbit.maxPolarAngle = Math.PI * 0.485;
    scene.add(new THREE.HemisphereLight(0xfffaf0, 0xa5afbd, 2.25));
    const light = new THREE.DirectionalLight(0xfff9ed, 2.6);
    light.position.set(-1, 2, 1);
    scene.add(light);
    const fill = new THREE.DirectionalLight(0xd7e5ff, 1);
    fill.position.set(1, 0.5, -1);
    scene.add(fill);
    const grid = new THREE.GridHelper(3, 75, 0xaabac8, 0xc4d0d9);
    grid.position.y = -0.004;
    grid.material.transparent = true;
    grid.material.opacity = 0.52;
    scene.add(grid);

    let activeView: View = 'station',
      board = boardFrame(current.current.station);
    function resize() {
      const w = container.clientWidth,
        h = container.clientHeight;
      if (!w || !h) return;
      const aspect = w / h,
        span = activeView === 'top' ? Math.max(0.283, 0.289 / aspect) : Math.max(0.535, 0.65 / aspect);
      camera.left = (-span * aspect) / 2;
      camera.right = (span * aspect) / 2;
      camera.top = span / 2;
      camera.bottom = -span / 2;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    }
    function setCamera(v: View) {
      activeView = v;
      setView(v);
      orbit.enableRotate = v === 'station';
      orbit.enabled = v === 'station';
      camera.zoom = 1;
      if (v === 'top') {
        orbit.target.copy(board.center);
        camera.up.copy(board.ey);
        camera.position
          .copy(board.center)
          .addScaledVector(board.ez, 0.95)
          .addScaledVector(board.ey, -0.0001);
      } else {
        orbit.target.copy(board.center).lerp(robotPointToWorld([0, 35, 0]), 0.36);
        camera.up.copy(normal);
        camera.position.copy(orbit.target).add(new THREE.Vector3(0.2, 0.78, 0.85));
      }
      if (v === 'station') orbit.update();
      camera.lookAt(orbit.target);
      camera.updateMatrixWorld();
      resize();
    }
    controls.current = {
      view: setCamera,
      zoom: (factor) => {
        camera.zoom = THREE.MathUtils.clamp(camera.zoom * factor, 0.65, 5);
        camera.updateProjectionMatrix();
      },
    };
    const observer = new ResizeObserver(resize);
    observer.observe(container);
    setCamera('station');
    const ray = new THREE.Raycaster(),
      cursor = new THREE.Vector2(),
      hits: THREE.Object3D[] = [];
    const boardGroup = new THREE.Group();
    scene.add(boardGroup);
    const tileGeom = new THREE.BoxGeometry(0.02896, 0.02896, 0.00035);
    const dark = metal('#60797d'),
      pale = metal('#e1cba7');
    const hintGeom = new THREE.RingGeometry(0.0043, 0.0062, 40);
    const hints = new Map<string, THREE.Mesh>();
    const choice = new THREE.MeshBasicMaterial({
      color: 0x007f79,
      side: THREE.DoubleSide,
      depthTest: false,
    });
    const chosen = new THREE.MeshBasicMaterial({
      color: 0xf7af39,
      side: THREE.DoubleSide,
      depthTest: false,
    });
    const last = new THREE.MeshBasicMaterial({ color: 0xa6d2c8, side: THREE.DoubleSide, depthTest: false });
    const check = new THREE.MeshBasicMaterial({
      color: 0xd3453b,
      side: THREE.DoubleSide,
      depthTest: false,
    });
    const edgeHighlight = new THREE.EdgesGeometry(new THREE.BoxGeometry(0.0271, 0.0271, 0.0001));
    const chosenOutline = new THREE.LineSegments(
      edgeHighlight,
      new THREE.LineBasicMaterial({ color: 0xf8a91b, depthTest: false }),
    );
    chosenOutline.visible = false;
    chosenOutline.renderOrder = 5;
    boardGroup.add(chosenOutline);
    for (const square of squares) {
      const file = files.indexOf(square[0]),
        rank = Number(square[1]) - 1,
        isDark = (file + rank) % 2 === 0;
      const x = (file - 3.5) * 0.029,
        y = (rank - 3.5) * 0.029;
      const tile = new THREE.Mesh(tileGeom, isDark ? dark : pale);
      tile.position.set(x, y, 0.00006);
      tile.userData.square = square;
      boardGroup.add(tile);
      hits.push(tile);
      const marker = new THREE.Mesh(hintGeom, choice);
      marker.visible = false;
      marker.renderOrder = 4;
      marker.position.set(x, y, 0.00055);
      hints.set(square, marker);
      boardGroup.add(marker);
      if (rank === 0) {
        const label = edgeText(square[0], isDark);
        label.position.set(x + 0.0105, y - 0.0102, 0.00065);
        boardGroup.add(label);
      }
      if (file === 0) {
        const label = edgeText(square[1], isDark);
        label.position.set(x - 0.0108, y + 0.0095, 0.00065);
        boardGroup.add(label);
      }
    }
    const white = metal('#f6e9cd'),
      black = metal('#273341');
    const typeMarks = new Map<string, THREE.SpriteMaterial>();
    function typeMark(kind: Kind, side: Side) {
      const key = kind + side;
      if (typeMarks.has(key)) return typeMarks.get(key)!;
      const surface = document.createElement('canvas');
      surface.width = surface.height = 96;
      const ctx = surface.getContext('2d')!;
      ctx.fillStyle = side === 'white' ? '#334856' : '#fff2d5';
      ctx.font = '81px "Segoe UI Symbol","DejaVu Sans",serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(glyph('black', kind), 48, 53);
      const map = new THREE.CanvasTexture(surface);
      map.colorSpace = THREE.SRGBColorSpace;
      const mat = new THREE.SpriteMaterial({ map, depthWrite: false });
      typeMarks.set(key, mat);
      return mat;
    }
    const supportMat = metal('#697882', 0.32),
      fixtureMat = metal('#4c626a', 0.18);
    const pieces = new Map<string, THREE.Mesh>();
    const geo = new Map<string, THREE.BufferGeometry>();
    const fixture = new THREE.Group();
    scene.add(fixture);
    const basePlate = new THREE.Group(),
      rack = new THREE.Group(),
      clock = new THREE.Group();
    fixture.add(basePlate, rack, clock);
    const clockTargets: THREE.Mesh[] = [];
    for (const side of ['white', 'black'] as const) {
      const target = new THREE.Mesh(
        new THREE.BoxGeometry(0.04, 0.042, 0.025),
        new THREE.MeshBasicMaterial({ visible: false }),
      );
      target.position.set(side === 'white' ? -0.022 : 0.022, 0, 0.021);
      target.userData.clock = side;
      clock.add(target);
      hits.push(target);
    }
    const legs: THREE.Mesh[] = [];
    for (let i = 0; i < 12; i++) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.006, 0.008, 1, 12), supportMat);
      scene.add(leg);
      legs.push(leg);
    }
    function positionFixtures(station?: Station) {
      board = boardFrame(station);
      boardGroup.position.copy(board.center);
      boardGroup.quaternion.setFromRotationMatrix(board.basis);
      basePlate.position.copy(plus(board.center, board.ez, -0.006));
      basePlate.quaternion.copy(boardGroup.quaternion);
      const pocket = (index: number): XYZ =>
        calibratedPoint(station, [140 + 26 * (index % 5), 210 + 26 * Math.floor(index / 5), -153]);
      const c0 = robotPointToWorld(pocket(0)),
        c4 = robotPointToWorld(pocket(4)),
        c25 = robotPointToWorld(pocket(25));
      const rx = c4.clone().sub(c0).normalize(),
        ry = c25.clone().sub(c0).normalize(),
        rz = rx.clone().cross(ry).normalize();
      rack.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(rx, ry, rz));
      rack.position.copy(c4).add(c25).multiplyScalar(0.5).addScaledVector(rz, -0.004);
      const cw = robotPointToWorld(station?.layout?.clockWhite ?? [174, 150, -123]),
        cb = robotPointToWorld(station?.layout?.clockBlack ?? [218, 150, -123]);
      const cx = cb.clone().sub(cw).normalize(),
        cy = normal.clone().cross(cx).normalize();
      clock.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(cx, cy, normal));
      clock.position.copy(cb).add(cw).multiplyScalar(0.5).addScaledVector(normal, -0.03);
      // The old table is at 48 mm in CAD. Feet support each calibrated fixture above it.
      let index = 0;
      for (const [object, w, d] of [
        [basePlate, 0.198, 0.198],
        [rack, 0.087, 0.114],
        [clock, 0.06, 0.026],
      ] as const) {
        for (const x of [-w / 2, w / 2])
          for (const y of [-d / 2, d / 2]) {
            const p = object.localToWorld(new THREE.Vector3(x, y, 0)),
              leg = legs[index++];
            leg.visible = p.y > 0.048;
            leg.position.set(p.x, (p.y + 0.048) / 2, p.z);
            leg.scale.y = Math.max(0.001, p.y - 0.048);
          }
      }
    }
    positionFixtures(current.current.station);
    let stopped = false,
      rig: ReturnType<typeof armRig> | undefined;
    const request = new AbortController(),
      stl = new STLLoader(),
      gltf = new GLTFLoader();
    async function buffer(url: string) {
      const response = await fetch(url, { signal: request.signal });
      if (!response.ok) throw new Error(url + ' (HTTP ' + response.status + ')');
      return response.arrayBuffer();
    }
    const geometryJob = async (name: string) => {
      const mesh = stl.parse(await buffer('/chess-cad/' + name + '.stl'));
      mesh.scale(0.001, 0.001, 0.001);
      mesh.computeBoundingSphere();
      if (stopped) {
        mesh.dispose();
        return;
      }
      geo.set(name, mesh);
      if (name === 'clock') {
        const pos = mesh.getAttribute('position'),
          sections: Record<string, number[]> = { body: [], white: [], black: [] };
        for (let i = 0; i < pos.count; i += 3) {
          const x = (pos.getX(i) + pos.getX(i + 1) + pos.getX(i + 2)) / 3,
            y = (pos.getY(i) + pos.getY(i + 1) + pos.getY(i + 2)) / 3;
          const z = (pos.getZ(i) + pos.getZ(i + 1) + pos.getZ(i + 2)) / 3,
            side = x < 0 ? 'white' : 'black';
          const button = z > 0.0216 && Math.hypot(Math.abs(x) - 0.022, y) < 0.011;
          sections[button ? side : 'body'].push(i, i + 1, i + 2);
        }
        for (const [part, indices] of Object.entries(sections)) {
          const geom = mesh.clone();
          geom.setIndex(indices);
          const shape = new THREE.Mesh(
            geom,
            part === 'body' ? fixtureMat : part === 'white' ? white : black,
          );
          clock.add(shape);
          if (part !== 'body') {
            shape.userData.clock = part;
            clockTargets.push(shape);
          }
        }
      }
      const group = name === 'board' ? basePlate : name === 'rack' ? rack : null;
      if (group) group.add(new THREE.Mesh(mesh, fixtureMat));
    };
    Promise.all([
      buffer('/arm.glb')
        .then((data) => gltf.parseAsync(data, '/'))
        .then(({ scene: arm }) => {
          if (stopped) return;
          scene.add(arm);
          rig = armRig(arm);
        }),
      ...['board', 'clock', 'rack', ...Object.values(kinds)].map(geometryJob),
    ])
      .then(() => {
        if (!stopped) setLoaded(true);
      })
      .catch((reason: Error) => {
        if (!stopped) setError('โหลดแบบ CAD ไม่สำเร็จ · ' + reason.message);
      });

    let down: { x: number; y: number; id: number } | null = null;
    function pointerDown(event: PointerEvent) {
      down =
        event.isPrimary && event.button === 0
          ? { x: event.clientX, y: event.clientY, id: event.pointerId }
          : null;
    }
    function cancel() {
      down = null;
    }
    function pointerUp(event: PointerEvent) {
      const start = down;
      down = null;
      if (
        !start ||
        start.id !== event.pointerId ||
        Math.hypot(start.x - event.clientX, start.y - event.clientY) > 6
      )
        return;
      const rect = canvas.getBoundingClientRect();
      cursor.set(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        1 - ((event.clientY - rect.top) / rect.height) * 2,
      );
      camera.updateMatrixWorld();
      scene.updateMatrixWorld();
      ray.setFromCamera(cursor, camera);
      const hit = ray.intersectObjects(hits, false)[0]?.object;
      if (hit?.userData.square) current.current.onSquare(hit.userData.square);
      else if (hit?.userData.clock === 'white' && current.current.clockEnabled) current.current.onClock();
    }
    canvas.addEventListener('pointerdown', pointerDown);
    canvas.addEventListener('pointerup', pointerUp);
    canvas.addEventListener('pointercancel', cancel);
    const contextLost = (e: Event) => {
      e.preventDefault();
      setError('การแสดงผล WebGL ถูกพัก');
    };
    canvas.addEventListener('webglcontextlost', contextLost);
    let prevPieces: Station['pieces'] | null = null,
      lastLayout = '',
      prevHighlights = '',
      lastDraw = -Infinity;
    renderer.setAnimationLoop((time) => {
      if (stopped || document.hidden || time - lastDraw < 30) return;
      lastDraw = time;
      const p = current.current,
        station = p.station;
      const layoutKey = JSON.stringify(station?.layout ?? null);
      if (layoutKey !== lastLayout) {
        positionFixtures(station);
        if (activeView === 'top') setCamera('top');
        lastLayout = layoutKey;
      }
      if (station?.feedbackFresh && station.joints && rig) {
        rig.setJoints(station.joints);
        rig.setNozzleLength(station.layout?.flangeToCupMm ?? 48);
      }
      if (station && prevPieces !== station.pieces && Object.values(kinds).every((k) => geo.has(k))) {
        prevPieces = station.pieces;
        const live = new Set<string>();
        for (const piece of station.pieces) {
          live.add(piece.id);
          const geometry = geo.get(kinds[piece.type as Kind]);
          if (!geometry) continue;
          let mesh = pieces.get(piece.id);
          if (!mesh) {
            mesh = new THREE.Mesh(geometry, piece.color === 'white' ? white : black);
            const symbol = new THREE.Sprite(typeMark(piece.type, piece.color));
            symbol.scale.set(0.014, 0.014, 1);
            mesh.add(symbol);
            hits.push(mesh);
            scene.add(mesh);
            pieces.set(piece.id, mesh);
          }
          mesh.geometry = geometry;
          mesh.material = piece.color === 'white' ? white : black;
          const symbol = mesh.children[0] as THREE.Sprite;
          symbol.material = typeMark(piece.type, piece.color);
          if (!geometry.boundingBox) geometry.computeBoundingBox();
          symbol.position.set(0, 0, geometry.boundingBox!.max.z + 0.0004);
          mesh.quaternion.setFromRotationMatrix(board.basis);
          if (piece.color === 'black') mesh.rotateZ(Math.PI);
          if (piece.location === 'tool' && station.pose) {
            mesh.rotateZ(THREE.MathUtils.degToRad(station.pose[3] - (station.layout?.angleDeg ?? 0)));
          }
          if (piece.position) {
            mesh.position.copy(robotPointToWorld(piece.position));
            mesh.visible = true;
          } else mesh.visible = false;
          mesh.userData.square = /^[a-h][1-8]$/.test(piece.location) ? piece.location : undefined;
        }
        for (const [id, mesh] of pieces)
          if (!live.has(id)) {
            hits.splice(hits.indexOf(mesh), 1);
            scene.remove(mesh);
            pieces.delete(id);
          }
        for (const cap of clockTargets)
          cap.position.z =
            station.pressed === cap.userData.clock ? -(station.layout?.buttonTravelMm ?? 2) / 1000 : 0;
      }
      for (const mesh of pieces.values()) mesh.children[0].visible = activeView === 'top';
      const key = [p.selected, p.legal.join(','), p.lastMove, p.checkSquare].join('|');
      if (key !== prevHighlights) {
        prevHighlights = key;
        const destinations = new Set(p.legal.map((m) => m.slice(2, 4)));
        for (const [square, marker] of hints) {
          const selected = square === p.selected,
            legal = destinations.has(square),
            played =
              !!p.lastMove && (square === p.lastMove.slice(0, 2) || square === p.lastMove.slice(2, 4));
          const checked = square === p.checkSquare;
          marker.visible = selected || legal || played || checked;
          marker.material = checked ? check : selected ? chosen : legal ? choice : last;
          marker.scale.setScalar(checked ? 2.1 : selected ? 1.55 : legal ? 1 : 0.65);
          if (selected) chosenOutline.position.copy(marker.position);
        }
        chosenOutline.visible = !!p.selected;
      }
      if (activeView === 'station') orbit.update();
      renderer.render(scene, camera);
    });
    return () => {
      stopped = true;
      request.abort();
      observer.disconnect();
      orbit.dispose();
      controls.current = null;
      renderer.setAnimationLoop(null);
      canvas.removeEventListener('pointerdown', pointerDown);
      canvas.removeEventListener('pointerup', pointerUp);
      canvas.removeEventListener('pointercancel', cancel);
      canvas.removeEventListener('webglcontextlost', contextLost);
      const geometries = new Set<THREE.BufferGeometry>(geo.values()),
        materials = new Set<THREE.Material>();
      scene.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (mesh.geometry) geometries.add(mesh.geometry);
        if (mesh.material)
          (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach((m) => materials.add(m));
      });
      geometries.forEach((g) => g.dispose());
      materials.forEach((m) => {
        const map = (m as THREE.SpriteMaterial).map;
        map?.dispose();
        m.dispose();
      });
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    };
  }, [attempt]);

  return (
    <div className="viewport">
      <div ref={host} className="scene-canvas" data-camera-view={view} />
      <div className="view-switch" aria-label="มุมกล้อง">
        <button
          className={view === 'station' ? 'on' : ''}
          aria-pressed={view === 'station'}
          onClick={() => controls.current?.view('station')}
        >
          <Box size={15} />
          สถานี 3D
        </button>
        <button
          className={view === 'top' ? 'on' : ''}
          aria-pressed={view === 'top'}
          onClick={() => controls.current?.view('top')}
        >
          <Grid2X2 size={15} />
          มุมบน
        </button>
      </div>
      <div className="camera-tools">
        <button aria-label="ซูมเข้า" onClick={() => controls.current?.zoom(1.2)}>
          <Plus size={16} />
        </button>
        <button aria-label="ซูมออก" onClick={() => controls.current?.zoom(1 / 1.2)}>
          <Minus size={16} />
        </button>
        <button aria-label="คืนมุมกล้อง" onClick={() => controls.current?.view('station')}>
          <Focus size={16} />
        </button>
      </div>
      {(!loaded || error) && (
        <div className="loading">
          <span role="status">
            {error || 'กำลังโหลดโมเดล CAD…'}{' '}
            {error && (
              <button onClick={() => setAttempt((x) => x + 1)}>
                <RotateCcw size={13} />
                ลองอีกครั้ง
              </button>
            )}
          </span>
        </div>
      )}
    </div>
  );
}
