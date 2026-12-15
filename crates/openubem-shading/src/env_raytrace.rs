//! Urban ray-tracing extensions: BRE BR 209:2022 VSC, 1-bounce diffuse reflection,
//! and BS EN ISO 15927-3 upwind WDR obstruction distance & shelter factor `O_k`.

use std::collections::{HashMap, HashSet};
use std::f64::consts::PI;

use rayon::prelude::*;

use crate::bvh::DistrictShadingBvh;

const T_EPS_M: f64 = 1.0e-3;
const NORMAL_NUDGE_M: f64 = 2.0e-3;
const WDR_NUDGE_M: f64 = 0.15;
const TREGENZA_AZ_COUNTS: [usize; 7] = [30, 30, 24, 24, 18, 12, 6];

/// Discrete Reinhart sky patch with unit direction vector and solid angle (sr).
#[derive(Debug, Clone, Copy)]
pub struct SkyPatch {
    pub dir: [f64; 3],
    pub elev_rad: f64,
    pub az_rad: f64,
    pub solid_angle: f64,
}

/// Output arrays from 1-bounce Lambertian exterior solar reflection.
#[derive(Debug, Clone)]
pub struct Bounce1Result {
    pub annual_kwh_m2: Vec<f64>,
    pub peak_w_m2: Vec<f64>,
    pub hit_fraction: Vec<f64>,
}

#[inline]
fn normalize3(v: [f64; 3]) -> Option<[f64; 3]> {
    let n2 = v[0] * v[0] + v[1] * v[1] + v[2] * v[2];
    if n2 <= 1.0e-24 {
        return None;
    }
    let inv = 1.0 / n2.sqrt();
    Some([v[0] * inv, v[1] * inv, v[2] * inv])
}

#[inline]
fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn triangulate_with_poly_ids(
    verts_flat: &[[f64; 3]],
    poly_offsets: &[u32],
) -> (Vec<[[f64; 3]; 3]>, Vec<u32>, Vec<[f64; 3]>) {
    let n_polys = poly_offsets.len().saturating_sub(1);
    let mut tris = Vec::with_capacity(n_polys * 2);
    let mut tri_poly_id = Vec::with_capacity(n_polys * 2);
    let mut poly_centroids = vec![[0.0_f64; 3]; n_polys];

    for p in 0..n_polys {
        let start = poly_offsets[p] as usize;
        let end = poly_offsets[p + 1] as usize;
        let n = end.saturating_sub(start);
        if n == 0 {
            continue;
        }
        let mut cx = 0.0_f64;
        let mut cy = 0.0_f64;
        let mut cz = 0.0_f64;
        for &v in &verts_flat[start..end] {
            cx += v[0];
            cy += v[1];
            cz += v[2];
        }
        let inv_n = 1.0 / (n as f64);
        poly_centroids[p] = [cx * inv_n, cy * inv_n, cz * inv_n];

        if n < 3 {
            continue;
        }
        let v0 = verts_flat[start];
        for i in 0..(n - 2) {
            tris.push([v0, verts_flat[start + i + 1], verts_flat[start + i + 2]]);
            tri_poly_id.push(p as u32);
        }
    }

    (tris, tri_poly_id, poly_centroids)
}

/// Build Reinhart MF:m subdivision of Tregenza 145-patch sky dome (`mf=1 -> 145`, `mf=2 -> 577`, `mf=4 -> 2305`).
pub fn build_reinhart_sky(mf: usize) -> Vec<SkyPatch> {
    let m = mf.max(1);
    let mut patches = Vec::new();
    let d_alt_deg = 12.0 / (m as f64);

    for (band_idx, &base_az) in TREGENZA_AZ_COUNTS.iter().enumerate() {
        let n_az = base_az * m;
        let d_az = 2.0 * PI / (n_az as f64);
        for sub in 0..m {
            let el0 = ((band_idx as f64) * 12.0 + (sub as f64) * d_alt_deg).to_radians();
            let el1 =
                ((band_idx as f64) * 12.0 + ((sub + 1) as f64) * d_alt_deg).to_radians();
            let el_mid = 0.5 * (el0 + el1);
            let d_omega = d_az * (el1.sin() - el0.sin());
            let cos_el = el_mid.cos();
            let sin_el = el_mid.sin();
            for j in 0..n_az {
                let az = (j as f64 + 0.5) * d_az;
                let dir = normalize3([cos_el * az.sin(), cos_el * az.cos(), sin_el])
                    .unwrap_or([0.0, 0.0, 1.0]);
                patches.push(SkyPatch {
                    dir,
                    elev_rad: el_mid,
                    az_rad: az,
                    solid_angle: d_omega,
                });
            }
        }
    }

    let el84 = 84.0_f64.to_radians();
    let d_omega_cap = 2.0 * PI * (1.0 - el84.sin());
    patches.push(SkyPatch {
        dir: [0.0, 0.0, 1.0],
        elev_rad: 87.0_f64.to_radians(),
        az_rad: 0.0,
        solid_angle: d_omega_cap,
    });
    patches
}

