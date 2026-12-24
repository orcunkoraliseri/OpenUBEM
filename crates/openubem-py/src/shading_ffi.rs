//! PyO3 FFI bindings for `openubem-shading`.

use numpy::{PyArray1, PyArray2, PyArrayMethods, PyReadonlyArray1, PyReadonlyArray2, PyUntypedArrayMethods};
use openubem_shading::{
    compute_bre_vsc, compute_exterior_shading, compute_one_bounce_reflection,
    compute_wdr_obstruction,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

fn to_vec3(arr: &PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let shape = arr.shape();
    if shape.len() != 2 || shape[1] != 3 {
        return Err(PyValueError::new_err(format!(
            "{name} must have shape [N, 3], got {shape:?}"
        )));
    }
    let view = arr.as_array();
    let n = shape[0];
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let p = [view[[i, 0]], view[[i, 1]], view[[i, 2]]];
        if !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite() {
            return Err(PyValueError::new_err(format!(
                "{name} contains non-finite value at row {i}"
            )));
        }
        out.push(p);
    }
    Ok(out)
}

fn validate_offsets(offsets: &[u32], n_verts: usize, name: &str) -> PyResult<()> {
    if offsets.is_empty() {
        return Err(PyValueError::new_err(format!("{name} must have len >= 1")));
    }
    let mut prev = offsets[0];
    if prev != 0 {
        return Err(PyValueError::new_err(format!("{name}[0] must be 0, got {prev}")));
    }
    for (idx, &cur) in offsets.iter().enumerate().skip(1) {
        if cur < prev || (cur as usize) > n_verts {
            return Err(PyValueError::new_err(format!(
                "{name}[{idx}]={cur} invalid (prev={prev}, n_verts={n_verts})"
            )));
        }
        prev = cur;
    }
    Ok(())
}

/// Compute exterior solar beam sunlit fractions `[8760, S]` (`float32`) and diffuse sky factors `[S]` (`float64`).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn shading_compute_exterior<'py>(
    py: Python<'py>,
    target_verts_flat: PyReadonlyArray2<'py, f64>,
    target_offsets: PyReadonlyArray1<'py, u32>,
    target_normals: PyReadonlyArray2<'py, f64>,
    target_sun_exposed: PyReadonlyArray1<'py, bool>,
    occ_verts_flat: PyReadonlyArray2<'py, f64>,
    occ_offsets: PyReadonlyArray1<'py, u32>,
    solcos_hourly: PyReadonlyArray2<'py, f64>,
    periodic_days: usize,
    n_grid: usize,
    n_sky_rays: usize,
) -> PyResult<(Py<PyArray2<f32>>, Py<PyArray1<f64>>)> {
    let t_verts = to_vec3(&target_verts_flat, "target_verts_flat")?;
    let t_offsets: Vec<u32> = target_offsets.as_array().iter().copied().collect();
    validate_offsets(&t_offsets, t_verts.len(), "target_offsets")?;

    let n_surf = t_offsets.len() - 1;
    let t_normals = to_vec3(&target_normals, "target_normals")?;
    if t_normals.len() != n_surf {
        return Err(PyValueError::new_err(format!(
            "target_normals rows ({}) != target surface count ({n_surf})",
            t_normals.len()
        )));
    }
    let t_sun_exposed: Vec<bool> = target_sun_exposed.as_array().iter().copied().collect();
    if t_sun_exposed.len() != n_surf {
        return Err(PyValueError::new_err(format!(
            "target_sun_exposed len ({}) != target surface count ({n_surf})",
            t_sun_exposed.len()
        )));
    }

    let o_verts = to_vec3(&occ_verts_flat, "occ_verts_flat")?;
    let o_offsets: Vec<u32> = occ_offsets.as_array().iter().copied().collect();
    validate_offsets(&o_offsets, o_verts.len(), "occ_offsets")?;

    let solcos = to_vec3(&solcos_hourly, "solcos_hourly")?;
    if solcos.len() != 8760 {
        return Err(PyValueError::new_err(format!(
            "solcos_hourly must have 8760 rows, got {}",
            solcos.len()
        )));
    }

    let res = py.detach(move || {
        compute_exterior_shading(
            &t_verts,
            &t_offsets,
            &t_normals,
            &t_sun_exposed,
            &o_verts,
            &o_offsets,
            &solcos,
            periodic_days,
            n_grid,
            n_sky_rays,
        )
    });

    let sunlit_arr = PyArray1::from_vec(py, res.sunlit_hr)
        .reshape([8760, n_surf])?
        .unbind();
    let dif_arr = PyArray1::from_vec(py, res.dif_sky).unbind();
    Ok((sunlit_arr, dif_arr))
}

