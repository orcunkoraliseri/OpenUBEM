use openubem_mesh::{Building, GROUP_NAMES, MeshError, build_buildings};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList};

fn le_bytes<T: Copy, const N: usize>(values: &[T], to: fn(T) -> [u8; N]) -> Vec<u8> {
    values.iter().flat_map(|&v| to(v)).collect()
}

fn building_dict<'py>(
    py: Python<'py>,
    path: &str,
    result: Result<Building, MeshError>,
) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    out.set_item("path", path)?;
    let zones = PyList::empty(py);
    let groups = PyDict::new(py);
    match result {
        Err(error) => {
            out.set_item("error", error.to_string())?;
            out.set_item("origin", py.None())?;
            out.set_item("step_mm", py.None())?;
        }
        Ok(building) => {
            out.set_item("error", py.None())?;
            out.set_item("origin", building.origin)?;
            out.set_item("step_mm", building.step_mm)?;
            for zone in &building.zones {
                let record = PyDict::new(py);
                record.set_item("name", &zone.name)?;
                record.set_item("storey", zone.storey)?;
                record.set_item("flat", zone.flat)?;
                record.set_item("floor_area", zone.floor_area)?;
                let ranges = PyDict::new(py);
                for (name, range) in GROUP_NAMES.iter().zip(zone.ranges) {
                    ranges.set_item(name, range)?;
                }
                record.set_item("ranges", ranges)?;
                zones.append(record)?;
            }
            for (name, group) in GROUP_NAMES.iter().zip(&building.groups) {
                let buffers = PyDict::new(py);
                let positions = le_bytes(&group.positions, i16::to_le_bytes);
                let other = le_bytes(&group.other, u16::to_le_bytes);
                let item = le_bytes(&group.item, u16::to_le_bytes);
                buffers.set_item("positions", PyBytes::new(py, &positions))?;
                buffers.set_item("other", PyBytes::new(py, &other))?;
                buffers.set_item("kind", PyBytes::new(py, &group.kind))?;
                buffers.set_item("item", PyBytes::new(py, &item))?;
                groups.set_item(name, buffers)?;
            }
        }
    }
    out.set_item("zones", zones)?;
    out.set_item("groups", groups)?;
    Ok(out)
}

#[pyfunction]
#[pyo3(signature = (paths, city_origin=None))]
pub fn mesh_build_buildings<'py>(
    py: Python<'py>,
    paths: Vec<String>,
    city_origin: Option<[f64; 3]>,
) -> PyResult<Bound<'py, PyList>> {
    let origin = city_origin.unwrap_or([0.0; 3]);
    let results = py.detach(|| build_buildings(&paths, origin));
    let out = PyList::empty(py);
    for (path, result) in paths.iter().zip(results) {
        out.append(building_dict(py, path, result)?)?;
    }
    Ok(out)
}
