//! Pure-Rust parallel thermal comfort (ISO 7730 PMV/PPD) and VTT mould index kernels.

use rayon::prelude::*;

/// Compute Viitanen & Ojanen (2007) VTT Mould Index across `[n_hours, n_zones]` row-major slices.
///
/// Returns unrounded peak VTT Mould Index values in `0.0..=6.0` per zone.
pub fn vtt_mould_index_batch(
    t_surf_c: &[f64],
    rh_surf_pct: &[f64],
    n_hours: usize,
    n_zones: usize,
    sensitive: bool,
) -> Vec<f64> {
    if n_zones == 0 {
        return Vec::new();
    }
    assert_eq!(
        t_surf_c.len(),
        n_hours * n_zones,
        "t_surf_c length must equal n_hours * n_zones"
    );
    assert_eq!(
        rh_surf_pct.len(),
        n_hours * n_zones,
        "rh_surf_pct length must equal n_hours * n_zones"
    );

    let (k3, rh_crit_min, c_mat, k1_high, decay_day) = if sensitive {
        (1.0_f64, 80.0_f64, 0.032_f64, 2.0_f64, 0.008_f64)
    } else {
        (0.25_f64, 80.0_f64, 0.015_f64, 1.4_f64, 0.016_f64)
    };
    let decay_step = decay_day / 24.0;

    (0..n_zones)
        .into_par_iter()
        .map(|z| {
            let mut m_idx = 0.0_f64;
            let mut m_max_seen = 0.0_f64;

            for h in 0..n_hours {
                let offset = h * n_zones + z;
                let ts = t_surf_c[offset];
                let rhs = rh_surf_pct[offset];
                if !ts.is_finite() || !rhs.is_finite() {
                    continue;
                }

                let rh_crit = if ts <= 0.0 || ts >= 50.0 {
                    100.0
                } else if ts < 20.0 {
                    -0.00267 * ts * ts * ts + 0.160 * ts * ts - 3.13 * ts + 100.0
                } else {
                    rh_crit_min
                };

                if rhs >= rh_crit {
                    let m_max_raw = if rh_crit < 100.0 {
                        1.0 + 7.0 * ((rh_crit - rhs) / (rh_crit - 100.0))
                    } else {
                        1.0
                    };
                    let m_max_val = m_max_raw.clamp(1.0, 6.0);
                    if m_idx < m_max_val {
                        let k1 = if m_idx < 1.0 { 1.0 } else { k1_high };
                        let k2 = (1.0 - (2.3 * (m_idx - m_max_val)).exp()).max(0.0);
                        let temp_fac = (ts / 20.0).clamp(0.1, 1.5);
                        let rh_fac = (rhs - rh_crit) / (100.0 - rh_crit).max(5.0);
                        let dm_step = (k1 * k2 * k3 * c_mat * rh_fac * temp_fac) / 24.0;
                        m_idx = (m_idx + dm_step).min(6.0);
                    }
                } else {
                    m_idx = (m_idx - decay_step).max(0.0);
                }

                if m_idx > m_max_seen {
                    m_max_seen = m_idx;
                }
            }

            m_max_seen
        })
        .collect()
}

