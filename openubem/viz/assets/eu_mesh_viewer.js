'use strict';

const GROUPS = ['outer_walls', 'inner_walls', 'floors', 'roofs', 'glass', 'frames'];
const OUTER = 0, INNER = 1, FLOORS = 2, ROOFS = 3, GLASS = 4, FRAMES = 5;

function decodeMesh(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const headLength = view.getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(bytes.subarray(4, 4 + headLength)));
  let at = 4 + headLength;
  const groups = header.totals.map(total => {
    const count = total * 9;
    const values = new Int16Array(count);
    const low = bytes.subarray(at, at + count);
    const high = bytes.subarray(at + count, at + 2 * count);
    let x = 0, y = 0, z = 0;
    for (let i = 0; i < count; i += 3) {
      x = (x + (low[i] | (high[i] << 8))) << 16 >> 16;
      y = (y + (low[i + 1] | (high[i + 1] << 8))) << 16 >> 16;
      z = (z + (low[i + 2] | (high[i + 2] << 8))) << 16 >> 16;
      values[i] = x;
      values[i + 1] = y;
      values[i + 2] = z;
    }
    at += 2 * count;
    return values;
  });
  const shorts = count => {
    const out = new Uint16Array(count);
    for (let i = 0; i < count; i += 1) out[i] = view.getUint16(at + 2 * i, true);
    at += 2 * count;
    return out;
  };
  const glassWindow = shorts(header.totals[GLASS]);
  const innerOther = shorts(header.totals[INNER]);
  const wallSurface = [shorts(header.totals[OUTER]), shorts(header.totals[INNER])];
  return { header, groups, glassWindow, innerOther, wallSurface, used: at };
}

function countMesh(data) {
  let glassAt = 0;
  return data.header.buildings.map(building => {
    const count = building.tris[GLASS];
    const windows = new Set(data.glassWindow.subarray(glassAt, glassAt + count)).size;
    glassAt += count;
    return {
      id: building.id,
      flats: building.zones.filter(zone => zone[1] >= 0).length,
      windows,
      zoneWindows: building.zones.reduce((sum, zone) => sum + zone[3], 0),
      triangles: building.tris.reduce((sum, n) => sum + n, 0),
    };
  });
}

const PASCAL_SITE = [[-15, -15], [15, -15], [15, 15], [-15, 15]];
const PASCAL_ZONE_COLOUR = '#3b82f6';
const PLANE_SLACK = 0.006;
const JOIN_SLACK = 0.004;

const toMm = value => Math.round(value * 1000) / 1000;

function loopArea(loop) {
  let sum = 0;
  loop.forEach(([x, z], i) => {
    const [nx, nz] = loop[(i + 1) % loop.length];
    sum += x * nz - nx * z;
  });
  return sum / 2;
}

function outlines(triangles) {
  const points = new Map();
  const edges = new Map();
  const key = point => {
    for (const [name, other] of points) if (Math.hypot(point[0] - other[0], point[1] - other[1]) <= JOIN_SLACK) return name;
    const name = `${point[0]},${point[1]}`;
    points.set(name, point);
    return name;
  };
  const rings = triangles.filter(triangle => Math.abs(loopArea(triangle)) >= 1e-9)
    .map(triangle => (loopArea(triangle) > 0 ? triangle : [triangle[0], triangle[2], triangle[1]]).map(key));
  const onEdge = (from, to) => {
    const [ax, az] = points.get(from), [bx, bz] = points.get(to);
    const dx = bx - ax, dz = bz - az, long = dx * dx + dz * dz;
    const found = [];
    points.forEach(([x, z], name) => {
      if (name === from || name === to) return;
      const t = ((x - ax) * dx + (z - az) * dz) / long;
      if (t > 0 && t < 1 && Math.hypot(x - ax - t * dx, z - az - t * dz) <= JOIN_SLACK) found.push([t, name]);
    });
    return [from, ...found.sort((a, b) => a[0] - b[0]).map(item => item[1]), to];
  };
  rings.forEach(ring => {
    if (new Set(ring).size < 3) return;
    ring.forEach((corner, i) => {
      const chain = onEdge(corner, ring[(i + 1) % 3]);
      for (let k = 0; k + 1 < chain.length; k += 1) {
        const from = chain[k], to = chain[k + 1];
        const back = `${to}|${from}`;
        if (edges.get(back)) edges.set(back, edges.get(back) - 1);
        else edges.set(`${from}|${to}`, (edges.get(`${from}|${to}`) || 0) + 1);
      }
    });
  });
  const next = new Map();
  edges.forEach((count, edge) => {
    const [from, to] = edge.split('|');
    for (let i = 0; i < count; i += 1) {
      if (!next.has(from)) next.set(from, []);
      next.get(from).push(to);
    }
  });
  const heading = (from, to) => Math.atan2(points.get(to)[1] - points.get(from)[1], points.get(to)[0] - points.get(from)[0]);
  const loops = [];
  next.forEach((list, start) => {
    while (list.length) {
      const loop = [start];
      let from = start;
      let to = list.pop();
      while (to !== start) {
        loop.push(to);
        const choices = next.get(to);
        if (!choices || !choices.length) break;
        const back = heading(to, from);
        const turn = goal => (back - heading(to, goal) + 4 * Math.PI) % (2 * Math.PI) || 2 * Math.PI;
        let best = 0;
        for (let i = 1; i < choices.length; i += 1) if (turn(choices[i]) < turn(choices[best])) best = i;
        from = to;
        to = choices.splice(best, 1)[0];
      }
      const ring = loop.map(name => points.get(name));
      if (ring.length > 2 && Math.abs(loopArea(ring)) >= 1e-4) loops.push(ring);
    }
  });
  const span = ring => [0, 1].map(axis => [Math.min(...ring.map(p => p[axis])), Math.max(...ring.map(p => p[axis]))]);
  const parts = loops.filter(ring => loopArea(ring) > 0)
    .sort((a, b) => loopArea(b) - loopArea(a))
    .map(ring => ({ polygon: ring, holes: [], span: span(ring) }));
  loops.filter(ring => loopArea(ring) < 0).forEach(hole => {
    const inside = span(hole);
    const host = parts.slice().reverse().find(part => [0, 1].every(axis => part.span[axis][0] <= inside[axis][0] && part.span[axis][1] >= inside[axis][1]));
    if (host) host.holes.push(hole);
  });
  return parts;
}

