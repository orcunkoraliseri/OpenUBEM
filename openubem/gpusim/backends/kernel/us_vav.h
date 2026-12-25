#ifndef OPENUBEM_US_VAV_H
#define OPENUBEM_US_VAV_H

#define US_VAV_TYPE 5
#define US_VAV_BASE 32

#define US_VAV_Z_ELEC_RH 1
#define US_VAV_Z_DESIGN 2
#define US_VAV_Z_MIN_FRAC 3
#define US_VAV_Z_T_RH_MAX 5
#define US_VAV_Z_RH_CAP 6
#define US_VAV_Z_LEAD 7
#define US_VAV_Z_REVERSE 8

#define US_VAV_IS_DX 0
#define US_VAV_CENT_ELEC 1
#define US_VAV_OA_PROP 2
#define US_VAV_ECON 3
#define US_VAV_T_MIN 4
#define US_VAV_T_MAX 5
#define US_VAV_T_CENT 6
#define US_VAV_M_MAX 7
#define US_VAV_MOTOR_EFF 8
#define US_VAV_MOTOR_AIR 9
#define US_VAV_FAN_MIN 10
#define US_VAV_FAN_CURVE 11
#define US_VAV_FAN_PMAX 18
#define US_VAV_CENT_CAP 19
#define US_VAV_HAS_BOILER 20
#define US_VAV_BOILER_CAP 21
#define US_VAV_HW_FLOW 22
#define US_VAV_HW_PUMP_W 23
#define US_VAV_HW_PUMP_EFF 24
#define US_VAV_BOILER_EFF 25
#define US_VAV_BOILER_BIQUAD 26
#define US_VAV_BOILER_ENTERING 27
#define US_VAV_HW_T 28
#define US_VAV_BOILER_UPPER 29
#define US_VAV_BOILER_MAX_PLR 30
#define US_VAV_BOILER_CURVE 31
#define US_VAV_CH_CAP 41
#define US_VAV_CH_COP 42
#define US_VAV_CH_MAX_PLR 43
#define US_VAV_CH_MIN_PLR 44
#define US_VAV_CH_MIN_UNLOAD 45
#define US_VAV_CH_LOW_T 46
#define US_VAV_CHW_T 47
#define US_VAV_CHW_PUMP_W 48
#define US_VAV_CHW_PUMP_EFF 49
#define US_VAV_CND_FLOW 50
#define US_VAV_CND_PUMP_W 51
#define US_VAV_CND_T 52
#define US_VAV_CH_CAP_FT 53
#define US_VAV_CH_EIR_FT 63
#define US_VAV_CH_EIR_PLR 73
#define US_VAV_TW_FREE_AIR 78
#define US_VAV_TW_FREE_UA 79
#define US_VAV_TW_LO_AIR 80
#define US_VAV_TW_LO_UA 81
#define US_VAV_TW_HI_AIR 82
#define US_VAV_TW_HI_UA 83
#define US_VAV_TW_LO_W 84
#define US_VAV_TW_HI_W 85
#define US_VAV_CHW_CAP 86
#define US_VAV_CHW_UA 87
#define US_VAV_CHW_MA 88
#define US_VAV_DX_HI_CAP 89
#define US_VAV_DX_HI_COP 90
#define US_VAV_DX_HI_FLOW 91
#define US_VAV_DX_HI_AO 92
#define US_VAV_DX_LO_CAP 93
#define US_VAV_DX_LO_COP 94
#define US_VAV_DX_LO_FLOW 95
#define US_VAV_DX_LO_AO 96
#define US_VAV_DX_CAP_FT 97
#define US_VAV_DX_CAP_FF 107
#define US_VAV_DX_EIR_FT 113
#define US_VAV_DX_EIR_FF 123
#define US_VAV_DX_PLF 129
#define US_VAV_DX_LO_CAP_FT 134
#define US_VAV_DX_LO_EIR_FT 144
#define US_VAV_P_COUNT 155
#define US_VAV_P_COIL_TOL 154

#define US_VAV_OUT_M 20
#define US_VAV_OUT_T 21
#define US_VAV_OUT_W 22
#define US_VAV_OUT_TSET 23
#define US_VAV_OUT_RHE 24
#define US_VAV_OUT_RHH 25
#define US_VAV_OUT_INIT 26
#define US_VAV_OUT_TSUP 27
#define US_VAV_OUT_WSUP 28
#define US_VAV_OUT_TCND 29

#define US_VAV_R_DRY 287.0f
#define US_VAV_SMALL_FLOW 1.0e-7f
#define US_VAV_SMALL_DT 1.0e-4f
#define US_VAV_WATER_RHO 999.972f
#define US_VAV_STD_PB 101325.0f
#define US_VAV_NO_SETPOINT 1.0e9f
#define US_VAV_BISECT 30