/// Compute ISO 7730:2005 Annex D Fanger PMV and PPD in parallel across 1D element slices.
pub fn fanger_pmv_ppd_batch(
    ta_c: &[f64],
    tr_c: &[f64],
    rh_pct: &[f64],
    met_w_m2: &[f64],
    clo: &[f64],
    vel_m_s: f64,
    wme_w_m2: f64,
) -> (Vec<f64>, Vec<f64>) {
    let n = ta_c.len();
    assert_eq!(tr_c.len(), n, "tr_c length mismatch");
    assert_eq!(rh_pct.len(), n, "rh_pct length mismatch");
    assert_eq!(met_w_m2.len(), n, "met_w_m2 length mismatch");
    assert_eq!(clo.len(), n, "clo length mismatch");

    if n == 0 {
        return (Vec::new(), Vec::new());
    }

    let hcf = 12.1 * vel_m_s.max(1.0e-6).sqrt();
    let pairs: Vec<(f64, f64)> = (0..n)
        .into_par_iter()
        .map(|i| {
            let ta = ta_c[i];
            let tr = tr_c[i];
            let rh = rh_pct[i].clamp(0.0, 100.0);
            let m = met_w_m2[i];
            let mw = m - wme_w_m2;

            let pa = rh * 10.0 * (16.6536 - 4030.183 / (ta + 235.0).max(1.0)).exp();
            let icl = 0.155 * clo[i];
            let fcl = if icl <= 0.078 {
                1.0 + 1.290 * icl
            } else {
                1.05 + 0.645 * icl
            };
            let taa = ta + 273.0;
            let tra = tr + 273.0;
            let tcla = taa + (35.5 - ta) / (3.5 * icl + 0.1);

            let p1 = icl * fcl;
            let p2 = p1 * 3.96;
            let p3 = p1 * 100.0;
            let p4 = p1 * taa;
            let tra_100 = tra / 100.0;
            let p5 = 308.7 - 0.028 * mw + p2 * (tra_100 * tra_100 * tra_100 * tra_100);

            let mut xn = tcla / 100.0;
            let mut xf = xn;
            let mut hc = hcf;
            for _ in 0..30 {
                xf = 0.5 * (xf + xn);
                let hcn = 2.38 * (100.0 * xf - taa).abs().powf(0.25);
                hc = hcf.max(hcn);
                let xf4 = xf * xf * xf * xf;
                xn = (p5 + p4 * hc - p2 * xf4) / (100.0 + p3 * hc);
            }

            let tcl = 100.0 * xn - 273.0;
            let hl1 = 3.05 * 0.001 * (5733.0 - 6.99 * mw - pa);
            let hl2 = if mw > 58.15 {
                0.42 * (mw - 58.15)
            } else {
                0.0
            };
            let hl3 = 1.7 * 0.00001 * m * (5867.0 - pa);
            let hl4 = 0.0014 * m * (34.0 - ta);
            let xn4 = xn * xn * xn * xn;
            let hl5 = 3.96 * fcl * (xn4 - tra_100 * tra_100 * tra_100 * tra_100);
            let hl6 = fcl * hc * (tcl - ta);

            let ts = 0.303 * (-0.036 * m).exp() + 0.028;
            let pmv = ts * (mw - hl1 - hl2 - hl3 - hl4 - hl5 - hl6);
            let pmv2 = pmv * pmv;
            let ppd = (100.0 - 95.0 * (-0.03353 * pmv2 * pmv2 - 0.2179 * pmv2).exp())
                .clamp(5.0, 100.0);
            (pmv, ppd)
        })
        .collect();

    let mut pmv_out = Vec::with_capacity(n);
    let mut ppd_out = Vec::with_capacity(n);
    for (p, d) in pairs {
        pmv_out.push(p);
        ppd_out.push(d);
    }
    (pmv_out, ppd_out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn iso7730_pmv_reference_points() {
        let (pmv, ppd) = fanger_pmv_ppd_batch(
            &[22.0, 22.0],
            &[22.0, 22.0],
            &[50.0, 50.0],
            &[69.8, 69.8],
            &[0.5, 1.0],
            0.10,
            0.0,
        );
        assert!((-0.85..-0.75).contains(&pmv[0]), "pmv[0]={}", pmv[0]);
        assert!(pmv[1].abs() < 0.15, "pmv[1]={}", pmv[1]);
        assert!(ppd[0] > 15.0 && ppd[1] < 6.0);
    }

    #[test]
    fn vtt_mould_dry_and_damp_reference() {
        let n_h = 60 * 24;
        let mut t = Vec::with_capacity(n_h * 2);
        let mut rh = Vec::with_capacity(n_h * 2);
        for _ in 0..n_h {
            t.push(15.0);
            t.push(20.0);
            rh.push(96.0);
            rh.push(50.0);
        }
        let out = vtt_mould_index_batch(&t, &rh, n_h, 2, true);
        let damp_rounded = (out[0] * 1000.0).round() / 1000.0;
        assert!((damp_rounded - 1.303).abs() < 1e-3, "damp={}", out[0]);
        assert_eq!(out[1], 0.0);
    }
}