function pascalScene(data, index) {
  const { meta, buildings } = data.header;
  const building = buildings[index];
  const starts = [0, 0, 0, 0, 0, 0];
  for (let i = 0; i < index; i += 1) buildings[i].tris.forEach((count, g) => { starts[g] += count; });
  const scale = building.step / 1000;
  const [ox, oy, oz] = building.origin;
  const corner = (g, t, v) => {
    const raw = data.groups[g], at = t * 9 + v * 3;
    return [ox + raw[at] * scale, oz + raw[at + 2] * scale, -(oy + raw[at + 1] * scale)];
  };

  const low = [Infinity, Infinity], high = [-Infinity, -Infinity];
  [OUTER, FLOORS, ROOFS].forEach(g => {
    for (let t = starts[g]; t < starts[g] + building.tris[g]; t += 1) {
      for (let v = 0; v < 3; v += 1) {
        const [x, , z] = corner(g, t, v);
        low[0] = Math.min(low[0], x);
        low[1] = Math.min(low[1], z);
        high[0] = Math.max(high[0], x);
        high[1] = Math.max(high[1], z);
      }
    }
  });
  const middle = [toMm((low[0] + high[0]) / 2), toMm((low[1] + high[1]) / 2)];

  const triangle = (g, t) => {
    const p = [0, 1, 2].map(v => {
      const [x, y, z] = corner(g, t, v);
      return [x - middle[0], y, z - middle[1]];
    });
    const u = p[1].map((c, k) => c - p[0][k]), w = p[2].map((c, k) => c - p[0][k]);
    return { p, cross: [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]] };
  };
  const gather = (map, id, zone, g, t) => {
    if (!map.has(id)) map.set(id, { id, zone, group: g, points: [], area: 0, normal: [0, 0, 0] });
    const item = map.get(id);
    const { p, cross } = triangle(g, t);
    item.points.push(...p);
    item.area += Math.hypot(...cross) / 2;
    cross.forEach((c, k) => { item.normal[k] += c; });
  };

  const walls = new Map();
  const windows = new Map();
  const floors = building.zones.map(() => []);
  const floorLevel = building.zones.map(() => Infinity);
  const at = starts.slice();
  building.zones.forEach((zone, z) => {
    const counts = zone[4];
    [OUTER, INNER].forEach(g => {
      for (let t = at[g]; t < at[g] + counts[g]; t += 1) gather(walls, data.wallSurface[g][t], z, g, t);
    });
    for (let t = at[GLASS]; t < at[GLASS] + counts[GLASS]; t += 1) gather(windows, data.glassWindow[t], z, GLASS, t);
    for (let t = at[FLOORS]; t < at[FLOORS] + counts[FLOORS]; t += 1) {
      const { p } = triangle(FLOORS, t);
      floors[z].push(p.map(point => [toMm(point[0]), toMm(point[2])]));
      floorLevel[z] = Math.min(floorLevel[z], ...p.map(point => point[1]));
    }
    counts.forEach((count, g) => { at[g] += count; });
  });

  const extent = (item, frame) => {
    const u = item.points.map(p => p[0] * frame.along[0] + p[2] * frame.along[1]);
    const h = item.points.map(p => p[1]);
    return [Math.min(...u), Math.max(...u), Math.min(...h), Math.max(...h)];
  };
  const offset = (point, frame) => point[0] * frame.out[0] + point[2] * frame.out[1];

  walls.forEach(wall => {
    const flat = Math.hypot(wall.normal[0], wall.normal[2]);
    wall.windows = [];
    wall.vertical = flat > 0 && Math.abs(wall.normal[1]) <= 0.01 * flat;
    if (!wall.vertical) return;
    wall.out = [wall.normal[0] / flat, wall.normal[2] / flat];
    wall.along = [wall.out[1], -wall.out[0]];
    const offsets = wall.points.map(p => offset(p, wall));
    wall.depth = offsets.reduce((sum, d) => sum + d, 0) / offsets.length;
    wall.vertical = offsets.every(d => Math.abs(d - wall.depth) <= PLANE_SLACK);
    wall.box = extent(wall, wall);
  });

  const covers = (wall, spot) => {
    const u = spot[0] * wall.along[0] + spot[2] * wall.along[1];
    for (let i = 0; i < wall.points.length; i += 3) {
      const [a, b, c] = [0, 1, 2].map(k => {
        const p = wall.points[i + k];
        return [p[0] * wall.along[0] + p[2] * wall.along[1] - u, p[1] - spot[1]];
      });
      const sides = [a[0] * b[1] - a[1] * b[0], b[0] * c[1] - b[1] * c[0], c[0] * a[1] - c[1] * a[0]];
      if (sides.every(s => s > 1e-9) || sides.every(s => s < -1e-9)) return true;
    }
    return false;
  };

  const lost = [];
  const inset = meta.glass_cm / 100;
  windows.forEach(window => {
    let best = null;
    const spot = [0, 1, 2].map(k => (window.points[0][k] + window.points[1][k] + window.points[2][k]) / 3);
    walls.forEach(wall => {
      if (wall.zone !== window.zone || !wall.vertical) return;
      if (window.normal[0] * wall.out[0] + window.normal[2] * wall.out[1] <= 0) return;
      const miss = Math.max(...window.points.map(p => Math.abs(offset(p, wall) - wall.depth + inset)));
      if (miss > PLANE_SLACK) return;
      const box = extent(window, wall);
      const gap = Math.max(0, box[0] - wall.box[1], wall.box[0] - box[1]) + Math.max(0, box[2] - wall.box[3], wall.box[2] - box[3]);
      const shared = Math.max(0, Math.min(box[1], wall.box[1]) - Math.max(box[0], wall.box[0]))
        * Math.max(0, Math.min(box[3], wall.box[3]) - Math.max(box[2], wall.box[2]));
      if (gap > PLANE_SLACK) return;
      const solid = covers(wall, spot);
      const rank = !best ? -1 : Number(solid) - Number(best.solid) || (Math.abs(miss - best.miss) > 0.0015 ? miss - best.miss : best.shared - shared);
      if (rank < 0) best = { wall, box, shared, solid, miss };
    });
    if (!best) {
      lost.push({ window: window.id, why: 'no wall found for it' });
      return;
    }
    window.box = best.box;
    best.wall.windows.push(window);
  });

  const unwritten = [];
  walls.forEach(wall => {
    let why = wall.vertical ? null : 'not vertical';
    if (!why) {
      wall.windows.forEach(window => {
        const [u0, u1, h0, h1] = window.box;
        wall.box = [Math.min(wall.box[0], u0), Math.max(wall.box[1], u1), Math.min(wall.box[2], h0), Math.max(wall.box[3], h1)];
      });
      const length = wall.box[1] - wall.box[0], height = wall.box[3] - wall.box[2];
      const covered = wall.windows.reduce((sum, window) => sum + window.area, wall.area);
      if (length < 1e-3 || height < 1e-3) why = 'no length or no height';
      else if (Math.abs(covered - length * height) > 0.004 * (length + height) + 1e-4) why = 'not a rectangle';
    }
    wall.why = why;
    if (why) {
      unwritten.push({ surface: wall.id, why });
      wall.windows.forEach(window => lost.push({ window: window.id, why: 'its wall could not be written' }));
    }
  });

  const storeyOf = z => Math.max(0, building.zones[z][0]);
  const storeys = [...new Set(building.zones.map((zone, z) => storeyOf(z)))].sort((a, b) => a - b);
  const base = storeys.map(storey => {
    let found = Math.min(...building.zones.map((zone, z) => (storeyOf(z) === storey ? floorLevel[z] : Infinity)));
    if (found === Infinity) walls.forEach(wall => { if (storeyOf(wall.zone) === storey && wall.box) found = Math.min(found, wall.box[2]); });
    return toMm(found === Infinity ? 0 : found);
  });
  const height = storeys.map((storey, i) => {
    if (i + 1 < storeys.length) return toMm(base[i + 1] - base[i]);
    let top = base[i];
    walls.forEach(wall => { if (storeyOf(wall.zone) === storey && wall.box) top = Math.max(top, wall.box[3]); });
    return toMm(top - base[i]);
  });

  const nodes = {};
  const made = {};
  const add = (type, parent, fields) => {
    made[type] = (made[type] || 0) + 1;
    const id = `${type}_${String(made[type]).padStart(16, '0')}`;
    nodes[id] = { object: 'node', id, type, parentId: parent ? parent.id : null, visible: true, metadata: {}, ...fields };
    if (parent) parent.children.push(id);
    return nodes[id];
  };
  const site = add('site', null, { name: meta.name, polygon: { type: 'polygon', points: PASCAL_SITE }, children: [] });
  const house = add('building', site, { name: `Building ${building.id}`, children: [], position: [0, 0, 0], rotation: [0, 0, 0] });
  let ground = 0;
  const levels = storeys.map((storey, i) => {
    const node = add('level', house, {
      name: storey === 0 ? 'Ground floor' : `Floor ${storey}`, level: storey, height: height[i],
      baseElevation: toMm(base[i] - ground), children: [],
    });
    ground = base[i] + height[i];
    return node;
  });

  const bare = [];
  building.zones.forEach((zone, z) => {
    const i = storeys.indexOf(storeyOf(z));
    const parts = outlines(floors[z]);
    const flat = zone[1] >= 0 ? zone[1] + 1 : null;
    const name = flat === null ? 'Shared space' : `Flat ${flat}`;
    if (!parts.length) bare.push(name);
    const room = add('zone', levels[i], {
      name, polygon: parts.length ? parts[0].polygon : [], holes: parts.length ? parts[0].holes : [],
      color: PASCAL_ZONE_COLOUR, ceilingHeight: Math.max(0.1, height[i]),
      metadata: { flat, floorAreaM2: zone[2], floorPieces: parts.length },
    });
    parts.forEach(part => add('slab', levels[i], {
      polygon: part.polygon, holes: part.holes, holeMetadata: [], autoFromWalls: false,
      elevation: toMm(floorLevel[z] - base[i]), zoneIds: [room.id],
    }));
  });

  walls.forEach(wall => {
    if (wall.why) return;
    const i = storeys.indexOf(storeyOf(wall.zone));
    const [u0, u1, h0, h1] = wall.box;
    const point = u => [toMm(wall.along[0] * u + wall.out[0] * wall.depth), toMm(wall.along[1] * u + wall.out[1] * wall.depth)];
    const lift = toMm(h0 - base[i]);
    const node = add('wall', levels[i], {
      start: point(u0), end: point(u1), height: toMm(h1 - h0), children: [],
      ...(Math.abs(lift) > PLANE_SLACK ? { supportOffset: lift } : {}),
      metadata: { between: wall.group === INNER ? 'two spaces of this building' : 'this building and outside or a neighbour' },
    });
    wall.windows.forEach(window => {
      const [a, b, c, d] = window.box;
      if (Math.abs(window.area - (b - a) * (d - c)) > 0.004 * (b - a + d - c) + 1e-4) {
        lost.push({ window: window.id, why: 'not a rectangle' });
        return;
      }
      add('window', node, {
        wallId: node.id, position: [toMm((a + b) / 2 - u0), toMm((c + d) / 2 - h0), 0], rotation: [0, 0, 0],
        width: toMm(b - a), height: toMm(d - c),
      });
    });
  });

  const report = { walls: walls.size, windows: windows.size, unwritten, lost, bare };
  house.metadata = {
    record: building.id,
    madeFrom: 'the building model that was simulated',
    roof: 'not in this file',
    wallThickness: 'not in the model, Pascal uses its own default',
    centreFromPageCentreM: { east: middle[0], north: toMm(-middle[1]) },
    wallsNotWritten: unwritten,
    windowsNotWritten: lost,
    spacesWithoutOutline: bare,
  };
  return { scene: { nodes, rootNodeIds: [site.id] }, report };
}