/// Compute BRE BR 209:2022 CIE overcast Vertical Sky Component (%) at query points.
pub fn compute_bre_vsc(
    points: &[[f64; 3]],
    normals: &[[f64; 3]],
    occ_verts_flat: &[[f64; 3]],
    occ_offsets: &[u32],
    reinhart_mf: usize,
) -> Vec<f64> {
    if points.is_empty() {
        return Vec::new();
    }
    let patches = build_reinhart_sky(reinhart_mf);
    let mut denom = 0.0_f64;
    let mut patch_lum_dw = Vec::with_capacity(patches.len());
    for p in &patches {
        let sin_el = p.elev_rad.sin();
        let lum = (1.0 + 2.0 * sin_el) / 3.0;
        let l_dw = lum * p.solid_angle;
        patch_lum_dw.push(l_dw);
        denom += l_dw * sin_el;
    }

    let (tris, _, _) = triangulate_with_poly_ids(occ_verts_flat, occ_offsets);
    let bvh = DistrictShadingBvh::build(&tris);

    (0..points.len())
        .into_par_iter()
        .map(|i| {
            let Some(n) = normalize3(normals[i]) else {
                return 0.0;
            };
            let pt = points[i];
            let origin = [
                pt[0] + NORMAL_NUDGE_M * n[0],
                pt[1] + NORMAL_NUDGE_M * n[1],
                pt[2] + NORMAL_NUDGE_M * n[2],
            ];
            let mut num = 0.0_f64;
            for (m, patch) in patches.iter().enumerate() {
                let cos_i = dot3(n, patch.dir);
                if cos_i <= 0.0 {
                    continue;
                }
                if !bvh.is_occluded(origin, patch.dir, T_EPS_M) {
                    num += patch_lum_dw[m] * cos_i;
                }
            }
            if denom > 1.0e-12 {
                100.0 * num / denom
            } else {
                0.0
            }
        })
        .collect()
}

