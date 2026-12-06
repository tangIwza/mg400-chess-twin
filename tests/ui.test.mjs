import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { Vector3 } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { calibratedPoint, clockText, fenPieces, kinds, nominalSquare } from '../src/game.ts';
import { armRig, robotPointToWorld } from '../src/rig.ts';

async function asset(name) {
  const b = await readFile(new URL('../public/' + name, import.meta.url));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
}
test('arm and suction CAD align with User 0 across joint and nozzle calibration changes', async () => {
  const { scene } = await new GLTFLoader().parseAsync(await asset('arm.glb'), '');
  const rig = armRig(scene);
  for (const name of ['Part1', 'Pneumatic-Pump', 'TrayFrame', 'BeltFrame'])
    assert.equal(scene.getObjectByName(name), undefined);
  for (const q of [
    [0, 0, 0, 0],
    [30, 25, 50, -40],
    [-85, 25, 50, 13],
    [90, 10, 75, -100],
  ]) {
    rig.setJoints(q);
    const r = Math.PI / 180,
      rad = 109.5 + 175 * Math.sin(q[1] * r) + 175 * Math.cos(q[2] * r);
    const tcp = robotPointToWorld([
      rad * Math.cos(q[0] * r),
      rad * Math.sin(q[0] * r),
      175 * Math.cos(q[1] * r) - 175 * Math.sin(q[2] * r) - 53,
    ]);
    for (const length of [48, 56]) {
      rig.setNozzleLength(length);
      scene.updateMatrixWorld(true);
      assert.ok(rig.wrist.getWorldPosition(new Vector3()).distanceTo(tcp) < 0.00001);
      assert.ok(
        rig.tip
          .getWorldPosition(new Vector3())
          .distanceTo(tcp.clone().add(new Vector3(0, -length / 1000, 0))) < 0.00001,
      );
    }
  }
});
test('all native CAD exports use mm, Z up and prescribed footprint or height', async () => {
  const pieces = { p: 22, n: 28, b: 30, r: 26, q: 35, k: 38 };
  for (const [kind, height] of Object.entries(pieces)) {
    const geom = new STLLoader().parse(await asset('chess-cad/' + kinds[kind] + '.stl'));
    geom.computeBoundingBox();
    assert.ok(Math.abs(geom.boundingBox.min.z) < 0.01);
    assert.ok(Math.abs(geom.boundingBox.max.z - height) < 0.01);
  }
  for (const [name, width, depth, height] of [
    ['board', 232, 232, 6],
    ['clock', 88, 48, 30],
    ['rack', 130, 156, 5],
  ]) {
    const geom = new STLLoader().parse(await asset('chess-cad/' + name + '.stl'));
    geom.computeBoundingBox();
    const size = geom.boundingBox.getSize(new Vector3());
    assert.ok(
      size.distanceTo(new Vector3(width, depth, height)) < 0.1,
      name + ' dimensions ' + size.toArray(),
    );
  }
});
test('algebraic squares, fixture coordinates and clock edge cases agree', () => {
  assert.deepEqual(nominalSquare('a1'), [-101.5, 210, -153]);
  assert.deepEqual(nominalSquare('h8'), [101.5, 413, -153]);
  const xyz = calibratedPoint({ layout: { a1: [0, 250, -150], angleDeg: 90 } }, nominalSquare('h1'));
  assert.ok(Math.abs(xyz[0]) < 1e-9);
  assert.equal(xyz[1], 453);
  assert.equal(xyz[2], -150);
  assert.equal(clockText(600000), '10:00');
  assert.equal(clockText(2), '00:01');
  assert.equal(clockText(-4), '00:00');
  assert.deepEqual(fenPieces('4k3/8/8/8/3P4/8/8/4K3 w - - 0 1').get('d4'), { color: 'white', type: 'p' });
});
