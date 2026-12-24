use geo::{Coord, LineString, Polygon, TriangulateEarcut};
use openubem_idf::parser::newell_area_and_normal;

use crate::MeshError;

pub const GLASS_INSET_M: f64 = 0.10;
pub const FRAME_WIDTH_M: f64 = 0.06;
pub const FRAME_LIFT_M: f64 = 0.01;

const PLANE_TOL_M: f64 = 1.0e-3;
const EDGE_TOL_M: f64 = 2.0e-3;
const EMPTY_M: f64 = 1.0e-6;
const SPIKE_TOL_M: f64 = 1.0e-3;
const CROSS_TOL: f64 = 1.0e-9;
const AREA_SLACK: f64 = 1.0e-3;

pub(crate) type Point = [f64; 3];
pub(crate) type Triangle = [Point; 3];

#[derive(Clone, Copy)]
struct Rect {
    u0: f64,
    u1: f64,
    v0: f64,
    v1: f64,
}

fn sub(a: Point, b: Point) -> Point {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn dot(a: Point, b: Point) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross(a: Point, b: Point) -> Point {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn step(p: Point, direction: Point, distance: f64) -> Point {
    [
        p[0] + direction[0] * distance,
        p[1] + direction[1] * distance,
        p[2] + direction[2] * distance,
    ]
}

fn in_plane_axes(normal: Point) -> (Point, Point) {
    let flat = cross([0.0, 0.0, 1.0], normal);
    let length = dot(flat, flat).sqrt();
    let t = if length > 1.0e-6 {
        [flat[0] / length, flat[1] / length, flat[2] / length]
    } else {
        [1.0, 0.0, 0.0]
    };
    (t, cross(normal, t))
}

fn push_facing(out: &mut Vec<Triangle>, mut triangle: Triangle, normal: Point) {
    let n = cross(sub(triangle[1], triangle[0]), sub(triangle[2], triangle[0]));
    if dot(n, n) <= 1.0e-18 {
        return;
    }
    if dot(n, normal) < 0.0 {
        triangle.swap(1, 2);
    }
    out.push(triangle);
}

fn kept_axes(normal: Point) -> (usize, usize, usize) {
    let [x, y, z] = [normal[0].abs(), normal[1].abs(), normal[2].abs()];
    if z >= x && z >= y {
        (0, 1, 2)
    } else if x >= y {
        (1, 2, 0)
    } else {
        (0, 2, 1)
    }
}

fn earcut(ring: &[Point], holes: &[&[Point]], normal: Point, out: &mut Vec<Triangle>) {
    let (a, b, c) = kept_axes(normal);
    let line = |points: &[Point]| {
        LineString::from(
            points
                .iter()
                .map(|p| Coord { x: p[a], y: p[b] })
                .collect::<Vec<_>>(),
        )
    };
    let polygon = Polygon::new(line(ring), holes.iter().map(|h| line(h)).collect());
    let offset = dot(normal, ring[0]);
    for triangle in polygon.earcut_triangles() {
        let lifted = triangle.to_array().map(|q| {
            let mut p = [0.0; 3];
            p[a] = q.x;
            p[b] = q.y;
            p[c] = (offset - normal[a] * q.x - normal[b] * q.y) / normal[c];
            p
        });
        push_facing(out, lifted, normal);
    }
}

fn folds_back(a: Point, b: Point, c: Point) -> bool {
    let (ab, bc) = (sub(b, a), sub(c, b));
    let longest = dot(ab, ab).max(dot(bc, bc)).sqrt();
    let turn = cross(ab, bc);
    dot(ab, bc) <= 0.0 && dot(turn, turn).sqrt() <= SPIKE_TOL_M * longest
}

fn drop_spikes(mut ring: Vec<Point>) -> Vec<Point> {
    let (mut at, mut kept) = (0, 0);
    while ring.len() > 3 && kept < ring.len() {
        let count = ring.len();
        at %= count;
        if folds_back(
            ring[(at + count - 1) % count],
            ring[at],
            ring[(at + 1) % count],
        ) {
            ring.remove(at);
            at = (at + count - 2) % (count - 1);
            kept = 0;
        } else {
            at += 1;
            kept += 1;
        }
    }
    ring
}

fn crossing(ring: &[Point], normal: Point) -> Option<(usize, usize, Point)> {
    let side = |a: Point, b: Point, p: Point| dot(cross(sub(b, a), sub(p, a)), normal);
    let opposite =
        |x: f64, y: f64| (x > CROSS_TOL && y < -CROSS_TOL) || (x < -CROSS_TOL && y > CROSS_TOL);
    let count = ring.len();
    for i in 0..count {
        let (a, b) = (ring[i], ring[(i + 1) % count]);
        for j in i + 2..count {
            let (c, d) = (ring[j], ring[(j + 1) % count]);
            let (from_a, from_b) = (side(c, d, a), side(c, d, b));
            if opposite(from_a, from_b) && opposite(side(a, b, c), side(a, b, d)) {
                return Some((i, j, step(a, sub(b, a), from_a / (from_a - from_b))));
            }
        }
    }
    None
}

fn simple_loops(ring: Vec<Point>, normal: Point, depth: usize, out: &mut Vec<Vec<Point>>) {
    let ring = drop_spikes(ring);
    match crossing(&ring, normal) {
        Some((i, j, meet)) if depth < 16 => {
            let mut first = vec![meet];
            first.extend_from_slice(&ring[i + 1..=j]);
            let mut second = vec![meet];
            second.extend_from_slice(&ring[j + 1..]);
            second.extend_from_slice(&ring[..=i]);
            simple_loops(first, normal, depth + 1, out);
            simple_loops(second, normal, depth + 1, out);
        }
        _ => out.push(ring),
    }
}

fn rectangle(points: &[Point], origin: Point, t: Point) -> Option<Rect> {
    if points.len() != 4 {
        return None;
    }
    let local: Vec<(f64, f64)> = points
        .iter()
        .map(|p| (dot(sub(*p, origin), t), p[2]))
        .collect();
    let mut rect = Rect {
        u0: f64::MAX,
        u1: f64::MIN,
        v0: f64::MAX,
        v1: f64::MIN,
    };
    for &(u, v) in &local {
        rect.u0 = rect.u0.min(u);
        rect.u1 = rect.u1.max(u);
        rect.v0 = rect.v0.min(v);
        rect.v1 = rect.v1.max(v);
    }
    let mut corners = [false; 4];
    for &(u, v) in &local {
        let right = if (u - rect.u0).abs() <= PLANE_TOL_M {
            0
        } else if (u - rect.u1).abs() <= PLANE_TOL_M {
            1
        } else {
            return None;
        };
        let top = if (v - rect.v0).abs() <= PLANE_TOL_M {
            0
        } else if (v - rect.v1).abs() <= PLANE_TOL_M {
            2
        } else {
            return None;
        };
        corners[right + top] = true;
    }
    corners.iter().all(|&c| c).then_some(rect)
}

fn split_wall(ring: &[Point], holes: &[&[Point]], normal: Point, out: &mut Vec<Triangle>) -> bool {
    if normal[2].abs() > 1.0e-6 {
        return false;
    }
    let (t, _) = in_plane_axes(normal);
    let origin = ring[0];
    let Some(wall) = rectangle(ring, origin, t) else {
        return false;
    };
    let mut cuts = Vec::with_capacity(holes.len());
    for hole in holes {
        let Some(cut) = rectangle(hole, origin, t) else {
            return false;
        };
        cuts.push(cut);
    }
    cuts.sort_by(|a, b| a.u0.total_cmp(&b.u0));
    if cuts
        .windows(2)
        .any(|pair| pair[1].u0 < pair[0].u1 - EMPTY_M)
    {
        return false;
    }
    let mut piece = |u0: f64, u1: f64, v0: f64, v1: f64| {
        if u1 - u0 <= EMPTY_M || v1 - v0 <= EMPTY_M {
            return;
        }
        let at = |u: f64, v: f64| [origin[0] + t[0] * u, origin[1] + t[1] * u, v];
        push_facing(out, [at(u0, v0), at(u1, v0), at(u1, v1)], normal);
        push_facing(out, [at(u0, v0), at(u1, v1), at(u0, v1)], normal);
    };
    let mut cursor = wall.u0;
    for cut in &cuts {
        piece(cursor, cut.u0, wall.v0, wall.v1);
        piece(cut.u0, cut.u1, wall.v0, cut.v0);
        piece(cut.u0, cut.u1, cut.v1, wall.v1);
        cursor = cut.u1;
    }
    piece(cursor, wall.u1, wall.v0, wall.v1);
    true
}

fn check_opening(ring: &[Point], hole: &[Point], normal: Point) -> Result<(), MeshError> {
    if hole
        .iter()
        .any(|p| dot(sub(*p, ring[0]), normal).abs() > PLANE_TOL_M)
    {
        return Err(MeshError::Model(
            "window is not in the plane of its surface".to_string(),
        ));
    }
    let (t, s) = in_plane_axes(normal);
    for axis in [t, s] {
        let along = |p: &Point| dot(sub(*p, ring[0]), axis);
        let low = ring.iter().map(along).fold(f64::MAX, f64::min);
        let high = ring.iter().map(along).fold(f64::MIN, f64::max);
        if hole
            .iter()
            .map(along)
            .any(|x| x < low - EDGE_TOL_M || x > high + EDGE_TOL_M)
        {
            return Err(MeshError::Model(
                "window reaches outside its surface".to_string(),
            ));
        }
    }
    Ok(())
}

fn touching(ring: &[Point]) -> Option<(usize, usize)> {
    let count = ring.len();
    for i in 0..count {
        let (a, b) = (ring[i], ring[(i + 1) % count]);
        let edge = sub(b, a);
        for k in (0..count).filter(|&k| k != i && k != (i + 1) % count) {
            let along = dot(sub(ring[k], a), edge) / dot(edge, edge);
            if along <= 0.0 || along >= 1.0 {
                continue;
            }
            let off = sub(ring[k], step(a, edge, along));
            if dot(off, off).sqrt() <= SPIKE_TOL_M {
                return Some((i, k));
            }
        }
    }
    None
}

fn pinched_loops(ring: Vec<Point>, depth: usize, out: &mut Vec<Vec<Point>>) {
    let ring = drop_spikes(ring);
    match touching(&ring) {
        Some((i, k)) if depth < 16 => {
            let count = ring.len();
            let walk = |from: usize, to: usize| {
                (0..=(to + count - from) % count)
                    .map(|s| ring[(from + s) % count])
                    .collect::<Vec<_>>()
            };
            pinched_loops(walk((i + 1) % count, k), depth + 1, out);
            pinched_loops(walk(k, i), depth + 1, out);
        }
        _ => out.push(ring),
    }
}

fn fill(parts: Vec<Vec<Point>>, normal: Point) -> Vec<Triangle> {
    let mut loops = Vec::new();
    for part in parts {
        simple_loops(part, normal, 0, &mut loops);
    }
    let mut out = Vec::new();
    for part in loops.iter().filter(|part| part.len() >= 3) {
        earcut(part, &[], normal, &mut out);
    }
    out
}

fn drawn_area(triangles: &[Triangle]) -> f64 {
    triangles
        .iter()
        .map(|t| {
            let n = cross(sub(t[1], t[0]), sub(t[2], t[0]));
            0.5 * dot(n, n).sqrt()
        })
        .sum()
}

pub(crate) fn surface_triangles(
    ring: &[Point],
    holes: &[&[Point]],
) -> Result<Vec<Triangle>, MeshError> {
    let (area, normal) = newell_area_and_normal(ring);
    if area <= 0.0 {
        return Err(MeshError::Model("surface has no area".to_string()));
    }
    for hole in holes {
        check_opening(ring, hole, normal)?;
    }
    let mut out = Vec::new();
    if holes.is_empty() {
        out = fill(vec![ring.to_vec()], normal);
        let miss = (drawn_area(&out) - area).abs();
        if miss > AREA_SLACK * area {
            let mut parts = Vec::new();
            pinched_loops(ring.to_vec(), 0, &mut parts);
            let other = fill(parts, normal);
            if (drawn_area(&other) - area).abs() < miss {
                out = other;
            }
        }
    } else if !split_wall(ring, holes, normal, &mut out) {
        earcut(ring, holes, normal, &mut out);
    }
    Ok(out)
}

pub(crate) struct Opening {
    pub glass: Vec<Triangle>,
    pub frame: Vec<Triangle>,
}

pub(crate) fn opening(host: &[Point], window: &[Point]) -> Result<Opening, MeshError> {
    let (_, normal) = newell_area_and_normal(host);
    let (area, own_normal) = newell_area_and_normal(window);
    if area <= 0.0 {
        return Err(MeshError::Model("window has no area".to_string()));
    }
    let mut ring = window.to_vec();
    if dot(own_normal, normal) < 0.0 {
        ring.reverse();
    }
    let back: Vec<Point> = ring
        .iter()
        .map(|p| step(*p, normal, -GLASS_INSET_M))
        .collect();
    let mut glass = Vec::new();
    earcut(&back, &[], normal, &mut glass);

    let (t, s) = in_plane_axes(normal);
    let count = ring.len() as f64;
    let centre = ring
        .iter()
        .fold([0.0; 3], |sum, p| step(sum, *p, 1.0 / count));
    let inner: Vec<Point> = ring
        .iter()
        .map(|p| {
            let to_centre = sub(centre, *p);
            [t, s].iter().fold(*p, |q, axis| {
                let reach = dot(to_centre, *axis);
                step(
                    q,
                    *axis,
                    reach.signum() * FRAME_WIDTH_M.min(reach.abs() / 2.0),
                )
            })
        })
        .collect();
    let depth = FRAME_LIFT_M - GLASS_INSET_M;
    let mut frame = Vec::with_capacity(ring.len() * 4);
    for i in 0..ring.len() {
        let j = (i + 1) % ring.len();
        let into_opening = cross(normal, sub(ring[j], ring[i]));
        push_facing(&mut frame, [ring[i], ring[j], back[j]], into_opening);
        push_facing(&mut frame, [ring[i], back[j], back[i]], into_opening);
        let outer_i = step(ring[i], normal, depth);
        let outer_j = step(ring[j], normal, depth);
        let inner_i = step(inner[i], normal, depth);
        let inner_j = step(inner[j], normal, depth);
        push_facing(&mut frame, [outer_i, outer_j, inner_j], normal);
        push_facing(&mut frame, [outer_i, inner_j, inner_i], normal);
    }
    Ok(Opening { glass, frame })
}