/// Compute 1-bounce Lambertian exterior solar reflection across hourly DNI/DHI series.
#[allow(clippy::too_many_arguments)]
pub fn compute_one_bounce_reflection(
    points: &[[f64; 3]],
    normals: &[[f64; 3]],
    occ_verts_flat: &[[f64; 3]],
    occ_offsets: &[u32],
    occ_albedos: &[f64],
    occ_normals: &[[f64; 3]],
    sun_dirs: &[[f64; 3]],
    dni: &[f64],
    dhi: &[f64],
    reinhart_mf: usize,
    residual_cap: f64,
    max_dist_m: f64,
) -> Bounce1Result {
    let n_pts = points.len();
    if n_pts == 0 || occ_offsets.len() <= 1 || dni.is_empty() {
        return Bounce1Result {
            annual_kwh_m2: vec![0.0; n_pts],
            peak_w_m2: vec![0.0; n_pts],
            hit_fraction: vec![0.0; n_pts],
        };
    }

    let (tris, tri_poly_id, poly_centroids) =
        triangulate_with_poly_ids(occ_verts_flat, occ_offsets);
    if tris.is_empty() {
        return Bounce1Result {
            annual_kwh_m2: vec![0.0; n_pts],
            peak_w_m2: vec![0.0; n_pts],
            hit_fraction: vec![0.0; n_pts],
        };
    }

    let bvh = DistrictShadingBvh::build(&tris);
    let patches = build_reinhart_sky(reinhart_mf);
    let n_occ_polys = poly_centroids.len();
    let n_hrs = dni.len();
    let cap = residual_cap.max(1.0);

    // Phase 1: trace sky patches from each target point to find occluder hits & view weights.
    struct PointWeights {
        weights: Vec<(usize, f64)>,
        mult: f64,
        hit_frac: f64,
    }

    let point_data: Vec<PointWeights> = (0..n_pts)
        .into_par_iter()
        .map(|k| {
            let Some(nk) = normalize3(normals[k]) else {
                return PointWeights {
                    weights: Vec::new(),
                    mult: 1.0,
                    hit_frac: 0.0,
                };
            };
            let pt = points[k];
            let origin = [
                pt[0] + NORMAL_NUDGE_M * nk[0],
                pt[1] + NORMAL_NUDGE_M * nk[1],
                pt[2] + NORMAL_NUDGE_M * nk[2],
            ];
            let mut weights_map: HashMap<usize, f64> = HashMap::new();
            let mut sky_w = 0.0_f64;
            let mut hit_w = 0.0_f64;
            let mut denom_w = 0.0_f64;
            let mut rho_num = 0.0_f64;

            for patch in &patches {
                let cos_k = dot3(nk, patch.dir);
                if cos_k <= 0.0 {
                    continue;
                }
                let geom_w = cos_k * patch.solid_angle / PI;
                denom_w += geom_w;
                if let Some((orig_tid, _dist)) =
                    bvh.closest_hit(origin, patch.dir, T_EPS_M, max_dist_m)
                {
                    let pid = tri_poly_id[orig_tid as usize] as usize;
                    if pid < n_occ_polys {
                        let rho = occ_albedos[pid].clamp(0.0, 1.0);
                        *weights_map.entry(pid).or_insert(0.0) += rho * geom_w;
                        rho_num += rho * geom_w;
                        hit_w += geom_w;
                    }
                } else {
                    sky_w += geom_w;
                }
            }

            if weights_map.is_empty() {
                return PointWeights {
                    weights: Vec::new(),
                    mult: 1.0,
                    hit_frac: 0.0,
                };
            }

            let svf_k = if denom_w > 1.0e-12 {
                (sky_w / denom_w).clamp(0.0, 1.0)
            } else {
                1.0
            };
            let rho_bar = if hit_w > 1.0e-12 { rho_num / hit_w } else { 0.0 };
            let mult = (1.0 / (1.0 - rho_bar * (1.0 - 2.0 * svf_k).max(0.0)).max(0.2))
                .min(cap);
            let hit_frac = if denom_w > 1.0e-12 {
                (hit_w / denom_w).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let mut weights: Vec<(usize, f64)> = weights_map.into_iter().collect();
            weights.sort_unstable_by_key(|&(pid, _)| pid);
            PointWeights {
                weights,
                mult,
                hit_frac,
            }
        })
        .collect();

    let unique_set: HashSet<usize> = point_data
        .iter()
        .flat_map(|pd| pd.weights.iter().map(|&(pid, _)| pid))
        .collect();
    let mut unique_pids: Vec<usize> = unique_set.into_iter().collect();
    unique_pids.sort_unstable();

    let mut pid_to_slot: HashMap<usize, usize> = HashMap::with_capacity(unique_pids.len());
    for (slot, &pid) in unique_pids.iter().enumerate() {
        pid_to_slot.insert(pid, slot);
    }

    // Phase 2: evaluate hourly incident irradiance on every hit occluder polygon in parallel.
    let poly_irr: Vec<Vec<f64>> = unique_pids
        .par_iter()
        .map(|&pid| {
            let Some(n_occ) = normalize3(occ_normals[pid]) else {
                return vec![0.0; n_hrs];
            };
            let c = poly_centroids[pid];
            let c_nudge = [
                c[0] + NORMAL_NUDGE_M * n_occ[0],
                c[1] + NORMAL_NUDGE_M * n_occ[1],
                c[2] + NORMAL_NUDGE_M * n_occ[2],
            ];
            let mut sky_num = 0.0_f64;
            let mut sky_den = 0.0_f64;
            for patch in &patches {
                let cos_o = dot3(n_occ, patch.dir);
                if cos_o <= 0.0 {
                    continue;
                }
                let w = cos_o * patch.solid_angle;
                sky_den += w;
                if !bvh.is_occluded(c_nudge, patch.dir, T_EPS_M) {
                    sky_num += w;
                }
            }
            let poly_svf = if sky_den > 1.0e-12 {
                (sky_num / sky_den).clamp(0.0, 1.0)
            } else {
                0.0
            };

            let mut e_hr = vec![0.0_f64; n_hrs];
            for t in 0..n_hrs {
                let mut e_dir = 0.0_f64;
                if dni[t] > 0.0 && sun_dirs[t][2] > 0.0 {
                    let cos_s = dot3(n_occ, sun_dirs[t]);
                    if cos_s > 0.0 && !bvh.is_occluded(c_nudge, sun_dirs[t], T_EPS_M) {
                        e_dir = dni[t] * cos_s;
                    }
                }
                e_hr[t] = e_dir + dhi[t].max(0.0) * poly_svf;
            }
            e_hr
        })
        .collect();

    // Phase 3: accumulate hourly reflected irradiance onto each query point.
    let rows: Vec<(f64, f64, f64)> = point_data
        .par_iter()
        .map(|pd| {
            if pd.weights.is_empty() {
                return (0.0, 0.0, 0.0);
            }
            let slot_weights: Vec<(usize, f64)> = pd
                .weights
                .iter()
                .map(|&(pid, w)| (pid_to_slot[&pid], w * pd.mult))
                .collect();
            let mut sum_wh = 0.0_f64;
            let mut peak = 0.0_f64;
            for t in 0..n_hrs {
                let mut val = 0.0_f64;
                for &(slot, w) in &slot_weights {
                    val += w * poly_irr[slot][t];
                }
                sum_wh += val;
                if val > peak {
                    peak = val;
                }
            }
            (sum_wh / 1000.0, peak, pd.hit_frac)
        })
        .collect();

    let mut annual_kwh_m2 = Vec::with_capacity(n_pts);
    let mut peak_w_m2 = Vec::with_capacity(n_pts);
    let mut hit_fraction = Vec::with_capacity(n_pts);
    for (a, p, h) in rows {
        annual_kwh_m2.push(a);
        peak_w_m2.push(p);
        hit_fraction.push(h);
    }

    Bounce1Result {
        annual_kwh_m2,
        peak_w_m2,
        hit_fraction,
    }
}

/// BS EN ISO 15927-3 Table 2 piecewise-linear obstruction shelter factor `O_k` in `[0.20, 1.00]`.
#[inline]
pub fn iso15927_obstruction_factor(dist_m: f64) -> f64 {
    const D: [f64; 8] = [4.0, 8.0, 15.0, 25.0, 40.0, 60.0, 100.0, 120.0];
    const O: [f64; 8] = [0.20, 0.30, 0.40, 0.50, 0.65, 0.80, 0.95, 1.00];

    if dist_m <= D[0] {
        return O[0];
    }
    if dist_m >= D[D.len() - 1] {
        return O[O.len() - 1];
    }
    for i in 0..(D.len() - 1) {
        if dist_m <= D[i + 1] {
            let t = (dist_m - D[i]) / (D[i + 1] - D[i]);
            return O[i] + t * (O[i + 1] - O[i]);
        }
    }
    1.0
}

/// Compute BS EN ISO 15927-3 3D horizontal upwind obstruction distances (m) and `O_k` shelter factors.
pub fn compute_wdr_obstruction(
    points: &[[f64; 3]],
    normals: &[[f64; 3]],
    occ_verts_flat: &[[f64; 3]],
    occ_offsets: &[u32],
    max_dist_m: f64,
) -> (Vec<f64>, Vec<f64>) {
    let n_pts = points.len();
    if n_pts == 0 {
        return (Vec::new(), Vec::new());
    }
    let cap = max_dist_m.max(1.0);
    let (tris, _, _) = triangulate_with_poly_ids(occ_verts_flat, occ_offsets);
    let bvh = DistrictShadingBvh::build(&tris);
    let fan_angles = [
        (-20.0_f64).to_radians(),
        0.0_f64,
        (20.0_f64).to_radians(),
    ];

    let pairs: Vec<(f64, f64)> = (0..n_pts)
        .into_par_iter()
        .map(|i| {
            let Some(n_unit) = normalize3(normals[i]) else {
                return (cap, 1.0);
            };
            let h2 = n_unit[0] * n_unit[0] + n_unit[1] * n_unit[1];
            if h2 < 1.0e-4 {
                return (cap, 1.0);
            }
            let h_inv = 1.0 / h2.sqrt();
            let hdir = [n_unit[0] * h_inv, n_unit[1] * h_inv, 0.0];
            let pt = points[i];
            let origin = [
                pt[0] + WDR_NUDGE_M * n_unit[0],
                pt[1] + WDR_NUDGE_M * n_unit[1],
                pt[2] + WDR_NUDGE_M * n_unit[2],
            ];

            let mut min_d = cap;
            for &ang in &fan_angles {
                let (sa, ca) = ang.sin_cos();
                let dir = [
                    hdir[0] * ca - hdir[1] * sa,
                    hdir[0] * sa + hdir[1] * ca,
                    0.0,
                ];
                if let Some((_tid, dist)) = bvh.closest_hit(origin, dir, T_EPS_M, cap) {
                    if dist < min_d {
                        min_d = dist;
                    }
                }
            }
            (min_d, iso15927_obstruction_factor(min_d))
        })
        .collect();

    let mut dists = Vec::with_capacity(n_pts);
    let mut factors = Vec::with_capacity(n_pts);
    for (d, f) in pairs {
        dists.push(d);
        factors.push(f);
    }
    (dists, factors)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reinhart_sky_patch_counts_and_solid_angle_sum() {
        for (mf, expected_len) in [(1, 145), (2, 577), (4, 2305)] {
            let patches = build_reinhart_sky(mf);
            assert_eq!(patches.len(), expected_len);
            let sum_omega: f64 = patches.iter().map(|p| p.solid_angle).sum();
            assert!((sum_omega - 2.0 * PI).abs() < 1.0e-12);
        }
    }

    #[test]
    fn bre_vsc_analytical_open_and_obstructed() {
        let pts = vec![[0.0, 0.0, 2.0], [0.0, 0.0, 5.0]];
        let norms = vec![[0.0, -1.0, 0.0], [0.0, 0.0, 1.0]];
        let open_vsc = compute_bre_vsc(&pts, &norms, &[], &[0], 4);
        assert!((open_vsc[0] - 39.62).abs() < 0.15, "wall_vsc={}", open_vsc[0]);
        assert!((open_vsc[1] - 100.0).abs() < 0.01, "roof_vsc={}", open_vsc[1]);

        let occ_verts = vec![
            [-20.0, -5.0, 0.0],
            [20.0, -5.0, 0.0],
            [20.0, -5.0, 20.0],
            [-20.0, -5.0, 20.0],
        ];
        let occ_vsc = compute_bre_vsc(&pts, &norms, &occ_verts, &[0, 4], 4);
        assert!(occ_vsc[0] < 39.6, "obstructed wall_vsc={}", occ_vsc[0]);
    }

    #[test]
    fn one_bounce_scales_with_albedo() {
        let pts = vec![[0.0, 0.0, 2.0]];
        let norms = vec![[0.0, -1.0, 0.0]];
        let occ_verts = vec![
            [-10.0, -6.0, 0.0],
            [10.0, -6.0, 0.0],
            [10.0, -6.0, 12.0],
            [-10.0, -6.0, 12.0],
        ];
        let occ_offsets = vec![0, 4];
        let occ_normals = vec![[0.0, 1.0, 0.0]];
        let sun_dirs = vec![[0.0, 0.6, 0.8]; 100];
        let dni = vec![600.0; 100];
        let dhi = vec![100.0; 100];

        let open_res = compute_one_bounce_reflection(
            &pts,
            &norms,
            &[],
            &[0],
            &[],
            &[],
            &sun_dirs,
            &dni,
            &dhi,
            2,
            1.0,
            1200.0,
        );
        assert_eq!(open_res.annual_kwh_m2[0], 0.0);

        let r_low = compute_one_bounce_reflection(
            &pts,
            &norms,
            &occ_verts,
            &occ_offsets,
            &[0.2],
            &occ_normals,
            &sun_dirs,
            &dni,
            &dhi,
            2,
            1.0,
            1200.0,
        );
        let r_high = compute_one_bounce_reflection(
            &pts,
            &norms,
            &occ_verts,
            &occ_offsets,
            &[0.4],
            &occ_normals,
            &sun_dirs,
            &dni,
            &dhi,
            2,
            1.0,
            1200.0,
        );
        assert!(r_low.annual_kwh_m2[0] > 0.0);
        let ratio = r_high.annual_kwh_m2[0] / r_low.annual_kwh_m2[0];
        assert!((ratio - 2.0).abs() < 1.0e-9, "ratio={ratio}");
    }

    #[test]
    fn wdr_obstruction_open_and_10m_wall() {
        let pts = vec![[0.0, 0.0, 2.0]];
        let norms = vec![[0.0, -1.0, 0.0]];
        let (d_open, o_open) = compute_wdr_obstruction(&pts, &norms, &[], &[0], 250.0);
        assert_eq!(d_open[0], 250.0);
        assert_eq!(o_open[0], 1.0);

        let occ_verts = vec![
            [-20.0, -10.0, 0.0],
            [20.0, -10.0, 0.0],
            [20.0, -10.0, 10.0],
            [-20.0, -10.0, 10.0],
        ];
        let (d_wall, o_wall) =
            compute_wdr_obstruction(&pts, &norms, &occ_verts, &[0, 4], 250.0);
        assert!((d_wall[0] - 9.85).abs() < 0.05, "d_wall={}", d_wall[0]);
        assert!((o_wall[0] - 0.3264).abs() < 0.01, "o_wall={}", o_wall[0]);
    }
}