if (typeof module !== 'undefined') module.exports = { decodeMesh, countMesh, pascalScene, GROUPS };

async function main() {
  const $ = id => document.getElementById(id);

  async function inflate(id) {
    const binary = atob($(id).textContent);
    const packed = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) packed[i] = binary.charCodeAt(i);
    const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }
  const asModule = source => URL.createObjectURL(new Blob([source], { type: 'text/javascript' }));
  const coreUrl = asModule(await inflate('three-core'));
  const source = new TextDecoder().decode(await inflate('three-module')).replaceAll('./three.core.js', coreUrl);
  const THREE = await import(asModule(source));
  const data = decodeMesh(await inflate('mesh'));
  const { meta, buildings, blocks, totals } = data.header;

  const COLOURS = ['#e2d6c0', '#f4efe4', '#c2ab8b', '#a06a55', '#3f6f9c', '#faf8f2'];
  const PICKED = { [OUTER]: '#f2cf72', [ROOFS]: '#c9824f' };
  const FLAT_COLOUR = '#00a3a3';
  const SEE_INNER = '#b0763a';
  const BLOCK_COLOUR = '#98a0a9';
  const BLOCK_PICKED = '#7690bd';
  const RAMP = [[255, 224, 138], [253, 174, 78], [238, 108, 50], [196, 46, 48], [118, 16, 68]];

  const nice = (value, digits = 0) => value.toLocaleString('en-GB', { maximumFractionDigits: digits });
  const escape = text => String(text).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const shortId = id => id.replace(`${meta.site.split('-').slice(0, 2).join('-')}-`, '')
    .replace(/^(way|relation)\//, '').replace(/^BATIMENT0*/, '').replace(/_part(\d+)$/, (all, n) => `, part ${Number(n) + 1}`);
  const floorName = storey => (storey <= 0 ? 'Ground floor' : `Floor ${storey}`);
  const plural = (n, word) => `${nice(n)} ${word}${n === 1 ? '' : 's'}`;

  const heats = buildings.map(b => b.heat).filter(v => v !== null).sort((a, b) => a - b);
  const heatLow = heats.length ? heats[Math.floor(0.02 * (heats.length - 1))] : 0;
  const heatHigh = heats.length ? heats[Math.ceil(0.98 * (heats.length - 1))] : 1;
  function heatColour(value) {
    if (value === null) return [152, 160, 169];
    const t = Math.min(1, Math.max(0, (value - heatLow) / Math.max(1e-9, heatHigh - heatLow))) * (RAMP.length - 1);
    const i = Math.min(RAMP.length - 2, Math.floor(t));
    return RAMP[i].map((c, k) => Math.round(c + (RAMP[i + 1][k] - c) * (t - i)));
  }

  const positions = totals.map(n => new Float32Array(n * 9));
  const normals = totals.map(n => new Int8Array(n * 9));
  const tags = totals.map(n => new Uint16Array(n * 6));
  const storeys = totals.map(n => new Uint8Array(n));
  const owners = totals.map(n => new Uint16Array(n));
  const offsets = [0, 0, 0, 0, 0, 0];

  buildings.forEach((building, index) => {
    const [ox, oy, oz] = building.origin;
    const scale = building.step / 1000;
    building.index = index;
    building.start = offsets.slice();
    building.levels = Math.max(1, ...building.zones.map(zone => zone[0] + 1));
    building.box = new THREE.Box3();
    building.ranges = building.zones.map(() => []);
    const point = new THREE.Vector3();
    for (let g = 0; g < 6; g += 1) {
      const raw = data.groups[g], out = positions[g];
      const first = offsets[g];
      for (let v = first * 9; v < (first + building.tris[g]) * 9; v += 3) {
        out[v] = ox + raw[v] * scale;
        out[v + 1] = oz + raw[v + 2] * scale;
        out[v + 2] = -(oy + raw[v + 1] * scale);
        if (g === OUTER || g === ROOFS || g === FLOORS) building.box.expandByPoint(point.set(out[v], out[v + 1], out[v + 2]));
      }
      let t = first;
      building.zones.forEach((zone, z) => {
        const count = zone[4][g];
        const storey = Math.max(0, zone[0]);
        building.ranges[z][g] = [t, count];
        for (let k = t; k < t + count; k += 1) {
          storeys[g][k] = storey;
          owners[g][k] = z;
          for (let c = 0; c < 3; c += 1) {
            tags[g][k * 6 + 2 * c] = index;
            tags[g][k * 6 + 2 * c + 1] = storey;
          }
        }
        t += count;
      });
      offsets[g] += building.tris[g];
    }
  });

  for (let g = 0; g < 6; g += 1) {
    const p = positions[g];
    for (let t = 0; t < totals[g]; t += 1) {
      const a = t * 9;
      const ux = p[a + 3] - p[a], uy = p[a + 4] - p[a + 1], uz = p[a + 5] - p[a + 2];
      const vx = p[a + 6] - p[a], vy = p[a + 7] - p[a + 1], vz = p[a + 8] - p[a + 2];
      let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      if (g === FLOORS && ny < 0) {
        for (let c = 0; c < 3; c += 1) {
          const keep = p[a + 3 + c];
          p[a + 3 + c] = p[a + 6 + c];
          p[a + 6 + c] = keep;
        }
        nx = -nx;
        ny = -ny;
        nz = -nz;
      }
      const length = Math.hypot(nx, ny, nz) || 1;
      for (let c = 0; c < 3; c += 1) {
        normals[g][a + 3 * c] = Math.round((127 * nx) / length);
        normals[g][a + 3 * c + 1] = Math.round((127 * ny) / length);
        normals[g][a + 3 * c + 2] = Math.round((127 * nz) / length);
      }
    }
  }

  const canvas = $('view');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#cfdde9');
  const camera = new THREE.PerspectiveCamera(38, 1, 1, 30000);
  scene.add(new THREE.HemisphereLight('#e4eeff', '#8d8272', 1.55));
  const sun = new THREE.DirectionalLight('#fff0d8', 2.3);
  const sunDirection = new THREE.Vector3(-0.45, 0.72, 0.53).normalize();
  const small = Math.min(window.innerWidth, window.innerHeight) < 700;
  sun.castShadow = true;
  sun.shadow.mapSize.setScalar(small ? 2048 : 4096);
  sun.shadow.radius = 2.5;
  sun.shadow.bias = -0.0002;
  scene.add(sun, sun.target);

  const extent = new THREE.Box3();
  buildings.forEach(b => extent.union(b.box));
  blocks.forEach(block => {
    block.box = new THREE.Box3();
    block.rings[0].forEach(([x, y]) => {
      block.box.expandByPoint(new THREE.Vector3(x, 0, -y));
      block.box.expandByPoint(new THREE.Vector3(x, block.height, -y));
    });
    extent.union(block.box);
  });
  const span = Math.max(extent.max.x - extent.min.x, extent.max.z - extent.min.z, 50);

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(span * 30, span * 30),
    new THREE.MeshStandardMaterial({ color: '#c9c7bd', roughness: 1 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.15;
  ground.receiveShadow = true;
  scene.add(ground);

  const heatData = new Uint8Array(1024 * Math.max(1, Math.ceil(buildings.length / 1024)) * 4);
  buildings.forEach((b, i) => heatData.set([...heatColour(b.heat), 255], i * 4));
  const heatTexture = new THREE.DataTexture(heatData, 1024, heatData.length / 4096);
  heatTexture.colorSpace = THREE.SRGBColorSpace;
  heatTexture.needsUpdate = true;

  const shared = { uHide: { value: -1 }, uStoreys: { value: 999 }, uHeat: { value: heatTexture }, uHeatOn: { value: 0 } };
  const patchMerged = (material, tint) => {
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, shared, { uTint: { value: tint } });
      shader.vertexShader = 'attribute vec2 aTag;\nuniform float uHide;\nuniform float uStoreys;\nuniform sampler2D uHeat;\nvarying vec3 vHeat;\n'
        + shader.vertexShader.replace('#include <project_vertex>', `#include <project_vertex>
          int heatAt = int(aTag.x + 0.5);
          vHeat = texelFetch(uHeat, ivec2(heatAt % 1024, heatAt / 1024), 0).rgb;
          if (abs(aTag.x - uHide) < 0.5 || aTag.y + 0.5 > uStoreys) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);`);
      shader.fragmentShader = 'uniform float uHeatOn;\nuniform float uTint;\nvarying vec3 vHeat;\n'
        + shader.fragmentShader.replace('#include <color_fragment>', '#include <color_fragment>\ndiffuseColor.rgb = mix(diffuseColor.rgb, vHeat * uTint, uHeatOn);');
    };
    return material;
  };
  const TINT = [1, 1.25, 0.75, 0.55, 0.08, 1.15];
  const surfaceLook = g => ({ side: THREE.DoubleSide, roughness: g === GLASS ? 0.18 : 0.9, metalness: g === GLASS ? 0.35 : 0,
    polygonOffset: g === INNER, polygonOffsetFactor: 2, polygonOffsetUnits: 8 });
  const depth = patchMerged(new THREE.MeshDepthMaterial(), 1);

  const merged = GROUPS.map((name, g) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions[g], 3));
    geometry.setAttribute('normal', new THREE.BufferAttribute(normals[g], 3, true));
    geometry.setAttribute('aTag', new THREE.BufferAttribute(tags[g], 2));
    const material = patchMerged(new THREE.MeshStandardMaterial({ color: COLOURS[g], ...surfaceLook(g) }), TINT[g]);
    const mesh = new THREE.Mesh(geometry, material);
    mesh.frustumCulled = false;
    mesh.customDepthMaterial = depth;
    scene.add(mesh);
    return mesh;
  });

  const blockPositions = [];
  const blockNormals = [];
  blocks.forEach(block => {
    const rings = block.rings.map((ring, i) => {
      const points = ring.map(([x, y]) => new THREE.Vector2(x, y));
      if (THREE.ShapeUtils.isClockWise(points) === (i === 0)) points.reverse();
      return points;
    });
    block.first = blockPositions.length / 3;
    const corner = (p, z, n) => {
      blockPositions.push(p.x, z, -p.y);
      blockNormals.push(...n);
    };
    const all = rings.flat();
    const faces = THREE.ShapeUtils.triangulateShape(rings[0].slice(), rings.slice(1).map(r => r.slice()));
    faces.forEach(face => {
      const [a, b, c] = face.map(i => all[i]);
      const up = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x) > 0;
      (up ? [a, b, c] : [a, c, b]).forEach(p => corner(p, block.height, [0, 1, 0]));
    });
    rings.forEach(ring => ring.forEach((a, i) => {
      const b = ring[(i + 1) % ring.length];
      const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      const n = [(b.y - a.y) / length, 0, (b.x - a.x) / length];
      corner(a, 0, n);
      corner(b, 0, n);
      corner(b, block.height, n);
      corner(a, 0, n);
      corner(b, block.height, n);
      corner(a, block.height, n);
    }));
    block.count = blockPositions.length / 3 - block.first;
  });
  const blockColours = new Float32Array(blockPositions.length);
  const blockGeometry = new THREE.BufferGeometry();
  blockGeometry.setAttribute('position', new THREE.Float32BufferAttribute(blockPositions, 3));
  blockGeometry.setAttribute('normal', new THREE.Float32BufferAttribute(blockNormals, 3));
  blockGeometry.setAttribute('color', new THREE.BufferAttribute(blockColours, 3));
  const flatten = { value: 0 };
  const skipFrom = { value: 0 };
  const skipTo = { value: 0 };
  const patchBlocks = (material, skips = true) => {
    material.onBeforeCompile = shader => {
      shader.uniforms.uFlat = flatten;
      shader.uniforms.uFrom = skips ? skipFrom : { value: 0 };
      shader.uniforms.uTo = skips ? skipTo : { value: 0 };
      shader.vertexShader = 'uniform float uFlat;\nuniform int uFrom;\nuniform int uTo;\n' + shader.vertexShader
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nif (uFlat > 0.5) transformed.y = min(transformed.y, 0.3);')
        .replace('#include <project_vertex>', '#include <project_vertex>\nif (gl_VertexID >= uFrom && gl_VertexID < uTo) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);');
    };
    return material;
  };
  const blockMesh = new THREE.Mesh(blockGeometry, patchBlocks(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.95, side: THREE.DoubleSide })));
  blockMesh.customDepthMaterial = patchBlocks(new THREE.MeshDepthMaterial());
  blockMesh.frustumCulled = false;
  blockMesh.receiveShadow = true;
  scene.add(blockMesh);
  const chosenBlock = new THREE.Mesh(new THREE.BufferGeometry(),
    patchBlocks(new THREE.MeshStandardMaterial({ color: BLOCK_PICKED, roughness: 0.95, side: THREE.DoubleSide }), false));
  chosenBlock.customDepthMaterial = patchBlocks(new THREE.MeshDepthMaterial(), false);
  chosenBlock.frustumCulled = false;
  chosenBlock.receiveShadow = true;
  chosenBlock.castShadow = true;
  chosenBlock.visible = false;
  scene.add(chosenBlock);

  const detail = new THREE.Group();
  const detailMeshes = GROUPS.map((name, g) => {
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial({ vertexColors: true, ...surfaceLook(g) }));
    mesh.frustumCulled = false;
    detail.add(mesh);
    return mesh;
  });
  const edges = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: '#4a4438', transparent: true, opacity: 0.55 }));
  edges.frustumCulled = false;
  detail.add(edges);
  scene.add(detail);

  const state = { look: 'solid', picked: null, flat: null, allFloors: 999, ownFloors: 999, showBlocks: true };
  const cityLevels = Math.max(1, ...buildings.map(b => b.levels));
  state.allFloors = cityLevels;

  function inFlat(building, g, t, flat) {
    if (flat === null) return false;
    const zone = owners[g][t];
    if (zone === flat) return true;
    return g === INNER && data.innerOther[t] === flat;
  }

  function buildDetail() {
    const building = state.picked && state.picked.kind === 'building' ? state.picked.item : null;
    detail.visible = building !== null;
    if (!building) return;
    const see = state.look === 'see';
    const heat = state.look === 'heat' ? heatColour(building.heat) : null;
    const lines = [];
    const colour = new THREE.Color();
    for (let g = 0; g < 6; g += 1) {
      const list = [];
      building.ranges.forEach(range => {
        const [first, count] = range[g];
        for (let t = first; t < first + count; t += 1) if (storeys[g][t] < state.ownFloors) list.push(t);
      });
      const p = new Float32Array(list.length * 9);
      const n = new Int8Array(list.length * 9);
      const c = new Float32Array(list.length * 12);
      list.forEach((t, k) => {
        p.set(positions[g].subarray(t * 9, t * 9 + 9), k * 9);
        n.set(normals[g].subarray(t * 9, t * 9 + 9), k * 9);
        const chosen = inFlat(building, g, t, state.flat);
        if (chosen && g !== GLASS) colour.set(FLAT_COLOUR);
        else if (heat && g !== GLASS) colour.setRGB(heat[0] / 255, heat[1] / 255, heat[2] / 255, THREE.SRGBColorSpace).multiplyScalar(TINT[g]);
        else colour.set(see && g === INNER ? SEE_INNER : !see && PICKED[g] ? PICKED[g] : COLOURS[g]);
        let alpha = 1;
        if (see) alpha = [chosen ? 0.4 : 0.12, chosen ? 0.75 : 0.55, chosen ? 0.92 : 0.14, 0.06, 0.6, chosen ? 0.9 : 0.35][g];
        for (let v = 0; v < 3; v += 1) c.set([colour.r, colour.g, colour.b, alpha], k * 12 + v * 4);
      });
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.BufferAttribute(p, 3));
      geometry.setAttribute('normal', new THREE.BufferAttribute(n, 3, true));
      geometry.setAttribute('color', new THREE.BufferAttribute(c, 4));
      const mesh = detailMeshes[g];
      mesh.geometry.dispose();
      mesh.geometry = geometry;
      if (mesh.material.transparent !== see) {
        mesh.material.transparent = see;
        mesh.material.depthWrite = !see;
        mesh.material.needsUpdate = true;
      }
      mesh.renderOrder = see ? 3 : 0;
      mesh.castShadow = !see && (g === OUTER || g === ROOFS || g === INNER || g === FLOORS);
      mesh.receiveShadow = !see && (g === OUTER || g === ROOFS || g === FLOORS);
      if (see && (g === INNER || g === FLOORS) && list.length) {
        const outline = new THREE.EdgesGeometry(geometry, 25);
        lines.push(...outline.getAttribute('position').array);
        outline.dispose();
      }
    }
    edges.geometry.dispose();
    edges.geometry = new THREE.BufferGeometry();
    edges.geometry.setAttribute('position', new THREE.Float32BufferAttribute(lines, 3));
    edges.visible = see;
    edges.renderOrder = 4;
  }

  function ghostly(material, on, opacity) {
    if (material.transparent !== on) {
      material.transparent = on;
      material.depthWrite = !on;
      material.needsUpdate = true;
    }
    material.opacity = on ? opacity : 1;
  }

  for (let v = 0; v < blockColours.length / 3; v += 1) {
    const colour = new THREE.Color(BLOCK_COLOUR);
    blockColours.set([colour.r, colour.g, colour.b], v * 3);
  }

  function showChosenBlock() {
    const block = state.picked && state.picked.kind === 'block' ? state.picked.item : null;
    chosenBlock.visible = block !== null && state.showBlocks;
    skipFrom.value = block ? block.first : 0;
    skipTo.value = block ? block.first + block.count : 0;
    if (!block) return;
    const geometry = new THREE.BufferGeometry();
    for (const [name, values] of [['position', blockPositions], ['normal', blockNormals]]) {
      geometry.setAttribute(name, new THREE.Float32BufferAttribute(values.slice(block.first * 3, (block.first + block.count) * 3), 3));
    }
    chosenBlock.geometry.dispose();
    chosenBlock.geometry = geometry;
  }

  function refresh() {
    const building = state.picked && state.picked.kind === 'building' ? state.picked.item : null;
    const see = state.look === 'see';
    const faded = state.picked !== null;
    shared.uHide.value = building ? building.index : -1;
    shared.uStoreys.value = building || state.allFloors >= cityLevels ? 999 : state.allFloors;
    shared.uHeatOn.value = state.look === 'heat' ? 1 : 0;
    flatten.value = shared.uStoreys.value < 999 ? 1 : 0;
    merged.forEach((mesh, g) => {
      const shell = g === OUTER || g === ROOFS;
      if (shell) ghostly(mesh.material, see || faded, faded ? 0.09 : 0.2);
      mesh.renderOrder = (see || faded) && shell ? 1 : 0;
      mesh.visible = !(see && g === FRAMES) && !(faded && !shell);
      mesh.castShadow = !(see && shell) && !faded && (shell || g === INNER || g === FLOORS);
      mesh.receiveShadow = !see && !faded && (shell || g === FLOORS);
    });
    ghostly(blockMesh.material, see || faded, faded ? 0.12 : 0.4);
    blockMesh.visible = state.showBlocks;
    blockMesh.renderOrder = see || faded ? 2 : 0;
    blockMesh.castShadow = !see && !faded;
    showChosenBlock();
    buildDetail();
    renderer.shadowMap.needsUpdate = true;
    writeLegend();
    writeSlider();
    draw();
  }

  const view = { target: new THREE.Vector3(), azimuth: 0.3, elevation: 0.82, distance: span };
  let flight = null;
  let pending = false;
  let settle = 0;
  const shadowFit = { half: 0, x: 0, z: 0 };

  function freeArea() {
    const w = window.innerWidth, h = window.innerHeight;
    const open = !$('panel').hidden;
    if (w <= 700) {
      const top = Math.min($('card').offsetHeight + 6, h * 0.36);
      const bottom = open ? h - $('panel').offsetHeight - 8 : h;
      return { w, h, left: 0, right: w, top, bottom };
    }
    return { w, h, left: 312, right: open ? w - 342 : w, top: 0, bottom: h };
  }

  function place(at) {
    const flatRadius = Math.cos(at.elevation) * at.distance;
    camera.position.set(
      at.target.x + flatRadius * Math.sin(at.azimuth),
      at.target.y + Math.sin(at.elevation) * at.distance,
      at.target.z + flatRadius * Math.cos(at.azimuth),
    );
    camera.near = Math.max(0.5, at.distance * 0.03);
    camera.far = at.distance + span * 14 + 500;
    camera.lookAt(at.target);
    const area = freeArea();
    camera.aspect = area.w / area.h;
    camera.setViewOffset(area.w, area.h, area.w / 2 - (area.left + area.right) / 2, area.h / 2 - (area.top + area.bottom) / 2, area.w, area.h);
    camera.updateMatrixWorld();
  }

  function fitDistance(points, target, azimuth, elevation) {
    const area = freeArea();
    const cx = (area.left + area.right) / area.w - 1;
    const cy = 1 - (area.top + area.bottom) / area.h;
    const limitX = (area.w <= 700 ? 0.97 : 0.9) * (area.right - area.left) / area.w;
    const limitY = 0.88 * (area.bottom - area.top) / area.h;
    let near = 10, far = span * 12;
    const probe = new THREE.Vector3();
    for (let i = 0; i < 24; i += 1) {
      const middle = (near + far) / 2;
      place({ target, azimuth, elevation, distance: middle });
      const inside = points.every(point => {
        probe.copy(point).project(camera);
        return probe.z < 1 && Math.abs(probe.x - cx) <= limitX && Math.abs(probe.y - cy) <= limitY;
      });
      if (inside) far = middle;
      else near = middle;
    }
    return far;
  }

  function corners(box) {
    const out = [];
    for (let i = 0; i < 8; i += 1) out.push(new THREE.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z));
    return out;
  }

  function homeView() {
    const points = [];
    buildings.concat(blocks).forEach(item => points.push(...corners(item.box)));
    const azimuth = 0.3, elevation = window.innerWidth <= 700 ? 1.0 : 0.82;
    const target = extent.getCenter(new THREE.Vector3()).setY(0);
    const flip = window.innerWidth < window.innerHeight * 0.75 ? Math.PI / 2 : 0;
    return { target, azimuth: azimuth + flip, elevation, distance: fitDistance(points, target, azimuth + flip, elevation) };
  }

  function fly(goal) {
    const turn = ((goal.azimuth - view.azimuth + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
    flight = { from: { ...view, target: view.target.clone() }, goal, turn, start: performance.now() };
    draw();
  }

  function fitShadows() {
    const half = Math.min(span * 0.8, Math.max(35, view.distance * 0.55));
    const moved = Math.hypot(view.target.x - shadowFit.x, view.target.z - shadowFit.z);
    if (shadowFit.half && Math.abs(half - shadowFit.half) < 0.08 * half && moved < 0.08 * half) return;
    Object.assign(shadowFit, { half, x: view.target.x, z: view.target.z });
    sun.target.position.copy(view.target);
    sun.position.copy(view.target).addScaledVector(sunDirection, half * 3 + 150);
    const lens = sun.shadow.camera;
    lens.left = -half;
    lens.right = half;
    lens.top = half;
    lens.bottom = -half;
    lens.near = 10;
    lens.far = half * 6 + 400;
    lens.updateProjectionMatrix();
    sun.shadow.normalBias = Math.max(0.04, (2 * half / sun.shadow.mapSize.x) * 1.4);
    renderer.shadowMap.needsUpdate = true;
    draw();
  }

  function frame(now) {
    pending = false;
    if (flight) {
      const t = Math.min(1, Math.max(0, (now - flight.start) / 900));
      const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      const { from, goal, turn } = flight;
      view.target.lerpVectors(from.target, goal.target, e);
      view.azimuth = from.azimuth + turn * e;
      view.elevation = from.elevation + (goal.elevation - from.elevation) * e;
      view.distance = from.distance * Math.pow(goal.distance / from.distance, e);
      if (t >= 1) flight = null;
      else draw();
    }
    place(view);
    renderer.render(scene, camera);
    clearTimeout(settle);
    settle = setTimeout(fitShadows, 120);
  }

  function draw() {
    if (!pending) {
      pending = true;
      requestAnimationFrame(frame);
    }
  }

  const raycaster = new THREE.Raycaster();
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), hit = new THREE.Vector3();

  function hitTriangle(array, offset, best) {
    a.fromArray(array, offset);
    b.fromArray(array, offset + 3);
    c.fromArray(array, offset + 6);
    if (!raycaster.ray.intersectTriangle(a, b, c, false, hit)) return best;
    return Math.min(best, raycaster.ray.origin.distanceTo(hit));
  }

  function pick(x, y) {
    raycaster.setFromCamera(new THREE.Vector2((x / window.innerWidth) * 2 - 1, 1 - (y / window.innerHeight) * 2), camera);
    const candidates = [];
    const enter = new THREE.Vector3();
    buildings.forEach(item => {
      if (raycaster.ray.intersectBox(item.box, enter)) candidates.push({ kind: 'building', item, near: raycaster.ray.origin.distanceTo(enter) });
    });
    if (state.showBlocks) blocks.forEach(item => {
      if (raycaster.ray.intersectBox(item.box, enter)) candidates.push({ kind: 'block', item, near: raycaster.ray.origin.distanceTo(enter) });
    });
    const first = state.picked ? state.picked.item : null;
    candidates.sort((p, q) => (q.item === first) - (p.item === first) || p.near - q.near);
    let found = null;
    for (const candidate of candidates) {
      if (found && (found.item === first || candidate.near > found.distance)) break;
      const item = candidate.item;
      let best = Infinity, zone = null;
      if (candidate.kind === 'block') {
        const array = blockPositions;
        const low = flatten.value > 0.5;
        for (let v = item.first; v < item.first + item.count; v += 3) {
          a.fromArray(array, v * 3);
          b.fromArray(array, v * 3 + 3);
          c.fromArray(array, v * 3 + 6);
          if (low) [a, b, c].forEach(p => { p.y = Math.min(p.y, 0.3); });
          if (raycaster.ray.intersectTriangle(a, b, c, false, hit)) best = Math.min(best, raycaster.ray.origin.distanceTo(hit));
        }
      } else {
        const own = state.picked && state.picked.item === item;
        const limit = own ? state.ownFloors : shared.uStoreys.value;
        for (let g = 0; g < 5; g += 1) {
          const end = item.start[g] + item.tris[g];
          for (let t = item.start[g]; t < end; t += 1) {
            if (storeys[g][t] >= limit) continue;
            const next = hitTriangle(positions[g], t * 9, best);
            if (next < best) {
              best = next;
              zone = owners[g][t];
            }
          }
        }
      }
      if (best < Infinity && (!found || best < found.distance || item === first)) found = { kind: candidate.kind, item, zone, distance: best };
    }
    return found;
  }

  function writeSlider() {
    const building = state.picked && state.picked.kind === 'building' ? state.picked.item : null;
    const levels = building ? building.levels : cityLevels;
    const value = Math.min(levels, building ? state.ownFloors : state.allFloors);
    const slider = $('floors');
    slider.max = levels;
    slider.value = value;
    slider.disabled = levels < 2 || (state.picked !== null && !building);
    const shown = value >= levels ? 'all' : value === 1 ? 'ground floor only' : `ground floor to floor ${value - 1}`;
    $('floorsLabel').textContent = `Floors shown${building ? ' in this building' : ''}: ${shown}`;
  }

  function writeLegend() {
    let out = '';
    if (state.look === 'heat') {
      const stops = RAMP.map(rgb => `rgb(${rgb.join(',')})`).join(',');
      out += `<div>Heating use (kWh per m² a year)</div><div class="ramp" style="background:linear-gradient(90deg,${stops})"></div>`
        + `<div class="ends"><span>${nice(heatLow)} or less</span><span>${nice(heatHigh)} or more</span></div>`;
    }
    const unsure = blocks.some(block => block.kind === 'not_confirmed') ? ', or model not confirmed' : '';
    out += `<div class="key"><i style="background:${BLOCK_COLOUR}"></i>Grey block: not simulated${unsure}</div>`;
    if (state.flat !== null) out += `<div class="key"><i style="background:${FLAT_COLOUR}"></i>Chosen flat</div>`;
    $('legend').innerHTML = out;
  }

  const facts = rows => `<dl>${rows.filter(row => row[1] !== null).map(row => `<dt>${row[0]}</dt><dd>${row[1]}</dd>`).join('')}</dl>`;
  const heatText = value => (value === null ? 'not available' : `${nice(value)} kWh per m² a year`);

  const areaText = (value, digits) => (value > 0 ? `${nice(value, digits)} m²` : 'area not in the model');

  function heightRows(item, recorded) {
    const drawn = item.box.max.y - item.box.min.y;
    if (item.height !== null && Math.abs(drawn - item.height) <= 1) return [['Height', recorded]];
    return [['Height in the model', `${nice(drawn, 1)} m`], ['Height in records', recorded]];
  }

  function zoneTitle(zone) {
    return zone[1] >= 0 ? `Flat ${zone[1] + 1}` : 'Shared space';
  }

  function writePanel() {
    const picked = state.picked;
    $('panel').hidden = !picked;
    $('panel').classList.toggle('short', !!picked && picked.kind === 'block');
    document.body.classList.toggle('picked', !!picked);
    if (!picked) return;
    const item = picked.item;
    const height = item.height === null ? null : `${nice(item.height, 1)} m, ${escape(item.height_note)}`;
    const ground = item.footprint === null ? null : `${nice(item.footprint)} m²`;
    let head = `<h2>Building ${escape(shortId(item.id))}</h2>`;
    if (picked.kind === 'block') {
      const title = item.kind === 'not_confirmed' ? 'Model not confirmed' : 'Not simulated';
      head += `<div class="muted">Building record ${escape(item.id)}</div><p class="big">${title}</p><p>${escape(item.why)}</p>`;
      head += facts([['Height', height], ['Floors', item.floors], ['Ground area', ground], ['Built', item.year]]);
      $('head').innerHTML = head;
      $('list').innerHTML = '';
      return;
    }
    const flats = item.zones.filter(zone => zone[1] >= 0).length;
    const windows = item.zones.reduce((sum, zone) => sum + zone[3], 0);
    head += `<div class="muted">Building record ${escape(item.id)}</div>`;
    head += item.heat === null
      ? '<p>Heating use: not available</p>'
      : `<div><span class="big">${nice(item.heat)}</span> kWh per m² a year</div><div class="muted">Heating use, whole building</div>`;
    head += facts([['Flats', nice(flats)], ['Floors', item.levels], ['Windows', nice(windows)],
      ['Heated area', item.area === null ? null : `${nice(item.area)} m²`], ...heightRows(item, height), ['Ground area', ground], ['Built', item.year]]);
    $('head').innerHTML = head;

    let list = '';
    if (state.flat !== null) {
      const zone = item.zones[state.flat];
      list += `<div id="flat"><b>${floorName(zone[0])}, ${zoneTitle(zone).toLowerCase()}</b>`
        + facts([['Floor area', areaText(zone[2], 1)], ['Windows', nice(zone[3])], ['Heating use', heatText(item.heat)]])
        + '<div class="muted">The heating figure is for the whole building. Results are not split by flat.</div></div>';
    }
    list += '<p><button id="pascal">Save for Pascal</button></p>'
      + '<div class="muted" id="pascalNote">Saves this building as one file for Pascal, a 3D building editor.</div>';
    const order = item.zones.map((zone, z) => z).sort((p, q) => item.zones[p][0] - item.zones[q][0] || item.zones[p][1] - item.zones[q][1]);
    let storey = null;
    order.forEach(z => {
      const zone = item.zones[z];
      if (zone[0] !== storey) {
        storey = zone[0];
        list += `<h3>${floorName(storey)}</h3>`;
      }
      list += `<button class="flat${z === state.flat ? ' on' : ''}" data-zone="${z}"><span>${zoneTitle(zone)}</span><span>${areaText(zone[2], 0)} · ${plural(zone[3], 'window')}</span></button>`;
    });
    $('list').innerHTML = list;
  }

  function chooseFlat(zone, cut = false) {
    const building = state.picked.item;
    state.flat = zone;
    const top = Math.max(0, building.zones[zone][0]) + 1;
    state.ownFloors = cut && state.look !== 'see' ? top : Math.max(state.ownFloors, top);
    writePanel();
    $('list').scrollTop = 0;
    refresh();
  }

  function select(kind, item) {
    state.picked = { kind, item };
    state.flat = null;
    state.ownFloors = kind === 'building' ? item.levels : 999;
    writePanel();
    refresh();
    const target = item.box.getCenter(new THREE.Vector3());
    const elevation = window.innerWidth <= 700 ? 1.0 : 0.86;
    const distance = Math.max(45, fitDistance(corners(item.box), target, view.azimuth, elevation) * 1.05);
    fly({ target, azimuth: view.azimuth, elevation, distance });
  }

  function clear() {
    state.picked = null;
    state.flat = null;
    writePanel();
    refresh();
  }

  document.querySelectorAll('[data-look]').forEach(button => button.addEventListener('click', () => {
    state.look = button.dataset.look;
    document.querySelectorAll('[data-look]').forEach(other => other.classList.toggle('on', other === button));
    refresh();
  }));
  $('floors').addEventListener('input', event => {
    const value = Number(event.target.value);
    if (state.picked && state.picked.kind === 'building') {
      state.ownFloors = value;
      if (state.flat !== null && state.picked.item.zones[state.flat][0] >= value) {
        state.flat = null;
        writePanel();
      }
    } else {
      state.allFloors = value;
    }
    refresh();
  });
  $('home').addEventListener('click', () => {
    clear();
    state.allFloors = cityLevels;
    refresh();
    fly(homeView());
    place(view);
  });
  $('showBlocks').addEventListener('change', event => {
    state.showBlocks = event.target.checked;
    if (!state.showBlocks && state.picked && state.picked.kind === 'block') clear();
    else refresh();
  });
  $('close').addEventListener('click', clear);
  $('list').addEventListener('click', event => {
    if (!event.target.closest('#pascal')) return;
    const item = state.picked.item;
    const { scene, report } = pascalScene(data, item.index);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(scene)], { type: 'application/json' }));
    link.download = `pascal_${meta.site}_${item.id.replace(/[^A-Za-z0-9_-]+/g, '_')}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    const missing = [[report.unwritten.length, 'wall'], [report.lost.length, 'window'], [report.bare.length, 'floor outline']]
      .filter(([n]) => n > 0).map(([n, word]) => plural(n, word));
    $('pascalNote').textContent = missing.length ? `File saved. Not in it: ${missing.join(', ')}.` : 'File saved.';
  });
  $('list').addEventListener('click', event => {
    const button = event.target.closest('[data-zone]');
    if (button) chooseFlat(Number(button.dataset.zone), true);
  });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape') clear();
  });

  const pointers = new Map();
  let press = null;
  let hover = null;

  function pan(dx, dy) {
    const scale = (2 * view.distance * Math.tan((camera.fov * Math.PI) / 360)) / window.innerHeight;
    const lift = scale / Math.max(0.35, Math.sin(view.elevation));
    view.target.x += -Math.cos(view.azimuth) * dx * scale - Math.sin(view.azimuth) * dy * lift;
    view.target.z += Math.sin(view.azimuth) * dx * scale - Math.cos(view.azimuth) * dy * lift;
  }
  const zoom = factor => {
    view.distance = Math.min(span * 6, Math.max(12, view.distance * factor));
  };

  canvas.addEventListener('pointerdown', event => {
    canvas.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    press = pointers.size === 1 ? { x: event.clientX, y: event.clientY, moved: false, pan: event.button === 2 || event.shiftKey } : null;
    flight = null;
    $('tip').hidden = true;
  });
  canvas.addEventListener('pointermove', event => {
    const last = pointers.get(event.pointerId);
    if (!last) {
      if (event.pointerType === 'mouse') {
        if (!hover) requestAnimationFrame(tooltip);
        hover = { x: event.clientX, y: event.clientY };
      }
      return;
    }
    const before = [...pointers.values()].map(p => ({ ...p }));
    const dx = event.clientX - last.x, dy = event.clientY - last.y;
    last.x = event.clientX;
    last.y = event.clientY;
    const after = [...pointers.values()];
    if (pointers.size === 2) {
      const gap = list => Math.hypot(list[0].x - list[1].x, list[0].y - list[1].y);
      if (gap(after) > 0) zoom(gap(before) / gap(after));
      pan(dx / 2, dy / 2);
    } else if (press) {
      if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > 6) press.moved = true;
      if (!press.moved) return;
      if (press.pan) pan(dx, dy);
      else {
        view.azimuth -= dx * 0.006;
        view.elevation = Math.min(1.52, Math.max(0.08, view.elevation + dy * 0.005));
      }
    } else {
      pan(dx, dy);
    }
    draw();
  });
  const release = event => {
    pointers.delete(event.pointerId);
    if (press && !press.moved && event.type === 'pointerup' && !press.pan) {
      const found = pick(event.clientX, event.clientY);
      if (found && state.picked && found.item === state.picked.item) {
        if (found.kind === 'building' && found.zone !== null) chooseFlat(found.zone);
      } else if (found) {
        select(found.kind, found.item);
      }
    }
    if (!pointers.size) press = null;
  };
  canvas.addEventListener('pointerup', release);
  canvas.addEventListener('pointercancel', release);
  canvas.addEventListener('pointerleave', () => {
    hover = null;
    $('tip').hidden = true;
  });
  canvas.addEventListener('contextmenu', event => event.preventDefault());
  canvas.addEventListener('wheel', event => {
    event.preventDefault();
    flight = null;
    zoom(Math.exp(event.deltaY * 0.001));
    draw();
  }, { passive: false });

  function tooltip() {
    const at = hover;
    hover = null;
    if (!at || pointers.size) return;
    const found = pick(at.x, at.y);
    const tip = $('tip');
    tip.hidden = !found;
    if (!found) return;
    const note = found.kind === 'block' ? 'not simulated'
      : found.item.heat === null ? 'simulated' : `heating use: ${nice(found.item.heat)} kWh per m² a year`;
    tip.textContent = `Building ${shortId(found.item.id)} · ${note}`;
    tip.style.left = `${Math.min(at.x + 14, window.innerWidth - 270)}px`;
    tip.style.top = `${Math.min(at.y + 14, window.innerHeight - 60)}px`;
  }

  function resize() {
    renderer.setSize(window.innerWidth, window.innerHeight, false);
    draw();
  }
  window.addEventListener('resize', resize);

  const flatCount = buildings.reduce((sum, item) => sum + item.zones.filter(zone => zone[1] >= 0).length, 0);
  const kinds = kind => blocks.filter(block => block.kind === kind).length;
  let summary = `<b>${nice(buildings.length)}</b> buildings simulated, with <b>${nice(flatCount)}</b> flats.<br>`
    + `Grey blocks: <b>${nice(kinds('left_out'))}</b> left out of the results and <b>${nice(kinds('not_home'))}</b> not home buildings.`;
  if (kinds('no_result')) summary += ` <b>${nice(kinds('no_result'))}</b> have no result.`;
  if (kinds('not_confirmed')) summary += ` <b>${nice(kinds('not_confirmed'))}</b> have a model not confirmed.`;
  $('summary').innerHTML = `${summary}<br><span class="muted">Click a building to see its flats.</span>`;

  $('card').hidden = false;
  resize();
  refresh();
  Object.assign(view, homeView());
  fitShadows();
  place(view);
  renderer.render(scene, camera);
  renderer.getContext().finish();
  $('loading').hidden = true;

  window.euPage = {
    ready: true,
    loadMs: Math.round(performance.now()),
    counts: { buildings: buildings.length, flats: flatCount, blocks: blocks.length, left_out: kinds('left_out'), not_home: kinds('not_home'), triangles: totals.reduce((s, n) => s + n, 0) },
    measure() {
      renderer.shadowMap.needsUpdate = true;
      place(view);
      renderer.render(scene, camera);
      return { calls: renderer.info.render.calls, triangles: renderer.info.render.triangles };
    },
    busy: () => flight !== null || pending,
    state,
    buildings,
    blocks,
    screenOf(id) {
      const item = buildings.find(x => x.id === id) || blocks.find(x => x.id === id);
      const point = new THREE.Vector3();
      if (item.tris) point.fromArray(positions[ROOFS], item.start[ROOFS] * 9).add(a.fromArray(positions[ROOFS], item.start[ROOFS] * 9 + 3)).add(b.fromArray(positions[ROOFS], item.start[ROOFS] * 9 + 6)).divideScalar(3);
      else point.fromArray(blockPositions, item.first * 3).add(a.fromArray(blockPositions, item.first * 3 + 3)).add(b.fromArray(blockPositions, item.first * 3 + 6)).divideScalar(3);
      point.project(camera);
      return { x: ((point.x + 1) / 2) * window.innerWidth, y: ((1 - point.y) / 2) * window.innerHeight };
    },
  };
}

if (typeof document !== 'undefined') {
  main().catch(error => {
    const note = document.getElementById('loading');
    note.hidden = false;
    note.textContent = `The 3D model could not be opened here. Please try a recent version of Chrome, Edge, Firefox or Safari. (${error.message})`;
    console.error(error);
  });
}