GPUSIM_FN float us_vav_clip(float x, float lo, float hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

GPUSIM_FN float us_vav_w_floor(float w) {
    return w > 1.0e-5f ? w : 1.0e-5f;
}

GPUSIM_FN float us_vav_cp(float w) {
    return 1004.84f + us_vav_w_floor(w) * 1858.95f;
}

GPUSIM_FN float us_vav_rho(float pb, float t, float w) {
    return pb / (US_VAV_R_DRY * (t + 273.15f) * (1.0f + 1.6077687f * us_vav_w_floor(w)));
}

GPUSIM_FN float us_vav_h(float t, float w) {
    return 1004.84f * t + us_vav_w_floor(w) * (2500940.0f + 1858.95f * t);
}

GPUSIM_FN float us_vav_tdb_h_w(float h, float w) {
    float ws = us_vav_w_floor(w);
    return (h - 2500940.0f * ws) / (1004.84f + 1858.95f * ws);
}

GPUSIM_FN float us_vav_w_tdb_h(float t, float h) {
    return us_vav_w_floor((h - 1004.84f * t) / (2500940.0f + 1858.95f * t));
}

GPUSIM_FN float us_vav_wsat(float tdp, float pb) {
    float t = tdp;
    float p = us_sz_psat(t);
    for (int i = 0; i < 40 && p >= pb; ++i) {
        t -= 1.0f;
        p = us_sz_psat(t);
    }
    if (p >= pb) return 1.0f;
    return us_vav_w_floor(0.62198f * p / (pb - p));
}

GPUSIM_FN float us_vav_twb(float tdb, float w, float pb) {
    float ws = us_vav_w_floor(w);
    float lo = -60.0f;
    float hi = tdb;
    if (us_vav_wsat(hi, pb) <= ws) return hi;
    for (int i = 0; i < US_VAV_BISECT; ++i) {
        float mid = 0.5f * (lo + hi);
        float wm = us_vav_w_floor(((2501.0f - 2.326f * mid) * us_vav_wsat(mid, pb) - 1.006f * (tdb - mid))
                                  / (2501.0f + 1.86f * tdb - 4.186f * mid));
        if (wm < ws) lo = mid;
        else hi = mid;
    }
    return 0.5f * (lo + hi);
}

GPUSIM_FN float us_vav_tsat_h(float h, float pb) {
    float lo = -60.0f;
    float hi = 80.0f;
    for (int i = 0; i < US_VAV_BISECT; ++i) {
        float mid = 0.5f * (lo + hi);
        if (us_vav_h(mid, us_vav_wsat(mid, pb)) < h) lo = mid;
        else hi = mid;
    }
    return 0.5f * (lo + hi);
}

GPUSIM_FN float us_vav_tdp(float w, float pb) {
    float ws = us_vav_w_floor(w);
    float pw = pb * ws / (0.62198f + ws);
    float lo = -60.0f;
    float hi = 99.0f;
    for (int i = 0; i < US_VAV_BISECT; ++i) {
        float mid = 0.5f * (lo + hi);
        if (us_sz_psat(mid) < pw) lo = mid;
        else hi = mid;
    }
    return 0.5f * (lo + hi);
}

GPUSIM_FN float us_vav_water_cp(float temp) {
    float t = us_vav_clip(temp, 0.0f, 100.0f);
    return 4217.4f - 3.720283f * t + 0.1412855f * t * t - 2.654387e-3f * t * t * t
           + 2.093236e-5f * t * t * t * t;
}

GPUSIM_FN float us_vav_water_rho(float temp) {
    float t = us_vav_clip(temp, 0.0f, 100.0f);
    return (999.83952f + 16.945176f * t - 7.9870401e-3f * t * t - 46.170461e-6f * t * t * t
            + 105.56302e-9f * t * t * t * t - 280.54253e-12f * t * t * t * t * t)
           / (1.0f + 16.879850e-3f * t);
}

GPUSIM_FN float us_vav_quad(GPUSIM_GLOBAL_CONST float *c, float x) {
    float v = us_vav_clip(x, c[3], c[4]);
    return c[0] + v * (c[1] + v * c[2]);
}

GPUSIM_FN float us_vav_cubic(GPUSIM_GLOBAL_CONST float *c, float x) {
    float v = us_vav_clip(x, c[4], c[5]);
    return c[0] + v * (c[1] + v * (c[2] + v * c[3]));
}

GPUSIM_FN float us_vav_biquad(GPUSIM_GLOBAL_CONST float *c, float x, float y) {
    float a = us_vav_clip(x, c[6], c[7]);
    float b = us_vav_clip(y, c[8], c[9]);
    return c[0] + c[1] * a + c[2] * a * a + c[3] * b + c[4] * b * b + c[5] * a * b;
}

GPUSIM_FN float us_vav_fan(
    GPUSIM_GLOBAL_CONST float *p, float m_air, float m_max, float t_in, float w_in, float *t_out
) {
    *t_out = t_in;
    if (m_air <= US_VAV_SMALL_FLOW || m_max <= US_VAV_SMALL_FLOW) return 0.0f;
    float frac = us_vav_clip(m_air / m_max, 0.0f, 1.0f);
    float plr = GPUSIM_FMAX(frac, p[US_VAV_FAN_MIN]);
    GPUSIM_GLOBAL_CONST float *c = p + US_VAV_FAN_CURVE;
    float x = us_vav_clip(plr, c[5], c[6]);
    float f = c[0] + x * (c[1] + x * (c[2] + x * (c[3] + x * c[4])));
    float power = f * p[US_VAV_FAN_PMAX];
    float q_air = power * (p[US_VAV_MOTOR_EFF] + (1.0f - p[US_VAV_MOTOR_EFF]) * p[US_VAV_MOTOR_AIR]);
    *t_out = t_in + q_air / (m_air * us_vav_cp(w_in));
    return power;
}

GPUSIM_FN void us_vav_dx_outlet(
    float m_air, float t_in, float w_in, float q_tot, float ao, float pb, float *t_out, float *w_out
) {
    float h_in = us_vav_h(t_in, w_in);
    float h_out = h_in - q_tot / m_air;
    if (ao <= 0.0f) {
        float t = t_in - q_tot / (m_air * us_vav_cp(w_in));
        float w = w_in;
        if (us_vav_wsat(t, pb) < w) {
            t = us_vav_tsat_h(h_out, pb);
            w = us_vav_wsat(t, pb);
        }
        *t_out = t;
        *w_out = w;
        return;
    }
    float bf = expf(-ao / m_air);
    float omb = 1.0f - bf;
    if (omb <= 1.0e-6f) {
        *t_out = t_in;
        *w_out = w_in;
        return;
    }
    float h_adp = h_in - (h_in - h_out) / omb;
    float t_adp = us_vav_tsat_h(h_adp, pb);
    float w_adp = us_vav_wsat(t_adp, pb);
    float t, w;
    if (t_adp >= us_vav_tdp(w_in, pb)) {
        w = w_in;
        t = us_vav_tdb_h_w(h_out, w);
    } else {
        w = us_vav_clip(w_in - omb * (w_in - w_adp), 1.0e-5f, w_in);
        t = us_vav_tdb_h_w(h_out, w);
        if (w > us_vav_wsat(t, pb)) {
            t = us_vav_tsat_h(h_out, pb);
            w = us_vav_wsat(t, pb);
        }
    }
    *t_out = t;
    *w_out = w;
}

GPUSIM_FN void us_vav_dx_full(
    float m_air, float t_in, float w_in, float t_cond, float pb, float cap, float cop, float flow_ref,
    float ao, GPUSIM_GLOBAL_CONST float *cap_ft, GPUSIM_GLOBAL_CONST float *cap_ff,
    GPUSIM_GLOBAL_CONST float *eir_ft, GPUSIM_GLOBAL_CONST float *eir_ff,
    float *t_out, float *w_out, float *q_tot, float *q_sens, float *elec
) {
    *t_out = t_in;
    *w_out = w_in;
    *q_tot = 0.0f;
    *q_sens = 0.0f;
    *elec = 0.0f;
    if (m_air <= US_VAV_SMALL_FLOW || cap <= 0.0f) return;
    float m_rated = flow_ref * us_vav_rho(US_VAV_STD_PB, 26.67f, 0.0111f);
    float ff = us_vav_clip(m_air / GPUSIM_FMAX(m_rated, US_VAV_SMALL_FLOW), 0.5f, 1.5f);
    float twb = us_vav_twb(t_in, w_in, pb);
    float q = cap * us_vav_biquad(cap_ft, twb, t_cond) * us_vav_cubic(cap_ff, ff);
    if (q <= 0.0f) return;
    float eir = (1.0f / cop) * us_vav_biquad(eir_ft, twb, t_cond) * us_vav_cubic(eir_ff, ff);
    *elec = GPUSIM_FMAX(0.0f, q * eir);
    *q_tot = q;
    us_vav_dx_outlet(m_air, t_in, w_in, q, ao, pb, t_out, w_out);
    *q_sens = m_air * us_vav_cp(w_in) * (t_in - *t_out);
}

GPUSIM_FN void us_vav_dx_two_speed(
    GPUSIM_GLOBAL_CONST float *p, float m_air, float t_in, float w_in, float t_cond, float t_sp,
    float pb, float *t_out, float *w_out, float *q_tot, float *q_sens, float *elec
) {
    *t_out = t_in;
    *w_out = w_in;
    *q_tot = 0.0f;
    *q_sens = 0.0f;
    *elec = 0.0f;
    if (m_air <= US_VAV_SMALL_FLOW || t_in <= t_sp + US_VAV_SMALL_DT) return;
    float t_lo, w_lo, qt_lo, qs_lo, p_lo;
    us_vav_dx_full(
        m_air, t_in, w_in, t_cond, pb, p[US_VAV_DX_LO_CAP], p[US_VAV_DX_LO_COP], p[US_VAV_DX_HI_FLOW],
        p[US_VAV_DX_LO_AO], p + US_VAV_DX_LO_CAP_FT, p + US_VAV_DX_CAP_FF, p + US_VAV_DX_LO_EIR_FT,
        p + US_VAV_DX_EIR_FF, &t_lo, &w_lo, &qt_lo, &qs_lo, &p_lo
    );
    if (qt_lo <= 0.0f || t_in - t_lo <= US_VAV_SMALL_DT) return;
    if (t_lo <= t_sp) {
        float plr = us_vav_clip((t_in - t_sp) / (t_in - t_lo), 0.0f, 1.0f);
        float plf = us_vav_quad(p + US_VAV_DX_PLF, plr);
        if (plf < 0.7f) plf = 0.7f;
        if (plf < plr) plf = plr;
        float rtf = us_vav_clip(plr / plf, 0.0f, 1.0f);
        *t_out = t_in - plr * (t_in - t_lo);
        *w_out = w_in - plr * (w_in - w_lo);
        *q_tot = qt_lo * plr;
        *q_sens = qs_lo * plr;
        *elec = p_lo * rtf;
        return;
    }
    float t_hi, w_hi, qt_hi, qs_hi, p_hi;
    us_vav_dx_full(
        m_air, t_in, w_in, t_cond, pb, p[US_VAV_DX_HI_CAP], p[US_VAV_DX_HI_COP], p[US_VAV_DX_HI_FLOW],
        p[US_VAV_DX_HI_AO], p + US_VAV_DX_CAP_FT, p + US_VAV_DX_CAP_FF, p + US_VAV_DX_EIR_FT,
        p + US_VAV_DX_EIR_FF, &t_hi, &w_hi, &qt_hi, &qs_hi, &p_hi
    );
    if (t_hi >= t_sp || t_lo - t_hi <= US_VAV_SMALL_DT) {
        *t_out = t_hi;
        *w_out = w_hi;
        *q_tot = qt_hi;
        *q_sens = qs_hi;
        *elec = p_hi;
        return;
    }
    float lo_s = 0.0f;
    float hi_s = 1.0f;
    for (int i = 0; i < 14; ++i) {
        float sm = 0.5f * (lo_s + hi_s);
        float tm, wm;
        us_vav_dx_outlet(
            m_air, t_in, w_in, sm * qt_hi + (1.0f - sm) * qt_lo,
            sm * p[US_VAV_DX_HI_AO] + (1.0f - sm) * p[US_VAV_DX_LO_AO], pb, &tm, &wm
        );
        if (tm > t_sp) lo_s = sm;
        else hi_s = sm;
    }
    float sr = 0.5f * (lo_s + hi_s);
    *q_tot = sr * qt_hi + (1.0f - sr) * qt_lo;
    us_vav_dx_outlet(
        m_air, t_in, w_in, *q_tot, sr * p[US_VAV_DX_HI_AO] + (1.0f - sr) * p[US_VAV_DX_LO_AO],
        pb, t_out, w_out
    );
    *q_sens = m_air * us_vav_cp(w_in) * (t_in - *t_out);
    *elec = *q_tot * (sr * (p_hi / qt_hi) + (1.0f - sr) * (p_lo / qt_lo));
}

GPUSIM_FN void us_vav_chw_coil(
    float m_air, float t_in, float w_in, float t_sp, float t_chw, float cap, float ua, float ma_des,
    float pb, float dt_in, float tol, float *t_out, float *w_out, float *q_tot, float *q_sens
) {
    *t_out = t_in;
    *w_out = w_in;
    *q_tot = 0.0f;
    *q_sens = 0.0f;
    if (m_air <= US_VAV_SMALL_FLOW || dt_in <= tol) return;
    float t_tg = GPUSIM_FMAX(t_sp, t_chw + 0.5f);
    float drop = t_tg == t_sp ? dt_in : t_in - t_tg;
    float cp_in = us_vav_cp(w_in);
    float h_in = us_vav_h(t_in, w_in);
    if (ua <= 0.0f || ma_des <= US_VAV_SMALL_FLOW) {
        float w = GPUSIM_FMIN(w_in, us_vav_wsat(t_tg, pb));
        *t_out = t_tg;
        *w_out = w;
        *q_tot = GPUSIM_FMAX(0.0f, m_air * (h_in - us_vav_h(t_tg, w)));
        *q_sens = m_air * cp_in * drop;
        return;
    }
    float ua_ext_d = ua * (1.0f + 1.0f / 3.3f);
    float ua_int_d = 3.3f * ua_ext_d;
    float ua_e = ua_ext_d * powf(m_air / ma_des, 0.8f);
    float t_dp = us_vav_tdp(w_in, pb);
    float q_ref = cap > 0.0f ? cap : m_air * cp_in * 15.0f;
    float q = m_air * cp_in * drop;
    float w = w_in;
    for (int i = 0; i < 3; ++i) {
        float f_q = us_vav_clip(q / GPUSIM_FMAX(q_ref, 1.0f), 0.05f, 1.5f);
        float ua_i = ua_int_d * powf(f_q, 0.8f);
        float ua_eff = 1.0f / (1.0f / ua_e + 1.0f / ua_i);
        float bf = expf(-ua_eff / (m_air * cp_in));
        float om = 1.0f - bf;
        if (om <= 1.0e-6f) return;
        float t_cond = (t_tg - t_in * bf) / om;
        if (t_cond >= t_dp) {
            q = m_air * cp_in * drop;
            w = w_in;
        } else {
            float t_c = GPUSIM_FMAX(t_cond, t_chw);
            float h_c = us_vav_h(t_c, us_vav_wsat(t_c, pb));
            float h_out = h_in - om * (h_in - h_c);
            q = GPUSIM_FMAX(0.0f, m_air * (h_in - h_out));
            w = us_vav_clip(us_vav_w_tdb_h(t_tg, h_out), 1.0e-5f, w_in);
        }
    }
    *t_out = t_tg;
    *w_out = w;
    *q_tot = q;
    *q_sens = m_air * cp_in * drop;
}

GPUSIM_FN float us_vav_chiller(
    GPUSIM_GLOBAL_CONST float *p, float q_load, float t_cond_in, float *q_cond
) {
    *q_cond = 0.0f;
    float cap = p[US_VAV_CH_CAP];
    if (q_load <= 0.0f || cap <= 0.0f) return 0.0f;
    float t_evap = GPUSIM_FMAX(p[US_VAV_CHW_T], p[US_VAV_CH_LOW_T]);
    float q_av = cap * us_vav_biquad(p + US_VAV_CH_CAP_FT, t_evap, t_cond_in);
    if (q_av <= 0.0f) return 0.0f;
    float q_evap = GPUSIM_FMIN(q_load, q_av * p[US_VAV_CH_MAX_PLR]);
    float raw = us_vav_clip(q_evap / q_av, 0.0f, p[US_VAV_CH_MAX_PLR]);
    float cyc = 1.0f;
    float plr;
    if (p[US_VAV_CH_MIN_PLR] > 0.0f && raw < p[US_VAV_CH_MIN_PLR]) {
        cyc = us_vav_clip(raw / p[US_VAV_CH_MIN_PLR], 0.0f, 1.0f);
        plr = GPUSIM_FMAX(p[US_VAV_CH_MIN_PLR], p[US_VAV_CH_MIN_UNLOAD]);
    } else {
        plr = GPUSIM_FMAX(raw, p[US_VAV_CH_MIN_UNLOAD]);
    }
    float eir = (1.0f / p[US_VAV_CH_COP]) * us_vav_biquad(p + US_VAV_CH_EIR_FT, t_evap, t_cond_in)
                * us_vav_quad(p + US_VAV_CH_EIR_PLR, plr);
    float elec = GPUSIM_FMAX(0.0f, q_av * eir * cyc);
    *q_cond = q_evap + elec;
    return elec;
}

GPUSIM_FN float us_vav_tower_out(
    float t_w_in, float m_w, float wb, float m_air, float ua, float pb, float w_air_in
) {
    if (m_w <= US_VAV_SMALL_FLOW || m_air <= US_VAV_SMALL_FLOW || ua <= 0.0f) return t_w_in;
    if (t_w_in <= wb) return t_w_in;
    float cp_w = us_vav_water_cp(0.5f * (t_w_in + GPUSIM_FMAX(wb, t_w_in - 5.6f)));
    float c_w = m_w * cp_w;
    float w_wb = us_vav_wsat(wb, pb);
    float cp_a = us_vav_cp(w_air_in);
    float h_in = us_vav_h(wb, w_wb);
    float t_wb_out = GPUSIM_FMIN(t_w_in, wb + 5.0f);
    float q = 0.0f;
    for (int i = 0; i < 30; ++i) {
        float d = GPUSIM_FMAX(t_wb_out - wb, 1.0e-4f);
        float h_out = us_vav_h(t_wb_out, us_vav_wsat(t_wb_out, pb));
        float cp_e = GPUSIM_FMAX(100.0f, (h_out - h_in) / d);
        float ua_e = ua * cp_e / cp_a;
        float c_a = m_air * cp_e;
        float c_min = GPUSIM_FMIN(c_w, c_a);
        float cr = c_min / GPUSIM_FMAX(c_w, c_a);
        float ntu = ua_e / c_min;
        float eff;
        if (cr < 0.9999f) {
            float ex = expf(-ntu * (1.0f - cr));
            eff = (1.0f - ex) / (1.0f - cr * ex);
        } else {
            eff = ntu / (1.0f + ntu);
        }
        q = eff * c_min * (t_w_in - wb);
        float t_new = wb + q / c_a;
        if (GPUSIM_FABS(t_new - t_wb_out) < 1.0e-4f) break;
        t_wb_out = 0.5f * (t_wb_out + us_vav_clip(t_new, wb + 1.0e-3f, t_w_in));
    }
    return us_vav_clip(t_w_in - q / c_w, wb, t_w_in);
}

GPUSIM_FN float us_vav_tower(
    GPUSIM_GLOBAL_CONST float *p, float q_rej, float m_w, float t_db, float wb, float pb, float *t_out
) {
    float sp = p[US_VAV_CND_T];
    *t_out = sp;
    if (q_rej <= 0.0f || m_w <= US_VAV_SMALL_FLOW) return 0.0f;
    float t_in = sp + q_rej / (m_w * us_vav_water_cp(sp));
    float w_oa = us_vav_w_floor(((2501.0f - 2.326f * wb) * us_vav_wsat(wb, pb) - 1.006f * (t_db - wb))
                                / (2501.0f + 1.86f * t_db - 4.186f * wb));
    float rho_a = us_vav_rho(pb, t_db, w_oa);
    float t_free = us_vav_tower_out(t_in, m_w, wb, p[US_VAV_TW_FREE_AIR] * rho_a, p[US_VAV_TW_FREE_UA], pb, w_oa);
    if (t_free <= sp) {
        *t_out = GPUSIM_FMAX(sp, t_free);
        return 0.0f;
    }
    float t_lo = us_vav_tower_out(t_in, m_w, wb, p[US_VAV_TW_LO_AIR] * rho_a, p[US_VAV_TW_LO_UA], pb, w_oa);
    if (t_lo <= sp) {
        float f = us_vav_clip((t_free - sp) / GPUSIM_FMAX(t_free - t_lo, 1.0e-4f), 0.0f, 1.0f);
        return f * p[US_VAV_TW_LO_W];
    }
    float t_hi = us_vav_tower_out(t_in, m_w, wb, p[US_VAV_TW_HI_AIR] * rho_a, p[US_VAV_TW_HI_UA], pb, w_oa);
    if (t_hi <= sp) {
        float f = us_vav_clip((t_lo - sp) / GPUSIM_FMAX(t_lo - t_hi, 1.0e-4f), 0.0f, 1.0f);
        return (1.0f - f) * p[US_VAV_TW_LO_W] + f * p[US_VAV_TW_HI_W];
    }
    *t_out = t_hi;
    return p[US_VAV_TW_HI_W];
}

GPUSIM_FN float us_vav_boiler(GPUSIM_GLOBAL_CONST float *p, float q_load) {
    float cap = p[US_VAV_BOILER_CAP];
    if (q_load <= 0.0f || cap <= 0.0f) return 0.0f;
    float q_out = GPUSIM_FMIN(q_load, cap * p[US_VAV_BOILER_MAX_PLR]);
    float plr = us_vav_clip(q_out / cap, 0.0f, p[US_VAV_BOILER_MAX_PLR]);
    float t_hw = p[US_VAV_HW_T];
    float m_w = p[US_VAV_HW_FLOW] * us_vav_water_rho(t_hw);
    float dt = m_w > 0.0f ? q_out / (m_w * us_vav_water_cp(t_hw)) : 0.0f;
    float t_out = GPUSIM_FMIN(t_hw, p[US_VAV_BOILER_UPPER]);
    float mod;
    if (p[US_VAV_BOILER_BIQUAD] > 0.5f) {
        float t_curve = p[US_VAV_BOILER_ENTERING] > 0.5f ? t_out - dt : t_out;
        mod = us_vav_biquad(p + US_VAV_BOILER_CURVE, plr, t_curve);
    } else {
        mod = us_vav_quad(p + US_VAV_BOILER_CURVE, plr);
    }
    return q_out / GPUSIM_FMAX(0.01f, p[US_VAV_BOILER_EFF] * mod);
}

typedef struct {
    float t_sup;
    float w_sup;
    float t_cond;
    float fan_w;
    float cool_w;
    float heat_elec_w;
    float gas_w;
    float pump_w;
    float tower_w;
    float coil_heat_w;
    float coil_cool_w;
    float coil_lat_w;
} UsVavOut;

GPUSIM_FN void us_vav_econ_mix(
    float x_min, float t_ret, float w_ret, float t_oa, float w_oa, float t_sp, int econ,
    float *x_out, float *dt_out
) {
    float c_r = us_vav_cp(w_ret), c_o = us_vav_cp(w_oa);
    float x = x_min;
    if (econ && t_oa < t_ret && t_ret - t_oa > US_VAV_SMALL_DT) {
        float f_lin = us_vav_clip((t_ret - t_sp) / (t_ret - t_oa), x_min, 1.0f);
        if (f_lin >= 1.0f) {
            *x_out = 1.0f;
            *dt_out = t_oa - t_sp;
            return;
        }
        x = f_lin;
        if (f_lin > x_min) {
            float num = c_r * (t_ret - t_sp);
            float k = num + c_o * (t_sp - t_oa);
            float x_star = num / k;
            if (x_star > x_min && x_star < 1.0f) {
                float d_star = (1.0f - x_star) * c_r + x_star * c_o;
                float dc = c_r - c_o;
                float rho = (1.0f - x_star) * dc / d_star;
                float rho_dry = (x_min - x_star) * dc / d_star;
                float err = x_min - x_star;
                float dt_res = 0.0f;
                for (int i = 0; i < 8; ++i) {
                    err *= (i == 0 || dc >= 0.0f) ? rho : rho_dry;
                    dt_res = -k * err / (d_star - dc * err);
                    if (GPUSIM_FABS(dt_res) < 1.0e-4f) break;
                }
                *x_out = x_star + err;
                *dt_out = dt_res;
                return;
            }
        }
    }
    *x_out = x;
    *dt_out = ((1.0f - x) * c_r * (t_ret - t_sp) + x * c_o * (t_oa - t_sp))
        / ((1.0f - x) * c_r + x * c_o);
}

GPUSIM_FN void us_vav_system_step(
    GPUSIM_GLOBAL_CONST float *p, float m_sys, float m_max, float t_ret, float w_ret, float t_set,
    float m_oa_des, float rh_elec, float rh_hw, float t_oa, float w_oa, float wb, float pb,
    float t_cond_prev, UsVavOut *o
) {
    o->t_cond = t_cond_prev;
    o->fan_w = o->cool_w = o->heat_elec_w = o->gas_w = o->pump_w = o->tower_w = 0.0f;
    o->coil_heat_w = o->coil_cool_w = o->coil_lat_w = 0.0f;
    float t_ignore, t_rise;
    us_vav_fan(p, m_sys, m_max, 0.0f, w_ret, &t_rise);
    float t_cc_sp = t_set - t_rise;
    float m_oa_min = (p[US_VAV_OA_PROP] > 0.5f && m_max > US_VAV_SMALL_FLOW)
        ? m_oa_des * (m_sys / m_max) : m_oa_des;
    m_oa_min = us_vav_clip(m_oa_min, 0.0f, m_sys);
    float m_oa = m_oa_min;
    if (p[US_VAV_ECON] > 0.5f && t_oa < t_ret) {
        float dt = t_ret - t_oa;
        if (dt > US_VAV_SMALL_DT) {
            float need = us_vav_clip((t_ret - t_cc_sp) / dt, 0.0f, 1.0f) * m_sys;
            if (need > m_oa_min) m_oa = need;
        }
    }
    float f = m_oa / m_sys;
    float t_mix = f * t_oa + (1.0f - f) * t_ret;
    float w_mix = f * w_oa + (1.0f - f) * w_ret;
    float t_cc, w_cc, q_tot, q_sens, elec = 0.0f;
    if (p[US_VAV_IS_DX] > 0.5f) {
        us_vav_dx_two_speed(p, m_sys, t_mix, w_mix, t_oa, t_cc_sp, pb, &t_cc, &w_cc, &q_tot, &q_sens, &elec);
    } else {
        float dt_in;
        float tol = p[US_VAV_P_COIL_TOL];
        if (tol > 0.0f && m_sys > US_VAV_SMALL_FLOW) {
            float x;
            us_vav_econ_mix(
                m_oa_min / m_sys, t_ret, w_ret, t_oa, w_oa, t_cc_sp, p[US_VAV_ECON] > 0.5f,
                &x, &dt_in
            );
            t_mix = t_cc_sp + dt_in;
            w_mix = x * w_oa + (1.0f - x) * w_ret;
        } else {
            tol = 0.0f;
            dt_in = t_mix <= t_cc_sp + US_VAV_SMALL_DT ? 0.0f : t_mix - t_cc_sp;
        }
        us_vav_chw_coil(
            m_sys, t_mix, w_mix, t_cc_sp, p[US_VAV_CHW_T], p[US_VAV_CHW_CAP], p[US_VAV_CHW_UA],
            p[US_VAV_CHW_MA], pb, dt_in, tol, &t_cc, &w_cc, &q_tot, &q_sens
        );
    }
    float t_hc = t_cc;
    float q_hc = 0.0f;
    float t_cent = p[US_VAV_T_CENT];
    if (t_cc < t_cent - US_VAV_SMALL_DT) {
        float cp = us_vav_cp(w_cc);
        float cap = p[US_VAV_CENT_CAP];
        q_hc = cap > 0.0f ? GPUSIM_FMIN(m_sys * cp * (t_cent - t_cc), cap) : 0.0f;
        t_hc = t_cc + q_hc / (m_sys * cp);
    }
    o->fan_w = us_vav_fan(p, m_sys, m_max, t_hc, w_cc, &t_ignore);
    o->t_sup = t_ignore;
    o->w_sup = w_cc;
    o->coil_heat_w = q_hc;
    o->coil_cool_w = q_tot;
    o->coil_lat_w = GPUSIM_FMAX(q_tot - q_sens, 0.0f);

    float hw_load = rh_hw;
    float heat_elec = rh_elec;
    if (p[US_VAV_CENT_ELEC] > 0.5f) heat_elec += q_hc;
    else hw_load += q_hc;
    o->heat_elec_w = heat_elec;

    if (p[US_VAV_IS_DX] > 0.5f) {
        o->cool_w = elec;
    } else {
        float on_w = p[US_VAV_P_COIL_TOL] > 0.0f
            ? 4186.0e-9f * GPUSIM_FMAX(t_mix - p[US_VAV_CHW_T], 0.5f) : 1.0f;
        int on = p[US_VAV_P_COIL_TOL] > 0.0f ? q_tot >= on_w : q_tot > on_w;
        float chw_w = (on && p[US_VAV_CND_FLOW] >= 0.0f) ? p[US_VAV_CHW_PUMP_W] : 0.0f;
        float cnd_w = (on && p[US_VAV_CND_FLOW] > 0.0f) ? p[US_VAV_CND_PUMP_W] : 0.0f;
        float q_evap = on ? q_tot + chw_w * p[US_VAV_CHW_PUMP_EFF] : 0.0f;
        float t_cnd_in = on ? t_cond_prev : p[US_VAV_CND_T];
        float q_cond;
        o->cool_w = us_vav_chiller(p, q_evap, t_cnd_in, &q_cond);
        float t_cnd_out;
        o->tower_w = us_vav_tower(
            p, q_cond, p[US_VAV_CND_FLOW] * US_VAV_WATER_RHO, t_oa, wb, pb, &t_cnd_out
        );
        o->t_cond = t_cnd_out;
        o->pump_w += chw_w + cnd_w;
    }
    if (p[US_VAV_HAS_BOILER] > 0.5f) {
        float hw_w = (hw_load > 1.0f && p[US_VAV_HW_FLOW] > 0.0f) ? p[US_VAV_HW_PUMP_W] : 0.0f;
        o->gas_w = us_vav_boiler(p, GPUSIM_FMAX(0.0f, hw_load - hw_w * p[US_VAV_HW_PUMP_EFF]));
        o->pump_w += hw_w;
    }
}

GPUSIM_FN void us_vav_zone_step(
    GPUSIM_GLOBAL_CONST float *sys, float t_sup, float w_sup, float rho_std,
    float coeff_t, float rhs, float heat_sp, float cool_sp, int has_cooling,
    float *zt_new, float *m_out, float *q_rh_out, float *q_cool_pred
) {
    float m_max = sys[US_VAV_Z_DESIGN] * rho_std;
    float m_min = us_vav_clip(m_max * sys[US_VAV_Z_MIN_FRAC], 0.0f, m_max);
    float q_h = coeff_t * heat_sp - rhs;
    float q_c = coeff_t * cool_sp - rhs;
    q_c = (has_cooling && q_c < 0.0f) ? q_c : 0.0f;
    float cp = us_vav_cp(w_sup);
    float m = m_min;
    float dt = cool_sp - t_sup;
    if (q_c < 0.0f && dt > US_VAV_SMALL_DT) m = us_vav_clip(-q_c / (cp * dt), m_min, m_max);
    float t_max = sys[US_VAV_Z_T_RH_MAX];
    if (sys[US_VAV_Z_REVERSE] > 0.5f && q_h > 0.0f && t_max - heat_sp > US_VAV_SMALL_DT) {
        m = GPUSIM_FMAX(m, GPUSIM_FMIN(q_h / (cp * (t_max - heat_sp)), m_max));
    }
    float q_base = m * cp * (t_sup - heat_sp);
    float q_rh = (q_h > 0.0f && q_h > q_base) ? q_h - q_base : 0.0f;
    q_rh = GPUSIM_FMIN(q_rh, GPUSIM_FMAX(0.0f, m * cp * (t_max - t_sup)));
    if (sys[US_VAV_Z_RH_CAP] >= 0.0f) q_rh = GPUSIM_FMIN(q_rh, sys[US_VAV_Z_RH_CAP]);
    if (m <= US_VAV_SMALL_FLOW) {
        m = 0.0f;
        q_rh = 0.0f;
    }
    *zt_new = (rhs + m * cp * t_sup + q_rh) / GPUSIM_FMAX(coeff_t + m * cp, 1.0e-12f);
    *m_out = m;
    *q_rh_out = q_rh;
    *q_cool_pred = q_c;
}

#endif