fn to_finite_f64_vec(arr: &PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let mut out = Vec::with_capacity(arr.len());
    for (idx, &v) in arr.as_array().iter().enumerate() {
        if !v.is_finite() {
            return Err(PyValueError::new_err(format!(
                "{name} contains non-finite value at index {idx}"
            )));
        }
        out.push(v);
    }
    Ok(out)
}

/// Compute BRE BR 209:2022 CIE overcast Vertical Sky Component (%) at query points `[N]`.
#[pyfunction]
#[pyo3(signature = (points, normals, occ_verts_flat, occ_offsets, reinhart_mf=4))]
pub fn shading_compute_bre_vsc<'py>(
    py: Python<'py>,
    points: PyReadonlyArray2<'py, f64>,
    normals: PyReadonlyArray2<'py, f64>,
    occ_verts_flat: PyReadonlyArray2<'py, f64>,
    occ_offsets: PyReadonlyArray1<'py, u32>,
    reinhart_mf: usize,
) -> PyResult<Py<PyArray1<f64>>> {
    let pts = to_vec3(&points, "points")?;
    let nrms = to_vec3(&normals, "normals")?;
    if nrms.len() != pts.len() {
        return Err(PyValueError::new_err(format!(
            "normals rows ({}) != points rows ({})",
            nrms.len(),
            pts.len()
        )));
    }
    let o_verts = to_vec3(&occ_verts_flat, "occ_verts_flat")?;
    let o_offsets: Vec<u32> = occ_offsets.as_array().iter().copied().collect();
    validate_offsets(&o_offsets, o_verts.len(), "occ_offsets")?;

    let mf = reinhart_mf.max(1);
    let out = py.detach(move || compute_bre_vsc(&pts, &nrms, &o_verts, &o_offsets, mf));
    Ok(PyArray1::from_vec(py, out).unbind())
}

