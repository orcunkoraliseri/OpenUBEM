//! `rstar` R-tree + local `(u, v)` reciprocal interzone surface matcher & splitter.

use geo::{Area, BooleanOps, MultiPolygon, Polygon};
use rstar::{AABB, RTree, RTreeObject};

use crate::extrude::{
    BoundaryKind, ExtrudedSurface, SurfaceKind, decompose_horizontal_patches,
    newell_normal_and_area, to_geo_polygon,
};
use crate::snap::{clean_ring_2d, ensure_ccw, signed_area_2d};

const MIN_WALL_PIECE_M: f64 = 1.0e-2;
const MIN_PATCH_AREA_M2: f64 = 1.0e-2;
const MIN_PATCH_WIDTH_M: f64 = 5.0e-3;

#[derive(Debug, Clone)]
struct SurfEntry {
    idx: usize,
    aabb: AABB<[f64; 3]>,
}

impl RTreeObject for SurfEntry {
    type Envelope = AABB<[f64; 3]>;

    fn envelope(&self) -> Self::Envelope {
        self.aabb
    }
}

fn surface_aabb(verts: &[[f64; 3]], pad: f64) -> AABB<[f64; 3]> {
    let mut mn = [f64::INFINITY; 3];
    let mut mx = [f64::NEG_INFINITY; 3];
    for v in verts {
        for a in 0..3 {
            mn[a] = mn[a].min(v[a]);
            mx[a] = mx[a].max(v[a]);
        }
    }
    AABB::from_corners([mn[0] - pad, mn[1] - pad, mn[2] - pad], [mx[0] + pad, mx[1] + pad, mx[2] + pad])
}

fn same_vertex_set_reversed(a: &[[f64; 3]], b: &[[f64; 3]], tol: f64) -> bool {
    if a.len() != b.len() || a.is_empty() {
        return false;
    }
    let n = a.len();
    // EnergyPlus pairs are identical geometry with opposite winding.
    for shift in 0..n {
        let mut ok = true;
        for i in 0..n {
            let va = a[i];
            let vb = b[(shift + n - i) % n];
            let d = (va[0] - vb[0]).abs() + (va[1] - vb[1]).abs() + (va[2] - vb[2]).abs();
            if d > tol * 3.0 {
                ok = false;
                break;
            }
        }
        if ok {
            return true;
        }
    }
    false
}

/// Local frame of a rectangular wall: origin + unit tangent along its bottom edge.
#[derive(Debug, Clone, Copy)]
struct WallFrame {
    orig: [f64; 2],
    end: [f64; 2],
    u: [f64; 2],
    normal: [f64; 3],
    len: f64,
    z0: f64,
    z1: f64,
}

/// Still-unmatched part of a wall, in its own frame.
#[derive(Debug, Clone, Copy)]
struct WallPiece {
    t0: f64,
    t1: f64,
    z0: f64,
    z1: f64,
}

fn wall_frame(s: &ExtrudedSurface) -> Option<WallFrame> {
    let v = &s.vertices;
    if s.kind != SurfaceKind::Wall || v.len() != 4 {
        return None;
    }
    let (dx, dy) = (v[2][0] - v[1][0], v[2][1] - v[1][1]);
    let len = dx.hypot(dy);
    if len < 1.0e-3 {
        return None;
    }
    Some(WallFrame {
        orig: [v[1][0], v[1][1]],
        end: [v[2][0], v[2][1]],
        u: [dx / len, dy / len],
        normal: newell_normal_and_area(v).0,
        len,
        z0: v[1][2].min(v[0][2]),
        z1: v[1][2].max(v[0][2]),
    })
}

fn wall_quad(f: &WallFrame, p: &WallPiece) -> Vec<[f64; 3]> {
    let a = [f.orig[0] + p.t0 * f.u[0], f.orig[1] + p.t0 * f.u[1]];
    let b = [f.orig[0] + p.t1 * f.u[0], f.orig[1] + p.t1 * f.u[1]];
    vec![[a[0], a[1], p.z1], [a[0], a[1], p.z0], [b[0], b[1], p.z0], [b[0], b[1], p.z1]]
}

