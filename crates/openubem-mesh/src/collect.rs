use std::collections::HashMap;

use openubem_idf::parser::{RawIdfObject, parse_idf_bytes};

use crate::MeshError;
use crate::pack::{BOUNDARY_ADIABATIC, BOUNDARY_GROUND, BOUNDARY_OUTDOORS, BOUNDARY_SURFACE};
use crate::pack::{FLOORS, INNER_WALLS, NO_ZONE, OUTER_WALLS, ROOFS};

const SURFACE_FIRST_VERTEX: usize = 11;
const WINDOW_FIRST_VERTEX: usize = 9;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum SurfaceKind {
    Wall,
    Floor,
    Roof,
    Ceiling,
}

pub(crate) struct ZoneInfo {
    pub name: String,
    pub storey: Option<u32>,
    pub flat: Option<u32>,
}

pub(crate) struct Surface {
    pub name: String,
    pub key: String,
    pub kind: SurfaceKind,
    pub zone: usize,
    pub boundary: u8,
    pub partner: String,
    pub ring: Vec<[f64; 3]>,
    pub windows: Vec<usize>,
}

pub(crate) struct Model {
    pub zones: Vec<ZoneInfo>,
    pub surfaces: Vec<Surface>,
    pub windows: Vec<Vec<[f64; 3]>>,
}

pub(crate) struct Face {
    pub surface: usize,
    pub group: usize,
    pub zone: u16,
    pub other: u16,
}

fn model_error<T>(message: String) -> Result<T, MeshError> {
    Err(MeshError::Model(message))
}

fn field(object: &RawIdfObject, index: usize) -> &str {
    object.fields.get(index).map_or("", String::as_str)
}

fn number(text: &str) -> Result<f64, MeshError> {
    match text.parse::<f64>() {
        Ok(value) if value.is_finite() => Ok(value),
        _ => model_error(format!("not a number: '{text}'")),
    }
}

fn ring(object: &RawIdfObject, first: usize) -> Result<Vec<[f64; 3]>, MeshError> {
    let mut values = object.fields.get(first..).unwrap_or(&[]);
    while values.last().is_some_and(String::is_empty) {
        values = &values[..values.len() - 1];
    }
    if values.len() < 9 || values.len() % 3 != 0 {
        return model_error(format!("bad vertex list on '{}'", field(object, 0)));
    }
    values
        .chunks_exact(3)
        .map(|c| Ok([number(&c[0])?, number(&c[1])?, number(&c[2])?]))
        .collect()
}

fn zone_labels(name: &str) -> (Option<u32>, Option<u32>) {
    let lower = name.to_ascii_lowercase();
    let leading = |text: &str| -> Option<u32> {
        let digits: String = text.chars().take_while(char::is_ascii_digit).collect();
        digits.parse().ok()
    };
    let storey = lower
        .match_indices("_f")
        .filter_map(|(at, _)| leading(&lower[at + 2..]))
        .last();
    let flat = lower
        .rfind("_dwelling_")
        .and_then(|at| leading(&lower[at + 10..]));
    (storey, flat)
}

fn check_coordinates(objects: &[RawIdfObject]) -> Result<(), MeshError> {
    let relative = objects.iter().any(|o| {
        o.obj_type == "GLOBALGEOMETRYRULES" && field(o, 2).eq_ignore_ascii_case("relative")
    });
    if !relative {
        return Ok(());
    }
    let shifted = objects.iter().any(|o| {
        let range = match o.obj_type.as_str() {
            "ZONE" => 1..5,
            "BUILDING" => 1..2,
            _ => return false,
        };
        range
            .into_iter()
            .any(|i| field(o, i).parse::<f64>().is_ok_and(|v| v != 0.0))
    });
    if shifted {
        return model_error("relative coordinates with a moved or turned zone".to_string());
    }
    Ok(())
}

