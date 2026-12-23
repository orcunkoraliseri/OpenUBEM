mod collect;
mod openings;
mod pack;

use rayon::prelude::*;
use thiserror::Error;

pub use openings::{FRAME_LIFT_M, FRAME_WIDTH_M, GLASS_INSET_M};
pub use pack::{
    BOUNDARY_ADIABATIC, BOUNDARY_GROUND, BOUNDARY_OUTDOORS, BOUNDARY_SURFACE, Building, FLOORS,
    FRAMES, GLASS, GROUP_NAMES, Group, INNER_WALLS, NO_ZONE, OUTER_WALLS, ROOFS, Zone,
};

#[derive(Debug, Error)]
pub enum MeshError {
    #[error("cannot read the model: {0}")]
    Read(String),
    #[error("{0}")]
    Model(String),
    #[error("a coordinate does not fit the packed range")]
    Overflow,
}

pub fn build_from_bytes(bytes: &[u8], city_origin: [f64; 3]) -> Result<Building, MeshError> {
    pack::pack(&collect::collect(bytes)?, city_origin)
}

pub fn build_buildings(
    paths: &[String],
    city_origin: [f64; 3],
) -> Vec<Result<Building, MeshError>> {
    paths
        .par_iter()
        .map(|path| {
            let bytes = std::fs::read(path).map_err(|e| MeshError::Read(e.to_string()))?;
            build_from_bytes(&bytes, city_origin)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn zone(name: &str) -> String {
        format!("Zone,{name},0,0,0,0,1,1;\n")
    }

    fn vertices(points: &[[f64; 3]]) -> String {
        points
            .iter()
            .map(|p| format!(",{},{},{}", p[0], p[1], p[2]))
            .collect()
    }

    fn surface(
        name: &str,
        kind: &str,
        zone: &str,
        boundary: &str,
        partner: &str,
        points: &[[f64; 3]],
    ) -> String {
        format!(
            "BuildingSurface:Detailed,{name},{kind},C,{zone},,{boundary},{partner},NoSun,NoWind,autocalculate,autocalculate{};\n",
            vertices(points)
        )
    }

    fn window(name: &str, host: &str, points: &[[f64; 3]]) -> String {
        format!(
            "FenestrationSurface:Detailed,{name},Window,G,{host},,autocalculate,,1,autocalculate{};\n",
            vertices(points)
        )
    }

    fn south_wall(x0: f64, x1: f64, z0: f64, z1: f64) -> Vec<[f64; 3]> {
        vec![[x0, 0.0, z1], [x0, 0.0, z0], [x1, 0.0, z0], [x1, 0.0, z1]]
    }

    fn triangles(building: &Building, group: usize) -> Vec<[[f64; 3]; 3]> {
        building.groups[group]
            .positions
            .chunks_exact(9)
            .map(|c| {
                std::array::from_fn(|v| {
                    std::array::from_fn(|a| {
                        f64::from(c[v * 3 + a]) * f64::from(building.step_mm) / 1000.0
                            + building.origin[a]
                    })
                })
            })
            .collect()
    }

    fn normal_area(t: &[[f64; 3]; 3]) -> ([f64; 3], f64) {
        let (area, normal) = openubem_idf::parser::newell_area_and_normal(t);
        (normal, area)
    }

    fn area(building: &Building, group: usize) -> f64 {
        triangles(building, group)
            .iter()
            .map(|t| normal_area(t).1)
            .sum()
    }

    fn wall_model(windows: &[(f64, f64)]) -> Building {
        let mut text = zone("b_F0_dwelling_0");
        text += &surface(
            "W",
            "Wall",
            "b_F0_dwelling_0",
            "Outdoors",
            "",
            &south_wall(0.0, 10.0, 0.0, 3.0),
        );
        for (i, (x0, x1)) in windows.iter().enumerate() {
            text += &window(&format!("G{i}"), "W", &south_wall(*x0, *x1, 1.0, 2.0));
        }
        build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap()
    }

    fn check_wall(windows: &[(f64, f64)]) {
        let building = wall_model(windows);
        let glass: f64 = windows.iter().map(|(a, b)| b - a).sum();
        assert!((area(&building, OUTER_WALLS) - (30.0 - glass)).abs() < 1e-6);
        assert!((area(&building, GLASS) - glass).abs() < 1e-6);
        for group in [OUTER_WALLS, GLASS] {
            for t in triangles(&building, group) {
                assert!(normal_area(&t).0[1] < -0.999);
            }
        }
        for t in triangles(&building, GLASS) {
            assert!(t.iter().all(|p| (p[1] - GLASS_INSET_M).abs() < 1e-9));
        }
        assert_eq!(building.groups[FRAMES].triangle_count(), 16 * windows.len());
        let mut ids = building.groups[GLASS].item.clone();
        ids.dedup();
        assert_eq!(ids.len(), windows.len());
    }

    #[test]
    fn wall_without_window() {
        check_wall(&[]);
        assert_eq!(wall_model(&[]).groups[OUTER_WALLS].triangle_count(), 2);
    }

    #[test]
    fn wall_with_one_window() {
        check_wall(&[(4.0, 6.0)]);
        assert_eq!(
            wall_model(&[(4.0, 6.0)]).groups[OUTER_WALLS].triangle_count(),
            8
        );
    }

    #[test]
    fn wall_with_three_windows() {
        check_wall(&[(7.0, 8.5), (1.0, 2.0), (3.0, 5.0)]);
    }

    #[test]
    fn frame_stays_inside_the_opening() {
        let building = wall_model(&[(4.0, 6.0)]);
        for t in triangles(&building, FRAMES) {
            for p in t {
                assert!((4.0..=6.0).contains(&p[0]) && (1.0..=2.0).contains(&p[2]));
                assert!((0.0..=GLASS_INSET_M).contains(&p[1]));
            }
        }
    }

    #[test]
    fn l_shaped_floor() {
        let ring = [
            [0.0, 0.0, 0.0],
            [0.0, 4.0, 0.0],
            [2.0, 4.0, 0.0],
            [2.0, 2.0, 0.0],
            [5.0, 2.0, 0.0],
            [5.0, 0.0, 0.0],
        ];
        let text = zone("b_F2_dwelling_7")
            + &surface("F", "Floor", "b_F2_dwelling_7", "Ground", "", &ring);
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        assert!((area(&building, FLOORS) - 14.0).abs() < 1e-6);
        assert!(
            triangles(&building, FLOORS)
                .iter()
                .all(|t| normal_area(t).0[2] < -0.999)
        );
        let record = &building.zones[0];
        assert_eq!((record.storey, record.flat), (Some(2), Some(7)));
        assert!((record.floor_area - 14.0).abs() < 1e-9);
        assert_eq!(
            record.ranges[FLOORS],
            (0, building.groups[FLOORS].triangle_count() as u32)
        );
    }

    #[test]
    fn courtyard_floor() {
        let ring = [
            [0.0, 0.0, 3.0],
            [10.0, 0.0, 3.0],
            [10.0, 10.0, 3.0],
            [0.0, 10.0, 3.0],
            [0.0, 0.0, 3.0],
            [3.0, 3.0, 3.0],
            [3.0, 7.0, 3.0],
            [7.0, 7.0, 3.0],
            [7.0, 3.0, 3.0],
            [3.0, 3.0, 3.0],
        ];
        let text = zone("b_F0_whole") + &surface("R", "Roof", "b_F0_whole", "Outdoors", "", &ring);
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        assert!((area(&building, ROOFS) - 84.0).abs() < 1e-6);
        for t in triangles(&building, ROOFS) {
            let centre = [
                (t[0][0] + t[1][0] + t[2][0]) / 3.0,
                (t[0][1] + t[1][1] + t[2][1]) / 3.0,
            ];
            assert!(!(centre[0] > 3.0 && centre[0] < 7.0 && centre[1] > 3.0 && centre[1] < 7.0));
        }
        assert_eq!(building.zones[0].flat, None);
    }

    fn ground_floor_area(ring: &[[f64; 3]]) -> (f64, f64) {
        let text = zone("b_F0_whole") + &surface("F", "Floor", "b_F0_whole", "Ground", "", ring);
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        (area(&building, FLOORS), building.zones[0].floor_area)
    }

    #[test]
    fn outline_that_doubles_back() {
        let ring = [
            [0.0, 0.0, 0.0],
            [0.0, 8.0, 0.0],
            [-12.0, 8.0, 0.0],
            [-8.0, 8.0, 0.0],
            [-8.0, 0.0, 0.0],
        ];
        let (mesh, model) = ground_floor_area(&ring);
        assert!((model - 64.0).abs() < 1e-9);
        assert!((mesh - model).abs() < 1e-6);
    }

    #[test]
    fn spike_that_uncovers_another_one_across_the_start() {
        let ring = [
            [0.0, 0.0, 0.0],
            [0.219, -2.134, 0.0],
            [0.908, -2.063, 0.0],
            [1.708, -9.854, 0.0],
            [0.946, -9.232, 0.0],
            [-0.016, 0.146, 0.0],
        ];
        let (mesh, model) = ground_floor_area(&ring);
        assert!((mesh - model).abs() / model < 1e-3, "{mesh} {model}");
    }

    #[test]
    fn outline_that_runs_along_its_own_edge() {
        let ring = [
            [0.0, 0.0, 0.0],
            [-5.807, -0.999, 0.0],
            [-6.72, -3.532, 0.0],
            [-6.136, -6.924, 0.0],
            [-7.736, -6.347, 0.0],
            [-4.82, 1.738, 0.0],
        ];
        let (mesh, model) = ground_floor_area(&ring);
        assert!((mesh - model).abs() / model < 1e-3, "{mesh} {model}");
    }

    #[test]
    fn outline_that_crosses_itself() {
        let ring = [
            [0.0, 0.0, 0.0],
            [0.0, 10.0, 0.0],
            [10.0, 10.0, 0.0],
            [10.0, -0.1, 0.0],
            [9.9, 0.1, 0.0],
        ];
        let (mesh, model) = ground_floor_area(&ring);
        assert!((mesh - model).abs() / model < 1e-3, "{mesh} {model}");
    }

    #[test]
    fn paired_wall_kept_once() {
        let ring = south_wall(0.0, 4.0, 0.0, 3.0);
        let mut back = ring.clone();
        back.reverse();
        let text = zone("b_F0_dwelling_0")
            + &zone("b_F0_dwelling_1")
            + &surface(
                "Wall B",
                "Wall",
                "b_F0_dwelling_1",
                "Surface",
                "Wall A",
                &back,
            )
            + &surface(
                "Wall A",
                "Wall",
                "b_F0_dwelling_0",
                "Surface",
                "Wall B",
                &ring,
            );
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        assert!((area(&building, INNER_WALLS) - 12.0).abs() < 1e-6);
        assert_eq!(building.groups[INNER_WALLS].other, vec![1, 1]);
        assert_eq!(building.zones[0].ranges[INNER_WALLS], (0, 2));
        assert_eq!(building.zones[1].ranges[INNER_WALLS], (0, 0));
        assert_eq!(building.groups[OUTER_WALLS].triangle_count(), 0);
    }

    #[test]
    fn slab_belongs_to_the_zone_above() {
        let floor = [
            [0.0, 0.0, 3.0],
            [0.0, 4.0, 3.0],
            [5.0, 4.0, 3.0],
            [5.0, 0.0, 3.0],
        ];
        let mut ceiling = floor.to_vec();
        ceiling.reverse();
        let text = zone("b_F0_dwelling_0")
            + &zone("b_F1_dwelling_0")
            + &surface(
                "A ceiling",
                "Ceiling",
                "b_F0_dwelling_0",
                "Surface",
                "B floor",
                &ceiling,
            )
            + &surface(
                "B floor",
                "Floor",
                "b_F1_dwelling_0",
                "Surface",
                "A ceiling",
                &floor,
            );
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        assert_eq!(building.zones[1].ranges[FLOORS], (0, 2));
        assert_eq!(building.zones[0].ranges[FLOORS], (0, 0));
        assert_eq!(building.groups[FLOORS].other, vec![0, 0]);
        assert!((area(&building, FLOORS) - 20.0).abs() < 1e-6);
    }

    #[test]
    fn non_rectangular_window() {
        let mut text = zone("b_F0_dwelling_0");
        text += &surface(
            "W",
            "Wall",
            "b_F0_dwelling_0",
            "Outdoors",
            "",
            &south_wall(0.0, 10.0, 0.0, 3.0),
        );
        text += &window(
            "G",
            "W",
            &[[4.0, 0.0, 1.0], [6.0, 0.0, 1.0], [5.0, 0.0, 2.5]],
        );
        let building = build_from_bytes(text.as_bytes(), [0.0; 3]).unwrap();
        assert!((area(&building, OUTER_WALLS) - 28.5).abs() < 1e-6);
        assert!((area(&building, GLASS) - 1.5).abs() < 1e-6);
        for t in triangles(&building, OUTER_WALLS) {
            assert!(normal_area(&t).0[1] < -0.999);
        }
    }

    #[test]
    fn building_offset_is_kept_apart() {
        let text = zone("b_F0_whole")
            + &surface(
                "W",
                "Wall",
                "b_F0_whole",
                "Outdoors",
                "",
                &south_wall(5000.25, 5010.25, 0.0, 3.0),
            );
        let building = build_from_bytes(text.as_bytes(), [1000.0, 0.0, 0.0]).unwrap();
        assert_eq!(building.origin, [4005.25, 0.0, 1.5]);
        assert_eq!(building.step_mm, 1);
        assert_eq!(
            building.groups[OUTER_WALLS].positions.iter().max(),
            Some(&5000)
        );
    }

    fn single_wall(x0: f64, x1: f64) -> String {
        zone("b_F0_whole")
            + &surface(
                "W",
                "Wall",
                "b_F0_whole",
                "Outdoors",
                "",
                &south_wall(x0, x1, 0.0, 3.0),
            )
    }

    #[test]
    fn step_grows_with_the_building() {
        let narrow = build_from_bytes(single_wall(0.0, 65.534).as_bytes(), [0.0; 3]).unwrap();
        assert_eq!(narrow.step_mm, 1);
        let wide = build_from_bytes(single_wall(0.0, 328.0).as_bytes(), [0.0; 3]).unwrap();
        assert_eq!(wide.step_mm, 6);
        let widest = triangles(&wide, OUTER_WALLS)
            .iter()
            .flatten()
            .map(|p| p[0])
            .fold(0.0, f64::max);
        assert!((widest - 328.0).abs() <= 0.003);
    }

    #[test]
    fn failures_keep_their_reason() {
        assert!(matches!(
            build_from_bytes(single_wall(0.0, 1.0e12).as_bytes(), [0.0; 3]),
            Err(MeshError::Overflow)
        ));
        let out = build_buildings(&["does/not/exist.idf".to_string()], [0.0; 3]);
        assert!(matches!(out.as_slice(), [Err(MeshError::Read(_))]));
    }
}