fn subtract_piece(p: &WallPiece, cut: &WallPiece, out: &mut Vec<WallPiece>) {
    let (t0, t1) = (cut.t0.max(p.t0), cut.t1.min(p.t1));
    for q in [
        WallPiece { t1: t0, ..*p },
        WallPiece { t0: t1, ..*p },
        WallPiece { t0, t1, z0: p.z0, z1: cut.z0 },
        WallPiece { t0, t1, z0: cut.z1, z1: p.z1 },
    ] {
        if q.t1 - q.t0 >= MIN_WALL_PIECE_M && q.z1 - q.z0 >= MIN_WALL_PIECE_M {
            out.push(q);
        }
    }
}

/// First overlap between two sets of wall pieces, as (index in a, index in b, overlap in a's frame).
fn first_wall_overlap(
    pa: &[WallPiece],
    pb: &[WallPiece],
    b_start: f64,
    b_dir: f64,
) -> Option<(usize, usize, WallPiece)> {
    for (ia, a) in pa.iter().enumerate() {
        for (ib, b) in pb.iter().enumerate() {
            let (q0, q1) = (b_start + b.t0 * b_dir, b_start + b.t1 * b_dir);
            let mut ov = WallPiece {
                t0: a.t0.max(q0.min(q1)),
                t1: a.t1.min(q0.max(q1)),
                z0: a.z0.max(b.z0),
                z1: a.z1.min(b.z1),
            };
            if ov.t1 - ov.t0 < MIN_WALL_PIECE_M || ov.z1 - ov.z0 < MIN_WALL_PIECE_M {
                continue;
            }
            if ov.t0 - a.t0 < MIN_WALL_PIECE_M {
                ov.t0 = a.t0;
            }
            if a.t1 - ov.t1 < MIN_WALL_PIECE_M {
                ov.t1 = a.t1;
            }
            return Some((ia, ib, ov));
        }
    }
    None
}

fn footprint(s: &ExtrudedSurface) -> MultiPolygon<f64> {
    let mut ring: Vec<[f64; 2]> = s.vertices.iter().map(|v| [v[0], v[1]]).collect();
    ensure_ccw(&mut ring);
    MultiPolygon::new(vec![to_geo_polygon(&ring, &[])])
}

/// Turn a boolean-op result into clean counter-clockwise rings, dropping slivers.
fn clean_patches(mp: &MultiPolygon<f64>, tol_m: f64) -> Vec<Vec<[f64; 2]>> {
    let ring_of = |l: &geo::LineString<f64>| -> Vec<[f64; 2]> {
        let mut r: Vec<[f64; 2]> = l.coords().map(|c| [c.x, c.y]).collect();
        r.pop();
        clean_ring_2d(&r, tol_m * 0.5, tol_m * 0.5)
    };
    let mut out = Vec::new();
    for p in mp {
        let p: &Polygon<f64> = p;
        let mut outer = ring_of(p.exterior());
        if outer.len() < 3 {
            continue;
        }
        ensure_ccw(&mut outer);
        let holes: Vec<Vec<[f64; 2]>> = p
            .interiors()
            .iter()
            .map(ring_of)
            .filter(|h| h.len() >= 3 && signed_area_2d(h).abs() >= MIN_PATCH_AREA_M2)
            .collect();
        for ring in decompose_horizontal_patches(&outer, &holes) {
            let area = signed_area_2d(&ring).abs();
            let n = ring.len();
            let perimeter: f64 = (0..n)
                .map(|i| {
                    let (a, b) = (ring[i], ring[(i + 1) % n]);
                    (b[0] - a[0]).hypot(b[1] - a[1])
                })
                .sum();
            if n >= 3 && area >= MIN_PATCH_AREA_M2 && 2.0 * area / perimeter >= MIN_PATCH_WIDTH_M {
                out.push(ring);
            }
        }
    }
    out
}

fn horizontal_verts(ring: &[[f64; 2]], z: f64, faces_up: bool) -> Vec<[f64; 3]> {
    if faces_up {
        ring.iter().map(|p| [p[0], p[1], z]).collect()
    } else {
        ring.iter().rev().map(|p| [p[0], p[1], z]).collect()
    }
}

fn link_pair(a: &mut ExtrudedSurface, b: &mut ExtrudedSurface) {
    let (name_a, name_b) = (a.name.clone(), b.name.clone());
    for (s, other) in [(a, name_b), (b, name_a)] {
        s.boundary = BoundaryKind::Surface;
        s.boundary_object = other;
        s.sun_exposed = false;
        s.wind_exposed = false;
        if s.kind == SurfaceKind::Roof {
            s.kind = SurfaceKind::Ceiling;
        }
    }
}

