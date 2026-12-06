import { Object3D, Vector3 } from 'three';

// MG400 User 0 coordinates in mm. The original table assembly uses metres, Y up.
export function robotPointToWorld(pose: readonly number[]) {
  return new Vector3(-0.135 + pose[1] / 1000, 0.275 + pose[2] / 1000, -0.164 + pose[0] / 1000);
}
export function armRig(scene: Object3D) {
  const part = (name: string) => {
    const node = scene.getObjectByName(name);
    if (!node) throw new Error('ไม่พบชิ้นส่วน CAD ' + name);
    return node;
  };
  const [yaw, shoulder, rear, elbow, cheek, forearm, crank, tie, level, wrist, tip] = [
    'J1_Yaw',
    'J2_Shoulder',
    'ShoulderParallel',
    'J3_Elbow',
    'ElbowLevel',
    'ForearmParallel',
    'LowerCrank',
    'VerticalTie',
    'WristLevel',
    'J4_Wrist',
    'NozzleTip',
  ].map(part);
  const nozzle = part('Vacuum-Tool');
  return {
    wrist,
    tip,
    setNozzleLength(mm: number) {
      nozzle.scale.y = mm / 48;
      tip.position.y = -mm / 1000;
    },
    setJoints(angles: readonly number[]) {
      if (angles.length !== 4 || !angles.every(Number.isFinite)) return;
      const [j1, j2, j3, j4] = angles.map((a) => (a * Math.PI) / 180);
      yaw.rotation.y = j1;
      shoulder.rotation.x = rear.rotation.x = j2;
      elbow.rotation.x = j3 - j2;
      cheek.rotation.x = -j2;
      forearm.rotation.x = crank.rotation.x = j3;
      tie.rotation.x = j2 - j3;
      level.rotation.x = -j3;
      wrist.rotation.y = j4;
    },
  };
}
