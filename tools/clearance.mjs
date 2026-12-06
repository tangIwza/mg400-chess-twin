// Nominal sampled CAD clearance audit. Run with Node >=22.13 in the repo root.
import { readFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { Box3, Vector3 } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import assert from 'node:assert/strict';
import { armRig, robotPointToWorld } from '../src/rig.ts';

const python = process.env.PYTHON || (existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe'
  : existsSync('.venv/bin/python') ? '.venv/bin/python' : 'python');
const {sites, heights, layout, park} = JSON.parse(execFileSync(python, ['tools/fixture_profile.py']));
const bytes = async path => {
  const data = await readFile(path);
  return data.buffer.slice(data.byteOffset, data.byteOffset+data.byteLength);
};
const arm = (await new GLTFLoader().parseAsync(await bytes('public/arm.glb'), '')).scene;
const rig = armRig(arm);
const moving = [];
arm.traverse(node => {
  if (!node.isMesh || node.parent.name === 'Base-Frame') return;
  node.geometry.computeBoundingBox();
  moving.push(node);
});
const models = {};
for (const name of ['pawn','knight','bishop','rook','queen','king','board','rack','clock']) {
  const mesh = new STLLoader().parse(await bytes('public/chess-cad/'+name+'.stl'));
  mesh.computeBoundingBox();
  models[name] = mesh;
}
let radius=0, tallest=0;
for (const [kind,name] of Object.entries({p:'pawn',n:'knight',b:'bishop',r:'rook',q:'queen',k:'king'})) {
  const geometry = models[name], vertex = geometry.attributes.position;
  const height = geometry.boundingBox.max.z;
  assert(Math.abs(height-heights[kind])<.03 && Math.abs(geometry.boundingBox.min.z)<.03, name+' CAD height');
  for (let i=0;i<vertex.count;i++) radius=Math.max(radius,Math.hypot(vertex.getX(i),vertex.getY(i)));
  tallest = Math.max(tallest,height);
}
assert(radius<=11.03);
const targets = sites.map(site => ({...site,world:robotPointToWorld(site.xyz)}));
const chessPieces = targets.map(({id,world}) => ({id,world}));
const tmp=new Vector3(), b=new Box3();
function bounds(name,origin) {
  const bb=models[name].boundingBox;
  return new Box3(robotPointToWorld([origin[0]+bb.min.x,origin[1]+bb.min.y,origin[2]+bb.min.z]),
                  robotPointToWorld([origin[0]+bb.max.x,origin[1]+bb.max.y,origin[2]+bb.max.z]));
}
const boardCenter=[0,(sites[0].xyz[1]+sites[7].xyz[1])/2,layout.a1[2]-6];
const rackCenter=[192,275,layout.a1[2]-4];
const clockCenter=[196,150,layout.clockBlack[2]-30];
const fixtures=[['board',bounds('board',boardCenter)],['rack',bounds('rack',rackCenter)],['clock',bounds('clock',clockCenter)]];
const workspace=fixtures.reduce((box,[,part])=>box.union(part),new Box3());
for(const {world} of targets) {
  workspace.expandByPoint(world.clone().add(new Vector3(radius,tallest,radius).multiplyScalar(.001)));
  workspace.expandByPoint(world.clone().add(new Vector3(-radius,0,-radius).multiplyScalar(.001)));
}
const radians=180/Math.PI;
const cupLength=layout.flangeToCupMm;
const high=layout.traverseZ;
let checked=0, maxTipError=0;
function inspect(x,y,z,selected='',clockSide='') {
  const r=Math.hypot(x,y)-109.5, v=z+53, yaw=Math.atan2(y,x)*radians;
  const dir=Math.atan2(v,r)*radians, half=Math.acos(Math.hypot(r,v)/350)*radians;
  const joints=[yaw,90-dir-half,half-dir,-yaw];
  rig.setJoints(joints);
  arm.updateMatrixWorld(true);
  const tip=rig.tip.getWorldPosition(tmp);
  const expected=robotPointToWorld([x,y,z-cupLength]);
  const error=1000*tip.distanceTo(expected);
  maxTipError=Math.max(error,maxTipError);
  assert(error<.04, 'Nozzle versus planner mismatch '+[x,y,z]);
  for(const mesh of moving) {
    b.copy(mesh.geometry.boundingBox).applyMatrix4(mesh.matrixWorld);
    if(!b.intersectsBox(workspace)) continue;
    for(const [label,box] of fixtures) {
      if(!b.intersectsBox(box)) continue;
      // During a press only the centred suction lip may enter the top 2 mm of its button.
      if(label==='clock' && clockSide && mesh.parent.name==='Vacuum-Tool') {
        const button=clockSide==='black'?layout.clockBlack:layout.clockWhite;
        const wp=robotPointToWorld(button);
        const dx=Math.max(Math.abs(wp.x-b.min.x),Math.abs(wp.x-b.max.x));
        const dz=Math.max(Math.abs(wp.z-b.min.z),Math.abs(wp.z-b.max.z));
        if(dx<=.008 && dz<=.008 && b.min.y>=wp.y-layout.buttonTravelMm*.001-.00005) continue;
      }
      throw Error([label,mesh.name,'intersection at flange',x,y,z].join(' '));
    }
    for(const {world,id} of chessPieces) {
      if(id===selected || b.min.y>world.y+tallest*.001 || b.max.y<world.y) continue;
      const dx=Math.max(b.min.x-world.x,0,world.x-b.max.x);
      const dz=Math.max(b.min.z-world.z,0,world.z-b.max.z);
      if(dx*dx+dz*dz<=(radius*.001)**2) {
        throw Error([mesh.name,'intersects neighbour',id,'at',x,y,z].join(' '));
      }
    }
  }
  checked++;
}
function line(a,b,step,selected='',clockSide='') {
  const n=Math.max(1,Math.ceil(Math.hypot(...a.slice(0,3).map((x,i)=>x-b[i]))/step));
  for(let i=0;i<=n;i++) {
    const f=i/n;
    inspect(a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f,a[2]+(b[2]-a[2])*f,selected,clockSide);
  }
}
for(let i=0;i<targets.length;i++) {
  const {id,xyz}=targets[i], above=[xyz[0],xyz[1],high];
  line([xyz[0],xyz[1],xyz[2]+Math.min(...Object.values(heights))+cupLength],above,1,id);
  line(above,park,2);
  for(let j=i+1;j<targets.length;j++) {
    const other=targets[j].xyz;
    assert(Math.hypot(xyz[0]-other[0],xyz[1]-other[1])>radius*2,'Adjacent men intersect');
    line(above,[other[0],other[1],high],2);
  }
}
for (const [side,button] of [['black',layout.clockBlack],['white',layout.clockWhite]]) {
  const above=[button[0],button[1],high];
  line(park,above,2);
  line(above,[...button.slice(0,2),button[2]+cupLength-layout.buttonTravelMm],1,'',side);
}
const carryClearance=high-cupLength-tallest-(layout.a1[2]+tallest);
assert(carryClearance>=11.99);
console.log(JSON.stringify({meshPoses:checked,sites:targets.length,buttons:2,
  tallestMm:tallest,maximumRadiusMm:Number(radius.toFixed(3)),
  carriedPieceClearanceMm:carryClearance,maxNozzleErrorMm:Number(maxTipError.toFixed(5))},null,2));