pub(crate) fn collect(bytes: &[u8]) -> Result<Model, MeshError> {
    let objects = parse_idf_bytes(bytes);
    check_coordinates(&objects)?;

    let mut zones = Vec::new();
    let mut zone_index: HashMap<String, usize> = HashMap::new();
    for object in objects.iter().filter(|o| o.obj_type == "ZONE") {
        let name = field(object, 0).to_string();
        let (storey, flat) = zone_labels(&name);
        zone_index.insert(name.to_ascii_uppercase(), zones.len());
        zones.push(ZoneInfo { name, storey, flat });
    }

    let mut surfaces: Vec<Surface> = Vec::new();
    let mut surface_index: HashMap<String, usize> = HashMap::new();
    for object in objects
        .iter()
        .filter(|o| o.obj_type == "BUILDINGSURFACE:DETAILED")
    {
        let name = field(object, 0).to_string();
        let key = name.to_ascii_uppercase();
        let kind = match field(object, 1).to_ascii_lowercase().as_str() {
            "wall" => SurfaceKind::Wall,
            "floor" => SurfaceKind::Floor,
            "roof" => SurfaceKind::Roof,
            "ceiling" => SurfaceKind::Ceiling,
            other => return model_error(format!("unknown surface type '{other}' on '{name}'")),
        };
        let Some(&zone) = zone_index.get(&field(object, 3).to_ascii_uppercase()) else {
            return model_error(format!("surface '{name}' names a missing zone"));
        };
        let boundary = match field(object, 5).to_ascii_lowercase().as_str() {
            "outdoors" => BOUNDARY_OUTDOORS,
            "surface" => BOUNDARY_SURFACE,
            "adiabatic" => BOUNDARY_ADIABATIC,
            "ground" => BOUNDARY_GROUND,
            other => return model_error(format!("unknown boundary '{other}' on '{name}'")),
        };
        surface_index.insert(key.clone(), surfaces.len());
        surfaces.push(Surface {
            name,
            key,
            kind,
            zone,
            boundary,
            partner: field(object, 6).to_ascii_uppercase(),
            ring: ring(object, SURFACE_FIRST_VERTEX)?,
            windows: Vec::new(),
        });
    }
    if surfaces.is_empty() {
        return model_error("model has no BuildingSurface:Detailed".to_string());
    }

    let mut windows = Vec::new();
    for object in objects
        .iter()
        .filter(|o| o.obj_type == "FENESTRATIONSURFACE:DETAILED")
    {
        let name = field(object, 0);
        let kind = field(object, 1).to_ascii_lowercase();
        if kind != "window" && kind != "glassdoor" {
            return model_error(format!("unsupported opening type '{kind}' on '{name}'"));
        }
        let multiplier = field(object, 7);
        if !multiplier.is_empty() && number(multiplier)? != 1.0 {
            return model_error(format!("window multiplier is not 1 on '{name}'"));
        }
        let Some(&host) = surface_index.get(&field(object, 3).to_ascii_uppercase()) else {
            return model_error(format!("window '{name}' names a missing surface"));
        };
        surfaces[host].windows.push(windows.len());
        windows.push(ring(object, WINDOW_FIRST_VERTEX)?);
    }

    for object in &objects {
        if matches!(
            object.obj_type.as_str(),
            "WINDOW" | "WALL:DETAILED" | "ROOFCEILING:DETAILED" | "FLOOR:DETAILED"
        ) {
            return model_error(format!("unsupported geometry object '{}'", object.raw_type));
        }
    }

    Ok(Model {
        zones,
        surfaces,
        windows,
    })
}

pub(crate) fn faces(model: &Model) -> Result<Vec<Face>, MeshError> {
    let index: HashMap<&str, usize> = model
        .surfaces
        .iter()
        .enumerate()
        .map(|(i, s)| (s.key.as_str(), i))
        .collect();
    let mut out = Vec::with_capacity(model.surfaces.len());
    for (at, surface) in model.surfaces.iter().enumerate() {
        let mut partner = None;
        if surface.boundary == BOUNDARY_SURFACE {
            let Some(&found) = index.get(surface.partner.as_str()) else {
                return model_error(format!(
                    "surface '{}' names a missing partner",
                    surface.name
                ));
            };
            if found != at {
                let twin = &model.surfaces[found];
                if twin.partner == surface.key && surface.name > twin.name {
                    if !surface.windows.is_empty() {
                        return model_error(format!(
                            "window on the dropped side '{}'",
                            surface.name
                        ));
                    }
                    continue;
                }
                partner = Some(twin);
            }
        }
        let paired = surface.boundary == BOUNDARY_SURFACE;
        let group = match surface.kind {
            SurfaceKind::Wall if paired => INNER_WALLS,
            SurfaceKind::Wall => OUTER_WALLS,
            SurfaceKind::Floor => FLOORS,
            SurfaceKind::Roof | SurfaceKind::Ceiling if paired => FLOORS,
            SurfaceKind::Roof | SurfaceKind::Ceiling => ROOFS,
        };
        let mut zone = surface.zone as u16;
        let mut other = partner.map_or(NO_ZONE, |p| p.zone as u16);
        if group == FLOORS && surface.kind != SurfaceKind::Floor {
            if let Some(twin) = partner.filter(|p| p.kind == SurfaceKind::Floor) {
                zone = twin.zone as u16;
                other = surface.zone as u16;
            }
        }
        out.push(Face {
            surface: at,
            group,
            zone,
            other,
        });
    }
    Ok(out)
}