fn piece_of(src: &ExtrudedSurface, tag: &str, n: usize, vertices: Vec<[f64; 3]>) -> ExtrudedSurface {
    ExtrudedSurface { name: format!("{}_{tag}_{n}", src.name), vertices, ..src.clone() }
}

fn faces_can_touch(a: SurfaceKind, b: SurfaceKind) -> bool {
    matches!(
        (a, b),
        (SurfaceKind::Wall, SurfaceKind::Wall)
            | (SurfaceKind::Ceiling | SurfaceKind::Roof, SurfaceKind::Floor)
            | (SurfaceKind::Floor, SurfaceKind::Ceiling | SurfaceKind::Roof)
    )
}

/// A ceiling with nothing above it is outside: it sees sun and wind like a roof.
fn expose_open_ceilings(surfaces: &mut [ExtrudedSurface]) {
    for s in surfaces.iter_mut() {
        if s.kind == SurfaceKind::Ceiling && s.boundary == BoundaryKind::Outdoors {
            s.sun_exposed = true;
            s.wind_exposed = true;
        }
    }
}

/// Pair interzone walls and ceilings/floors bijectively, splitting partial overlaps.
///
/// Guarantees:
/// - Every `Surface` partner link is strictly reciprocal `(A <-> B)` with identical geometry (FINDING 300).
/// - Zero `Roof <-> Roof` or same-type horizontal pairs.
/// - Partial overlaps are split into one shared piece per neighbour plus the unmatched remainder.
pub fn match_and_split_interzone_surfaces(surfaces: &mut Vec<ExtrudedSurface>, tol_m: f64) {
    let n = surfaces.len();
    let tree = RTree::bulk_load(
        surfaces
            .iter()
            .enumerate()
            .map(|(idx, s)| SurfEntry { idx, aabb: surface_aabb(&s.vertices, tol_m) })
            .collect(),
    );
    let geom: Vec<([f64; 3], f64)> =
        surfaces.iter().map(|s| newell_normal_and_area(&s.vertices)).collect();
    let mut done: Vec<bool> = (0..n)
        .map(|i| surfaces[i].boundary == BoundaryKind::Surface || geom[i].1 < 1.0e-4)
        .collect();

    let candidates = |surfaces: &[ExtrudedSurface], i: usize| -> Vec<usize> {
        let mut c: Vec<usize> = tree
            .locate_in_envelope_intersecting(surface_aabb(&surfaces[i].vertices, tol_m))
            .map(|e| e.idx)
            .filter(|&j| {
                let (ni, nj) = (geom[i].0, geom[j].0);
                j > i
                    && surfaces[i].zone_name != surfaces[j].zone_name
                    && faces_can_touch(surfaces[i].kind, surfaces[j].kind)
                    && ni[0] * nj[0] + ni[1] * nj[1] + ni[2] * nj[2] <= -0.999
            })
            .collect();
        c.sort_unstable();
        c
    };

    // Pass 1: identical faces, before any splitting.
    for i in 0..n {
        if done[i] {
            continue;
        }
        for j in candidates(surfaces, i) {
            if !done[j]
                && (geom[i].1 - geom[j].1).abs() <= 1.0e-2
                && same_vertex_set_reversed(&surfaces[i].vertices, &surfaces[j].vertices, tol_m)
            {
                let (lo, hi) = surfaces.split_at_mut(j);
                link_pair(&mut lo[i], &mut hi[0]);
                done[i] = true;
                done[j] = true;
                break;
            }
        }
    }

    // Pass 2: partial overlaps. `split[i]` marks surfaces replaced by their pieces.
    let frames: Vec<Option<WallFrame>> = surfaces.iter().map(wall_frame).collect();
    let mut pieces: Vec<Vec<WallPiece>> = frames
        .iter()
        .map(|f| f.iter().map(|f| WallPiece { t0: 0.0, t1: f.len, z0: f.z0, z1: f.z1 }).collect())
        .collect();
    let mut left: Vec<Option<MultiPolygon<f64>>> = (0..n)
        .map(|i| (!done[i] && surfaces[i].kind != SurfaceKind::Wall).then(|| footprint(&surfaces[i])))
        .collect();
    let mut split = vec![false; n];
    let mut added: Vec<ExtrudedSurface> = Vec::new();
    let mut serial = 0usize;

    for i in 0..n {
        if done[i] {
            continue;
        }
        for j in candidates(surfaces, i) {
            if done[j] {
                continue;
            }
            if let (Some(fa), Some(fb)) = (frames[i], frames[j]) {
                let plane = |p: [f64; 2]| {
                    ((p[0] - fa.orig[0]) * fa.normal[0] + (p[1] - fa.orig[1]) * fa.normal[1]).abs()
                };
                if plane(fb.orig) > tol_m || plane(fb.end) > tol_m {
                    continue;
                }
                let along =
                    |p: [f64; 2]| (p[0] - fa.orig[0]) * fa.u[0] + (p[1] - fa.orig[1]) * fa.u[1];
                let b_start = along(fb.orig);
                let b_dir = (along(fb.end) - b_start) / fb.len;
                while let Some((ia, ib, ov)) =
                    first_wall_overlap(&pieces[i], &pieces[j], b_start, b_dir)
                {
                    let quad = wall_quad(&fa, &ov);
                    let back = vec![quad[3], quad[2], quad[1], quad[0]];
                    let mut a = piece_of(&surfaces[i], "sh", serial, quad);
                    let mut b = piece_of(&surfaces[j], "sh", serial, back);
                    serial += 1;
                    link_pair(&mut a, &mut b);
                    added.push(a);
                    added.push(b);

                    let old_a = pieces[i].swap_remove(ia);
                    subtract_piece(&old_a, &ov, &mut pieces[i]);
                    let (e0, e1) = ((ov.t0 - b_start) / b_dir, (ov.t1 - b_start) / b_dir);
                    let cut_b = WallPiece { t0: e0.min(e1), t1: e0.max(e1), ..ov };
                    let old_b = pieces[j].swap_remove(ib);
                    subtract_piece(&old_b, &cut_b, &mut pieces[j]);
                    split[i] = true;
                    split[j] = true;
                }
            } else if let (Some(la), Some(lb)) = (left[i].as_ref(), left[j].as_ref()) {
                let z = surfaces[i].vertices[0][2];
                if (z - surfaces[j].vertices[0][2]).abs() > tol_m {
                    continue;
                }
                let shared = la.intersection(lb);
                if shared.unsigned_area() < MIN_PATCH_AREA_M2 {
                    continue;
                }
                let rings = clean_patches(&shared, tol_m);
                if rings.is_empty() {
                    continue;
                }
                let (rest_a, rest_b) = (la.difference(lb), lb.difference(la));
                let up = geom[i].0[2] > 0.0;
                for ring in rings {
                    let mut a =
                        piece_of(&surfaces[i], "sh", serial, horizontal_verts(&ring, z, up));
                    let mut b =
                        piece_of(&surfaces[j], "sh", serial, horizontal_verts(&ring, z, !up));
                    serial += 1;
                    link_pair(&mut a, &mut b);
                    added.push(a);
                    added.push(b);
                }
                left[i] = Some(rest_a);
                left[j] = Some(rest_b);
                split[i] = true;
                split[j] = true;
            }
        }
    }

    if !split.contains(&true) {
        expose_open_ceilings(surfaces);
        return;
    }
    let mut kept = Vec::with_capacity(n + added.len());
    for (i, s) in surfaces.drain(..).enumerate() {
        if !split[i] {
            kept.push(s);
            continue;
        }
        let rest: Vec<Vec<[f64; 3]>> = match (&frames[i], &left[i]) {
            (Some(f), _) => pieces[i].iter().map(|p| wall_quad(f, p)).collect(),
            (None, Some(mp)) => clean_patches(mp, tol_m)
                .iter()
                .map(|r| horizontal_verts(r, s.vertices[0][2], geom[i].0[2] > 0.0))
                .collect(),
            _ => Vec::new(),
        };
        for (k, verts) in rest.into_iter().enumerate() {
            kept.push(piece_of(&s, "rm", k, verts));
        }
    }
    kept.extend(added);
    expose_open_ceilings(&mut kept);
    *surfaces = kept;
}
