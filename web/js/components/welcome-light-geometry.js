window.Garden = window.Garden || {};
(function (G) {
'use strict';

const TAU = Math.PI * 2;
const MAX_LEAVES = 192;
const MAX_STEMS = 96;
const PRESETS = {
  ficus: [
    { offset: 0, length: 0.95, segments: 9, curl: 0.16, droop: 0.05, depth: 0.12, spread: 0 },
  ],
  olive: [
    { offset: 0.02, length: 1.15, segments: 10, curl: 0.1, droop: 0.035, depth: 0.18, spread: 0 },
    { offset: -0.36, length: 0.92, segments: 8, curl: -0.07, droop: 0.04, depth: 0.6, spread: -0.1 },
    { offset: 0.4, length: 0.86, segments: 8, curl: 0.14, droop: 0.03, depth: 1, spread: 0.12 },
  ],
  palm: [
    { offset: 0.04, length: 1.28, segments: 14, curl: 0.02, droop: 0.05, depth: 0.14, spread: 0 },
    { offset: -0.5, length: 1.05, segments: 12, curl: -0.02, droop: 0.06, depth: 0.6, spread: -0.08 },
    { offset: 0.56, length: 1, segments: 12, curl: 0.03, droop: 0.065, depth: 0.95, spread: 0.1 },
  ],
  fern: [
    { offset: 0, length: 1.1, segments: 18, curl: 0.22, droop: 0.06, depth: 0.15, spread: 0 },
    { offset: -0.42, length: 0.88, segments: 15, curl: 0.12, droop: 0.07, depth: 0.55, spread: -0.1 },
    { offset: 0.45, length: 0.82, segments: 14, curl: 0.3, droop: 0.06, depth: 0.95, spread: 0.12 },
    { offset: 0.9, length: 0.62, segments: 11, curl: 0.18, droop: 0.08, depth: 0.4, spread: 0.2 },
  ],
};

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const smooth = (value) => {
  const t = clamp(value, 0, 1);
  return t * t * t * (t * (t * 6 - 15) + 10);
};
const wrapAngle = (value) => ((value + Math.PI) % TAU + TAU) % TAU - Math.PI;

function randomSource(plant) {
  let value = Math.floor(Math.abs(7919 + 131 * plant.length + 170)) % 0x7ffffffe + 1;
  return () => {
    value = 16807 * value % 0x7fffffff;
    return (value - 1) / 0x7ffffffe;
  };
}

function leafShape(plant, side, along, random, scale) {
  if (plant === 'ficus') return {
    length: (0.13 + 0.08 * random()) * scale * (side === 0 ? 1.12 : 1),
    width: 0.4 + 0.14 * random(), tilt: side === 0 ? 0 : 0.62 + 0.45 * random(),
    droop: 0.22, rate: 1.1 + 1.1 * random(),
  };
  if (plant === 'olive') return {
    length: (0.095 + 0.05 * random()) * scale, width: 0.15 + 0.06 * random(),
    tilt: side === 0 ? 0 : 0.42 + 0.32 * random(), droop: 0.12, rate: 1.6 + 1.4 * random(),
  };
  if (plant === 'palm') {
    const shape = Math.pow(Math.sin(Math.PI * clamp(0.94 * along + 0.04, 0, 1)), 0.7);
    return {
      length: (0.06 + 0.2 * shape) * scale * (0.92 + 0.16 * random()),
      width: 0.11 + 0.04 * random(), tilt: side === 0 ? 0 : 0.92 + 0.18 * random(),
      droop: 0.38, rate: 1.8 + 1.6 * random(),
    };
  }
  const shape = Math.pow(Math.sin(Math.PI * clamp(0.9 * along + 0.08, 0, 1)), 0.85) * (1 - 0.35 * along);
  return {
    length: (0.03 + 0.11 * shape) * scale * (0.92 + 0.16 * random()),
    width: 0.3 + 0.08 * random(), tilt: side === 0 ? 0 : 1.05 + 0.12 * random(),
    droop: 0.18, rate: 1.6 + 1.4 * random(),
  };
}

function makeLeaves(plant, definition, random, scale) {
  const leaves = [];
  for (let segment = 1; segment <= definition.segments; segment += 1) {
    const along = segment / definition.segments;
    for (const side of segment === definition.segments ? [0] : [-1, 1]) {
      if (plant === 'ficus' && side !== 0 && (segment + Number(side > 0)) % 2 === 0 && random() < 0.35) continue;
      leaves.push({ at: segment, side, flutter: random() * TAU, ...leafShape(plant, side, along, random, scale) });
    }
  }
  return leaves;
}

function makeBranch(plant, aspect, definition, index, random) {
  const scale = clamp(aspect / 1.5, 0.48, 1);
  const spread = definition.spread * scale;
  return {
    base: [aspect / 2 + 0.05 + Math.cos(-2.42 + Math.PI / 2) * spread * 0.6,
      0.56 + Math.sin(-2.42 + Math.PI / 2) * spread * 0.6 * 0.4],
    angle: -2.42 + definition.offset,
    length: definition.length * scale * (0.92 + 0.16 * random()),
    segments: definition.segments, curl: definition.curl, droop: definition.droop,
    depth: definition.depth, phase: random() * TAU + index,
    thickness: plant === 'palm' ? 0.0036 : plant === 'fern' ? 0.0028 : plant === 'ficus' ? 0.0062 : 0.0042,
    leaves: makeLeaves(plant, definition, random, scale), bend: 0, velocity: 0, kick: 0, kickAt: 0,
  };
}

function create(plant, aspect) {
  const random = randomSource(plant);
  const branches = PRESETS[plant].map((definition, index) => makeBranch(plant, aspect, definition, index, random));
  let total = 0;
  const centroid = { x: 0, y: 0 };
  for (const branch of branches) {
    centroid.x += (branch.base[0] + Math.cos(branch.angle) * branch.length * 0.55) * branch.length;
    centroid.y += (branch.base[1] + Math.sin(branch.angle) * branch.length * 0.55) * branch.length;
    total += branch.length;
  }
  centroid.x /= total;
  centroid.y /= total;
  return {
    branches, centroid, aspect, plant,
    leafData: new Float32Array(MAX_LEAVES * 4), leafShapeData: new Float32Array(MAX_LEAVES * 4),
    stemData: new Float32Array(MAX_STEMS * 4), stemShapeData: new Float32Array(MAX_STEMS * 4),
  };
}

function sway(branch, state) {
  const { windTime, pointer, reduced, nowSeconds } = state;
  /* 风力只在 settings 里（面板写的是 settings.wind）；这里读 state.wind 会拿到
     undefined，target 变 NaN → bend 变 NaN → 所有顶点坐标变 NaN，整张叶片遮罩
     静默变空（画面只剩纯色）。 */
  const wind = state.settings.wind;
  const normalX = -Math.sin(branch.angle);
  const normalY = Math.cos(branch.angle);
  const pointerForce = pointer.x * normalX + pointer.y * normalY;
  const wave = 0.55 * Math.sin(0.71 * windTime + branch.phase)
    + 0.3 * Math.sin(1.37 * windTime + 2.1 * branch.phase)
    + 0.15 * Math.sin(2.93 * windTime + 0.7 * branch.phase);
  const amplitude = 0.55 + 0.45 * Math.sin(0.21 * windTime) * Math.sin(0.13 * windTime + 1.1);
  const target = wind * wave * amplitude * 0.16 + 0.3 * pointerForce;
  if (branch.kick > 0 && nowSeconds >= branch.kickAt && !reduced) {
    branch.velocity += branch.kick * (branch.angle > -Math.PI / 2 && branch.angle < Math.PI / 2 ? 1 : -1) * 0.55;
    branch.kick = 0;
  }
  const omega = TAU / (1.5 + 0.9 * branch.depth + 0.4 * branch.length);
  if (reduced) {
    branch.bend = 0;
    branch.velocity = 0;
  } else if (state.delta > 0) {
    const steps = Math.max(1, Math.ceil(120 * state.delta));
    const step = state.delta / steps;
    for (let i = 0; i < steps; i += 1) {
      branch.velocity += (omega * omega * (target - branch.bend) - 0.6 * omega * branch.velocity) * step;
      branch.bend += branch.velocity * step;
    }
  }
}

function writeBranch(model, branch, state, stemCount) {
  const { settings } = state;
  const scale = clamp(model.aspect / 1.5, 0.48, 1);
  const branchDepth = branch.depth * 0.7;
  const edge = (0.0016 + 0.028 * branchDepth * branchDepth + 0.004 * branchDepth)
    * (0.3 + 0.7 * settings.softness) * state.lightMod;
  const opacity = clamp(0.98 - 0.36 * branchDepth, 0.3, 1);
  const segmentLength = branch.length / branch.segments;
  let x = branch.base[0];
  let y = branch.base[1];
  let angle = branch.angle;
  const nodes = [[x, y, angle]];
  for (let segment = 1; segment <= branch.segments && stemCount < MAX_STEMS; segment += 1) {
    const along = segment / branch.segments;
    angle += branch.curl / branch.segments * 2;
    angle += wrapAngle(-Math.PI / 2 - angle) * branch.droop * 0.5;
    angle += branch.bend * Math.pow(along, 1.4) * 0.9;
    if (!state.reduced) angle += 0.012 * settings.wind * Math.sin(3.1 * state.windTime + segment + branch.phase);
    const nextX = x + Math.cos(angle) * segmentLength;
    const nextY = y + Math.sin(angle) * segmentLength;
    const offset = stemCount * 4;
    model.stemData.set([x, y, nextX, nextY], offset);
    model.stemShapeData.set([branch.thickness * (1.25 - 0.8 * along) * scale, edge, opacity, 0], offset);
    stemCount += 1;
    x = nextX;
    y = nextY;
    nodes.push([x, y, angle]);
  }
  return { nodes, stemCount, edge, opacity };
}

function writeLeaves(model, branch, written, state, leafCount) {
  /* 叶片倍率只在写入时乘。iLeaf.w 是叶片全长、iShape.x 是宽长比，
     乘全长等于等比放大而形状不变；枝干长度和叶片挂点都不动，
     所以变大的叶子会盖住枝干一点——这就是「更蓬」的观感来源。
     不用重建模型：modelKey 只有 plant|aspect，拖滑轨是逐帧生效的。
     `|| 1` 是防线：settings 若从别处裸传进来，undefined 会让 length 变 NaN，
     整张叶片遮罩静默变空（同 §六 第 9 条摆动参数那条）。 */
  const zoom = state.settings.leafSize || 1;
  for (const leaf of branch.leaves) {
    if (leafCount >= MAX_LEAVES) break;
    const node = written.nodes[Math.min(leaf.at, written.nodes.length - 1)];
    const flutter = state.reduced ? 0 : Math.sin(state.windTime * leaf.rate + leaf.flutter)
      * (0.05 + 0.22 * Math.abs(branch.bend) * 6) * state.settings.wind;
    let angle = node[2] + (leaf.side === 0 ? leaf.tilt + 0.6 * flutter : leaf.side * (leaf.tilt + flutter));
    angle += wrapAngle(-Math.PI / 2 - angle) * leaf.droop * 0.35;
    const offset = leafCount * 4;
    const length = leaf.length * zoom;
    const distance = length * 0.55;
    model.leafData.set([node[0] + Math.cos(angle) * distance, node[1] + Math.sin(angle) * distance,
      angle, length], offset);
    model.leafShapeData.set([leaf.width, written.edge, written.opacity, 0], offset);
    leafCount += 1;
  }
  return leafCount;
}

function update(model, state) {
  const clouds = 0.25;
  const cloudWave = smooth((Math.sin(0.037 * state.windTime + 1.3) * Math.sin(0.023 * state.windTime) - 0.25) / 0.45);
  const cloudAmount = clouds > 0 ? cloudWave : 0;
  state.lightMod = (1 + 1.6 * clouds * cloudAmount) * (1 + 2.6 * (1 - state.intro));
  let leafCount = 0;
  let stemCount = 0;
  for (const branch of model.branches) {
    sway(branch, state);
    const written = writeBranch(model, branch, state, stemCount);
    stemCount = written.stemCount;
    leafCount = writeLeaves(model, branch, written, state, leafCount);
  }
  return lightState(model, state, leafCount, stemCount);
}

function lightState(model, state, leafCount, stemCount) {
  const scale = clamp(model.aspect / 1.5, 0.48, 1);
  const size = state.settings.windowSize * scale;
  const limit = model.aspect / 2 - 0.35 * size;
  return {
    sun: state.intro * (1 - 0.6 * 0.25 * smooth((Math.sin(0.037 * state.windTime + 1.3) * Math.sin(0.023 * state.windTime) - 0.25) / 0.45)),
    window: [clamp(0.68 * model.centroid.x, -Math.max(limit, 0), Math.max(limit, 0)),
      clamp(0.62 * model.centroid.y, -0.32, 0.32), size, (0.018 + 0.03 * state.settings.softness) * state.windowSoftness],
    leafCount, stemCount, elapsed: state.elapsed,
  };
}

G.welcomeLightGeometry = { create, update };
})(window.Garden);
