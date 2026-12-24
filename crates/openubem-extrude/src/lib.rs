//! `openubem-extrude` — pure-Rust 3D zone extrusion & reciprocal interzone matcher (zero `geos`).

pub mod error;
pub mod extrude;
pub mod match_surfaces;
pub mod snap;

pub use error::ExtrudeError;
pub use extrude::{
    BoundaryKind, ExtrudedSurface, SurfaceKind, ZoneSpecInput, extrude_zone_shell,
    newell_normal_and_area, polygon_overlap_area_m2, shell_signed_volume,
};
pub use match_surfaces::match_and_split_interzone_surfaces;
pub use snap::{clean_ring_2d, ensure_ccw, quantize_pt, signed_area_2d, snap_zones_globally};

/// Full multi-zone extrusion + reciprocal interzone surface matching pipeline.
pub fn extrude_and_match_zones(
    zones: &[ZoneSpecInput],
    grid_m: f64,
    min_edge_m: f64,
    match_tol_m: f64,
) -> Result<Vec<ExtrudedSurface>, ExtrudeError> {
    let mut all_surfs = Vec::new();
    for z in zones {
        all_surfs.extend(extrude_zone_shell(z, grid_m, min_edge_m)?);
    }
    match_and_split_interzone_surfaces(&mut all_surfs, match_tol_m);
    Ok(all_surfs)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adjacent_dwellings_produce_strictly_reciprocal_party_wall() {
        let za = ZoneSpecInput {
            name: "ZoneA".into(),
            outer_ring: vec![[0.0, 0.0], [6.0, 0.0], [6.0, 8.0], [0.0, 8.0]],
            hole_rings: vec![],
            z_floor: 0.0,
            z_ceiling: 3.0,
            is_top_storey: true,
        };
        let zb = ZoneSpecInput {
            name: "ZoneB".into(),
            outer_ring: vec![[6.0, 0.0], [12.0, 0.0], [12.0, 8.0], [6.0, 8.0]],
            hole_rings: vec![],
            z_floor: 0.0,
            z_ceiling: 3.0,
            is_top_storey: true,
        };
        let surfs = extrude_and_match_zones(&[za, zb], 0.001, 0.001, 0.002).expect("valid shell");
        let party: Vec<&ExtrudedSurface> = surfs
            .iter()
            .filter(|s| s.boundary == BoundaryKind::Surface)
            .collect();
        assert_eq!(party.len(), 2);
        assert_eq!(party[0].boundary_object, party[1].name);
        assert_eq!(party[1].boundary_object, party[0].name);
        assert_eq!(party[0].vertices.len(), party[1].vertices.len());
    }

    #[test]
    fn courtyard_holed_zone_conserves_closed_shell_volume() {
        let courtyard = ZoneSpecInput {
            name: "CourtyardZone".into(),
            outer_ring: vec![[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]],
            hole_rings: vec![vec![[6.0, 6.0], [14.0, 6.0], [14.0, 14.0], [6.0, 14.0]]],
            z_floor: 0.0,
            z_ceiling: 3.0,
            is_top_storey: true,
        };
        let surfs = extrude_and_match_zones(&[courtyard], 0.001, 0.001, 0.002).expect("closed shell");
        let vol = shell_signed_volume(&surfs);
        // Expected area = 400 - 64 = 336 m2 * 3 m = 1008 m3
        assert!((vol - 1008.0).abs() < 1e-3, "courtyard shell volume={vol}");
    }

    fn zone(name: &str, r: [f64; 4], z: [f64; 2]) -> ZoneSpecInput {
        ZoneSpecInput {
            name: name.into(),
            outer_ring: vec![[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]]],
            hole_rings: vec![],
            z_floor: z[0],
            z_ceiling: z[1],
            is_top_storey: true,
        }
    }

    fn area_of<'a>(s: impl Iterator<Item = &'a ExtrudedSurface>) -> f64 {
        s.map(|s| newell_normal_and_area(&s.vertices).1).sum()
    }

    fn assert_pairs_identical(surfs: &[ExtrudedSurface]) {
        for s in surfs.iter().filter(|s| s.boundary == BoundaryKind::Surface) {
            let p = surfs.iter().find(|p| p.name == s.boundary_object).expect("partner exists");
            assert_eq!(p.boundary_object, s.name);
            assert_ne!(p.zone_name, s.zone_name);
            let (a, b) = (area_of([s].into_iter()), area_of([p].into_iter()));
            assert!((a - b).abs() < 1e-6, "{} {a} vs {} {b}", s.name, p.name);
            let mut rev = p.vertices.clone();
            rev.reverse();
            assert!((0..rev.len()).any(|k| { rev.rotate_left(usize::from(k > 0)); rev == s.vertices }));
        }
        for s in surfs.iter().filter(|s| s.boundary == BoundaryKind::Outdoors && s.kind != SurfaceKind::Floor) {
            assert!(s.sun_exposed && s.wind_exposed, "{} is outside but shaded", s.name);
        }
        let mut names: Vec<&str> = surfs.iter().map(|s| s.name.as_str()).collect();
        names.sort_unstable();
        names.dedup();
        assert_eq!(names.len(), surfs.len());
    }

    #[test]
    fn small_floor_on_large_ceiling_is_split_not_paired_whole() {
        let zs = [
            ZoneSpecInput { is_top_storey: false, ..zone("Low", [0.0, 0.0, 14.0, 8.0], [0.0, 3.0]) },
            zone("UpA", [0.0, 0.0, 7.0, 8.0], [3.0, 6.0]),
        ];
        let surfs = extrude_and_match_zones(&zs, 0.001, 0.001, 0.002).unwrap();
        assert_pairs_identical(&surfs);
        let low_top = |b: BoundaryKind| {
            area_of(surfs.iter().filter(|s| {
                s.zone_name == "Low" && s.boundary == b
                    && matches!(s.kind, SurfaceKind::Ceiling | SurfaceKind::Roof)
            }))
        };
        assert!((low_top(BoundaryKind::Surface) - 56.0).abs() < 1e-6);
        assert!((low_top(BoundaryKind::Outdoors) - 56.0).abs() < 1e-6);
    }

    #[test]
    fn one_ceiling_under_several_flats_pairs_with_each() {
        let zs = [
            zone("Low", [0.0, 0.0, 14.0, 8.0], [0.0, 3.0]),
            zone("UpA", [0.0, 0.0, 5.0, 8.0], [3.0, 6.0]),
            zone("UpB", [5.0, 0.0, 14.0, 8.0], [3.0, 6.0]),
        ];
        let surfs = extrude_and_match_zones(&zs, 0.001, 0.001, 0.002).unwrap();
        assert_pairs_identical(&surfs);
        let shared = area_of(surfs.iter().filter(|s| {
            s.zone_name == "Low" && s.kind == SurfaceKind::Ceiling && s.boundary == BoundaryKind::Surface
        }));
        assert!((shared - 112.0).abs() < 1e-6, "{shared}");
    }

    #[test]
    fn long_wall_pairs_with_every_neighbour_and_keeps_its_area() {
        let zs = [
            zone("Long", [0.0, 0.0, 12.0, 5.0], [0.0, 4.0]),
            zone("N1", [0.0, 5.0, 4.0, 9.0], [0.0, 3.0]),
            zone("N2", [4.0, 5.0, 9.0, 9.0], [0.0, 3.0]),
        ];
        let surfs = extrude_and_match_zones(&zs, 0.001, 0.001, 0.002).unwrap();
        assert_pairs_identical(&surfs);
        let wall = |b: BoundaryKind| {
            area_of(surfs.iter().filter(|s| {
                s.zone_name == "Long" && s.kind == SurfaceKind::Wall && s.boundary == b
            }))
        };
        assert!((wall(BoundaryKind::Surface) - 27.0).abs() < 1e-6);
        assert!((wall(BoundaryKind::Outdoors) - (34.0 * 4.0 - 27.0)).abs() < 1e-6);
    }
}
