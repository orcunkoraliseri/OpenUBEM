use openubem_idf::parser::newell_area_and_normal;

use crate::MeshError;
use crate::collect::{Model, SurfaceKind, faces};
use crate::openings::{Point, Triangle, opening, surface_triangles};

pub const OUTER_WALLS: usize = 0;
pub const INNER_WALLS: usize = 1;
pub const FLOORS: usize = 2;
pub const ROOFS: usize = 3;
pub const GLASS: usize = 4;
pub const FRAMES: usize = 5;
pub const GROUP_NAMES: [&str; 6] = [
    "outer_walls",
    "inner_walls",
    "floors",
    "roofs",
    "glass",
    "frames",
];

pub const BOUNDARY_OUTDOORS: u8 = 0;
pub const BOUNDARY_SURFACE: u8 = 1;
pub const BOUNDARY_ADIABATIC: u8 = 2;
pub const BOUNDARY_GROUND: u8 = 3;

pub const NO_ZONE: u16 = u16::MAX;

#[derive(Debug, Default, Clone)]
pub struct Group {
    pub positions: Vec<i16>,
    pub other: Vec<u16>,
    pub kind: Vec<u8>,
    pub item: Vec<u16>,
}

impl Group {
    pub fn triangle_count(&self) -> usize {
        self.kind.len()
    }
}

#[derive(Debug, Clone)]
pub struct Zone {
    pub name: String,
    pub storey: Option<u32>,
    pub flat: Option<u32>,
    pub floor_area: f64,
    pub ranges: [(u32, u32); 6],
}

#[derive(Debug, Clone)]
pub struct Building {
    pub origin: [f64; 3],
    pub step_mm: u32,
    pub zones: Vec<Zone>,
    pub groups: [Group; 6],
}

struct Item {
    group: usize,
    zone: u16,
    other: u16,
    kind: u8,
    item: u16,
    triangles: Vec<Triangle>,
}

fn own_frame(items: &[Item]) -> (Point, u32) {
    let mut low = [f64::INFINITY; 3];
    let mut high = [f64::NEG_INFINITY; 3];
    for point in items.iter().flat_map(|i| i.triangles.iter().flatten()) {
        for axis in 0..3 {
            low[axis] = low[axis].min(point[axis]);
            high[axis] = high[axis].max(point[axis]);
        }
    }
    if low[0] > high[0] {
        return ([0.0; 3], 1);
    }
    let origin: Point = std::array::from_fn(|a| ((low[a] + high[a]) * 500.0).round() / 1000.0);
    let half_width_mm = (0..3)
        .map(|a| (high[a] - origin[a]).max(origin[a] - low[a]) * 1000.0)
        .fold(0.0, f64::max);
    let half_width_mm = (half_width_mm * 1000.0).round() / 1000.0;
    let step_mm = (half_width_mm / f64::from(i16::MAX)).ceil().max(1.0);
    (origin, step_mm as u32)
}

pub(crate) fn pack(model: &Model, city_origin: [f64; 3]) -> Result<Building, MeshError> {
    let limit = usize::from(u16::MAX);
    if model.zones.len() >= limit || model.surfaces.len() >= limit || model.windows.len() >= limit {
        return Err(MeshError::Model(
            "too many zones, surfaces or windows".to_string(),
        ));
    }
    let mut items = Vec::new();
    for face in faces(model)? {
        let surface = &model.surfaces[face.surface];
        let holes: Vec<&[Point]> = surface
            .windows
            .iter()
            .map(|&w| model.windows[w].as_slice())
            .collect();
        items.push(Item {
            group: face.group,
            zone: face.zone,
            other: face.other,
            kind: surface.boundary,
            item: face.surface as u16,
            triangles: surface_triangles(&surface.ring, &holes)?,
        });
        for &window in &surface.windows {
            let parts = opening(&surface.ring, &model.windows[window])?;
            for (group, triangles) in [(GLASS, parts.glass), (FRAMES, parts.frame)] {
                items.push(Item {
                    group,
                    zone: face.zone,
                    other: face.other,
                    kind: surface.boundary,
                    item: window as u16,
                    triangles,
                });
            }
        }
    }
    items.sort_by_key(|i| (i.group, i.zone));
    let (origin, step_mm) = own_frame(&items);

    let mut zones: Vec<Zone> = model
        .zones
        .iter()
        .map(|z| Zone {
            name: z.name.clone(),
            storey: z.storey,
            flat: z.flat,
            floor_area: 0.0,
            ranges: [(0, 0); 6],
        })
        .collect();
    for surface in model
        .surfaces
        .iter()
        .filter(|s| s.kind == SurfaceKind::Floor)
    {
        zones[surface.zone].floor_area += newell_area_and_normal(&surface.ring).0;
    }

    let mut groups: [Group; 6] = Default::default();
    for item in &items {
        let group = &mut groups[item.group];
        let range = &mut zones[usize::from(item.zone)].ranges[item.group];
        if range.1 == 0 {
            range.0 = group.triangle_count() as u32;
        }
        range.1 += item.triangles.len() as u32;
        for triangle in &item.triangles {
            for point in triangle {
                for axis in 0..3 {
                    let steps =
                        ((point[axis] - origin[axis]) * 1000.0 / f64::from(step_mm)).round();
                    if !(f64::from(i16::MIN)..=f64::from(i16::MAX)).contains(&steps) {
                        return Err(MeshError::Overflow);
                    }
                    group.positions.push(steps as i16);
                }
            }
            group.other.push(item.other);
            group.kind.push(item.kind);
            group.item.push(item.item);
        }
    }

    Ok(Building {
        origin: [
            origin[0] - city_origin[0],
            origin[1] - city_origin[1],
            origin[2] - city_origin[2],
        ],
        step_mm,
        zones,
        groups,
    })
}