/// Compute 1-bounce Lambertian exterior solar reflection `(annual_kwh_m2, peak_w_m2, hit_fraction)`.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (
    points,
    normals,
    occ_verts_flat,
    occ_offsets,
    occ_albedos,
    occ_normals,
    sun_dirs,
    dni,
    dhi,
    reinhart_mf=2,
    residual_cap=1.05,
    max_dist_m=1200.0
))]
pub fn shading_compute_one_bounce<'py>(
    py: Python<'py>,
    points: PyReadonlyArray2<'py, f64>,
    normals: PyReadonlyArray2<'py, f64>,
    occ_verts_flat: PyReadonlyArray2<'py, f64>,
    occ_offsets: PyReadonlyArray1<'py, u32>,
    occ_albedos: PyReadonlyArray1<'py, f64>,
    occ_normals: PyReadonlyArray2<'py, f64>,
    sun_dirs: PyReadonlyArray2<'py, f64>,
    dni: PyReadonlyArray1<'py, f64>,
    dhi: PyReadonlyArray1<'py, f64>,
    reinhart_mf: usize,
    residual_cap: f64,
    max_dist_m: f64,
) -> PyResult<(Py<PyArray1<f64>>, Py<PyArray1<f64>>, Py<PyArray1<f64>>)> {
    let pts = to_vec3(&points, "points")?;
    let nrms = to_vec3(&normals, "normals")?;
    if nrms.len() != pts.len() {
        return Err(PyValueError::new_err(format!(
            "normals rows ({}) != points rows ({})",
            nrms.len(),
            pts.len()
        )));
    }
    let o_verts = to_vec3(&occ_verts_flat, "occ_verts_flat")?;
    let o_offsets: Vec<u32> = occ_offsets.as_array().iter().copied().collect();
    validate_offsets(&o_offsets, o_verts.len(), "occ_offsets")?;

    let n_occ = o_offsets.len() - 1;
    let o_albedos = to_finite_f64_vec(&occ_albedos, "occ_albedos")?;
    if o_albedos.len() != n_occ {
        return Err(PyValueError::new_err(format!(
            "occ_albedos len ({}) != occluder polygon count ({n_occ})",
            o_albedos.len()
        )));
    }
    let o_normals = to_vec3(&occ_normals, "occ_normals")?;
    if o_normals.len() != n_occ {
        return Err(PyValueError::new_err(format!(
            "occ_normals rows ({}) != occluder polygon count ({n_occ})",
            o_normals.len()
        )));
    }

    let s_dirs = to_vec3(&sun_dirs, "sun_dirs")?;
    let dni_v = to_finite_f64_vec(&dni, "dni")?;
    let dhi_v = to_finite_f64_vec(&dhi, "dhi")?;
    if s_dirs.len() != dni_v.len() || dhi_v.len() != dni_v.len() {
        return Err(PyValueError::new_err(format!(
            "sun_dirs ({}), dni ({}), and dhi ({}) must have equal length",
            s_dirs.len(),
            dni_v.len(),
            dhi_v.len()
        )));
    }
    if !residual_cap.is_finite() || !max_dist_m.is_finite() || max_dist_m <= 0.0 {
        return Err(PyValueError::new_err(
            "residual_cap and max_dist_m must be finite with max_dist_m > 0",
        ));
    }

    let mf = reinhart_mf.max(1);
    let res = py.detach(move || {
        compute_one_bounce_reflection(
            &pts,
            &nrms,
            &o_verts,
            &o_offsets,
            &o_albedos,
            &o_normals,
            &s_dirs,
            &dni_v,
            &dhi_v,
            mf,
            residual_cap,
            max_dist_m,
        )
    });
    Ok((
        PyArray1::from_vec(py, res.annual_kwh_m2).unbind(),
        PyArray1::from_vec(py, res.peak_w_m2).unbind(),
        PyArray1::from_vec(py, res.hit_fraction).unbind(),
    ))
}

/// Compute BS EN ISO 15927-3 upwind obstruction distances (m) and shelter factors `O_k`.
#[pyfunction]
#[pyo3(signature = (points, normals, occ_verts_flat, occ_offsets, max_dist_m=250.0))]
pub fn shading_compute_wdr_obstruction<'py>(
    py: Python<'py>,
    points: PyReadonlyArray2<'py, f64>,
    normals: PyReadonlyArray2<'py, f64>,
    occ_verts_flat: PyReadonlyArray2<'py, f64>,
    occ_offsets: PyReadonlyArray1<'py, u32>,
    max_dist_m: f64,
) -> PyResult<(Py<PyArray1<f64>>, Py<PyArray1<f64>>)> {
    let pts = to_vec3(&points, "points")?;
    let nrms = to_vec3(&normals, "normals")?;
    if nrms.len() != pts.len() {
        return Err(PyValueError::new_err(format!(
            "normals rows ({}) != points rows ({})",
            nrms.len(),
            pts.len()
        )));
    }
    let o_verts = to_vec3(&occ_verts_flat, "occ_verts_flat")?;
    let o_offsets: Vec<u32> = occ_offsets.as_array().iter().copied().collect();
    validate_offsets(&o_offsets, o_verts.len(), "occ_offsets")?;
    if !max_dist_m.is_finite() || max_dist_m <= 0.0 {
        return Err(PyValueError::new_err("max_dist_m must be positive and finite"));
    }

    let (dists, factors) = py.detach(move || {
        compute_wdr_obstruction(&pts, &nrms, &o_verts, &o_offsets, max_dist_m)
    });
    Ok((
        PyArray1::from_vec(py, dists).unbind(),
        PyArray1::from_vec(py, factors).unbind(),
    ))
}
