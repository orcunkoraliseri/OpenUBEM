#ifndef OPENUBEM_US_OTHER_H
#define OPENUBEM_US_OTHER_H

#define US_OT_WSHP 6
#define US_OT_FANCOIL 7
#define US_OT_PTAC 8

#define US_OT_Z_LEAD 7
#define US_OT_Z_MASS 9
#define US_OT_Z_FAN 10
#define US_OT_Z_OA 11
#define US_OT_Z_COOL_CAP 12
#define US_OT_Z_COOL_SENS 13
#define US_OT_Z_COOL_POWER 14
#define US_OT_Z_HEAT_CAP 15
#define US_OT_Z_HEAT_POWER 16
#define US_OT_Z_BACKUP_CAP 17
#define US_OT_Z_COOL_UA 18

#define US_OT_W_FLOW 0
#define US_OT_W_PUMP_W 1
#define US_OT_W_PUMP_EFF 2
#define US_OT_W_BOILER_CAP 3
#define US_OT_W_LOW 4
#define US_OT_W_HIGH 5
#define US_OT_W_BOILER_EFF 6
#define US_OT_W_BOILER_CURVE 7
#define US_OT_W_STD_BARO 10
#define US_OT_W_CYCLES 11
#define US_OT_W_TAU 12
#define US_OT_W_ON_FRAC 13
#define US_OT_W_BACKUP_MAX_T 14
#define US_OT_W_START_T 15
#define US_OT_W_COOL_CAP 16
#define US_OT_W_COOL_SENS 21
#define US_OT_W_COOL_POW 27
#define US_OT_W_HEAT_CAP 32
#define US_OT_W_HEAT_POW 37
#define US_OT_W_COUNT 42

#define US_OT_T_REF_K 283.15f

GPUSIM_FN float us_ot_ratio(float t) {
    return (t + 273.15f) / US_OT_T_REF_K;
}

GPUSIM_FN void us_ot_water_props(float t, float *rho, float *cp) {
    float r = 999.83952f + 16.945176f * t - 7.9870401e-3f * t * t - 46.170461e-6f * t * t * t
              + 105.56302e-9f * t * t * t * t - 280.54253e-12f * t * t * t * t * t;
    *rho = r / (1.0f + 16.897850e-3f * t);
    *cp = 4217.4f - 3.720283f * t + 0.1412855f * t * t - 2.654387e-3f * t * t * t + 2.093236e-5f * t * t * t * t;
}

GPUSIM_FN float us_ot_run_fraction(float plr, float cycles, float tau, float on_fraction) {
    if (plr <= 0.0f) return 0.0f;
    if (plr >= 1.0f) return 1.0f;
    float plf = 1.0f;
    float error = 1.0f;
    int i = 0;
    for (; i < 100; ++i) {
        if (error < 1e-5f) break;
        float a = 4.0f * tau * cycles / 3600.0f * (1.0f - plr / plf);
        float next = a < 1.5e-3f ? 1.0f - a : 1.0f - a * (1.0f - expf(-1.0f / a));
        error = GPUSIM_FABS((next - plf) / plf);
        plf = next;
    }
    if (i == 100) plf = 1.0f;
    float r = plr / plf;
    return GPUSIM_FMIN(r + (1.0f - r) * on_fraction, 1.0f);
}

GPUSIM_FN float us_ot_t_from_hw(float h, float w) {
    return (h - US_SZ_HFG * w) / (US_SZ_CP_DA + US_SZ_CP_V * w);
}

GPUSIM_FN float us_ot_water_temp(GPUSIM_GLOBAL_CONST float *lp, float water_t) {
    float rho, cp;
    us_ot_water_props(water_t, &rho, &cp);
    float pumped = water_t + lp[US_OT_W_PUMP_EFF] * lp[US_OT_W_PUMP_W]
                   / GPUSIM_FMAX(lp[US_OT_W_FLOW] * rho * cp, 1.0e-6f);
    return us_sz_clip(pumped, lp[US_OT_W_LOW], lp[US_OT_W_HIGH]);
}

GPUSIM_FN void us_ot_wshp_unit(
    GPUSIM_GLOBAL_CONST float *s, GPUSIM_GLOBAL_CONST float *lp, int cooling, float t_z, float w_z,
    float t_out, float w_out, float pb, float water_t,
    float *net, float *total, float *power, float *w_sup
) {
    float mass = s[US_OT_Z_MASS];
    float frac = GPUSIM_FMIN(s[US_OT_Z_OA] / mass, 1.0f);
    float w_in = w_z + frac * (w_out - w_z);
    float h_z = us_sz_enthalpy(t_z, w_z);
    float h_in = h_z + frac * (us_sz_enthalpy(t_out, w_out) - h_z);
    float t_in = us_ot_t_from_hw(h_in, w_in);
    float vl = mass / (s[US_SZ_P_DESIGN] * us_sz_rho(lp[US_OT_W_STD_BARO], t_in, w_in));
    float rw = us_ot_ratio(water_t);
    if (cooling) {
        float wb = us_sz_wet_bulb(t_in, w_in, pb);
        float rb = us_ot_ratio(wb);
        float rd = us_ot_ratio(t_in);
        GPUSIM_GLOBAL_CONST float *c = lp + US_OT_W_COOL_CAP;
        GPUSIM_GLOBAL_CONST float *q = lp + US_OT_W_COOL_SENS;
        GPUSIM_GLOBAL_CONST float *e = lp + US_OT_W_COOL_POW;
        float tot = s[US_OT_Z_COOL_CAP] * (c[0] + c[1] * rb + c[2] * rw + c[3] * vl + c[4]);
        float sens = s[US_OT_Z_COOL_SENS] * (q[0] + q[1] * rd + q[2] * rb + q[3] * rw + q[4] * vl + q[5]);
        sens = GPUSIM_FMIN(sens, tot);
        *power = s[US_OT_Z_COOL_POWER] * (e[0] + e[1] * rb + e[2] * rw + e[3] * vl + e[4]);
        float t_coil = t_in - sens / (mass * us_sz_cp(w_in));
        float h_coil = h_in - tot / mass;
        float w_coil = (h_coil - US_SZ_CP_DA * t_coil) / (US_SZ_HFG + US_SZ_CP_V * t_coil);
        float t_sup = t_coil + s[US_OT_Z_FAN] / (mass * us_sz_cp(w_coil));
        *net = mass * us_sz_cp(GPUSIM_FMIN(w_coil, w_z)) * (t_z - t_sup);
        *total = tot;
        *w_sup = w_coil;
    } else {
        float rd = us_ot_ratio(t_in);
        GPUSIM_GLOBAL_CONST float *c = lp + US_OT_W_HEAT_CAP;
        GPUSIM_GLOBAL_CONST float *e = lp + US_OT_W_HEAT_POW;
        float tot = s[US_OT_Z_HEAT_CAP] * (c[0] + c[1] * rd + c[2] * rw + c[3] * vl + c[4]);
        *power = s[US_OT_Z_HEAT_POWER] * (e[0] + e[1] * rd + e[2] * rw + e[3] * vl + e[4]);
        float t_sup = t_in + (tot + s[US_OT_Z_FAN]) / (mass * us_sz_cp(w_in));
        *net = mass * us_sz_cp(GPUSIM_FMIN(w_in, w_z)) * (t_sup - t_z);
        *total = tot;
        *w_sup = w_in;
    }
}

GPUSIM_FN void us_ot_zone_step(
    GPUSIM_GLOBAL_CONST float *sys, GPUSIM_GLOBAL_CONST float *lp, GPUSIM_GLOBAL float *lead,
    float coeff, float rhs, float heat_sp, float cool_sp, int has_hvac, int has_cooling,
    float w_z, float t_out, float w_out, float pb,
    float *t_new, float *m_sup, float *w_sup, float *q_zone, float *coil_h, float *coil_c,
    float *pw
) {
    int type = (int)sys[0];
    float c = GPUSIM_FMAX(coeff, 1.0e-12f);
    float t_free = rhs / c;
    float mass = sys[US_OT_Z_MASS];
    float fan = sys[US_OT_Z_FAN];
    *t_new = t_free;
    *m_sup = 0.0f;
    *w_sup = w_z;
    *q_zone = 0.0f;
    *coil_h = 0.0f;
    *coil_c = 0.0f;
    if (!has_hvac) return;

    if (type == US_OT_FANCOIL) {
        float frac = GPUSIM_FMIN(sys[US_OT_Z_OA] / mass, 1.0f);
        float w_mix = w_z + frac * (w_out - w_z);
        float cp = us_sz_cp(w_mix);
        float cp_off = us_sz_cp(GPUSIM_FMIN(w_mix, w_z));
        float h_oa = us_sz_enthalpy(t_out, w_out);
        float rise = fan / (mass * cp);
        float t_a = heat_sp, t_b = heat_sp + 10.0f;
        float h_a = us_sz_enthalpy(t_a, w_z), h_b = us_sz_enthalpy(t_b, w_z);
        float off_a = mass * cp_off * (us_ot_t_from_hw(h_a + frac * (h_oa - h_a), w_mix) + rise - t_a);
        float off_b = mass * cp_off * (us_ot_t_from_hw(h_b + frac * (h_oa - h_b), w_mix) + rise - t_b);
        float slope = (off_a - off_b) / 10.0f;
        float tz = (rhs + off_a + slope * t_a) / (c + slope);
        float t_eval = tz;
        int cooling = has_cooling && tz > cool_sp;
        int heating = tz < heat_sp;
        if (cooling) t_eval = cool_sp;
        if (heating) t_eval = heat_sp;
        float h_z = us_sz_enthalpy(t_eval, w_z);
        float t_fan = us_ot_t_from_hw(h_z + frac * (h_oa - h_z), w_mix) + rise;
        float off = mass * cp_off * (t_fan - t_eval);
        float deliv = off;
        float t_supw = w_mix;
        if (cooling) {
            float q_c = c * cool_sp - rhs;
            if (off > q_c) {
                float t_set = t_eval + q_c / (mass * cp_off);
                float t_full = lp[US_VAV_CHW_T] + 0.5f;
                float t_c, w_c, q_tot, q_sens;
                us_vav_chw_coil(
                    mass, t_fan, w_mix, GPUSIM_FMAX(t_set, t_full), lp[US_VAV_CHW_T], sys[US_OT_Z_COOL_CAP],
                    sys[US_OT_Z_COOL_UA], mass, pb,
                    t_fan - GPUSIM_FMAX(t_set, t_full), 0.0f, &t_c, &w_c, &q_tot, &q_sens
                );
                float part = q_tot > sys[US_OT_Z_COOL_CAP] ? sys[US_OT_Z_COOL_CAP] / q_tot : 1.0f;
                t_c = t_fan + part * (t_c - t_fan);
                t_supw = w_mix + part * (w_c - w_mix);
                *coil_c = q_tot * part;
                deliv = mass * cp_off * (t_c - t_eval);
                tz = (t_set >= t_full && part >= 1.0f) ? cool_sp : (rhs + deliv) / c;
            } else {
                tz = (rhs + off) / c;
            }
        } else if (heating) {
            float q_h = c * heat_sp - rhs;
            float heat = 0.0f;
            if (off < q_h) {
                float t_set = t_eval + q_h / (mass * cp_off);
                heat = GPUSIM_FMIN(GPUSIM_FMAX(mass * cp * (t_set - t_fan), 0.0f), sys[US_OT_Z_HEAT_CAP]);
            }
            *coil_h = heat;
            deliv = off + heat * cp_off / cp;
            tz = (heat > 0.0f && heat < sys[US_OT_Z_HEAT_CAP]) ? heat_sp : (rhs + deliv) / c;
        } else {
            deliv = c * tz - rhs;
        }
        *t_new = tz;
        *m_sup = mass;
        *w_sup = t_supw;
        *q_zone = deliv;
        pw[0] = fan;
        pw[4] = *coil_c;
        pw[5] = *coil_h;
        return;
    }

    int cooling = has_cooling && t_free > cool_sp;
    int heating = t_free < heat_sp;
    if (!cooling && !heating) return;
    float t_eval = cooling ? cool_sp : heat_sp;
    float load = cooling ? rhs - c * cool_sp : c * heat_sp - rhs;
    float sign = cooling ? -1.0f : 1.0f;

    if (type == US_OT_WSHP) {
        float water_t = lead[US_VAV_OUT_INIT] > 0.5f ? lead[US_VAV_OUT_TCND] : lp[US_OT_W_START_T];
        float coil_t = us_ot_water_temp(lp, water_t);
        float net, total, power, wc;
        us_ot_wshp_unit(sys, lp, cooling, t_eval, w_z, t_out, w_out, pb, coil_t, &net, &total, &power, &wc);
        float plr = net > 0.0f ? us_sz_clip(load / net, 0.0f, 1.0f) : 1.0f;
        float rtf = us_ot_run_fraction(plr, lp[US_OT_W_CYCLES], lp[US_OT_W_TAU], lp[US_OT_W_ON_FRAC]);
        float elec = power * rtf;
        float backup = 0.0f;
        if (!cooling && plr >= 1.0f && load > net && t_out <= lp[US_OT_W_BACKUP_MAX_T])
            backup = GPUSIM_FMIN(load - net, sys[US_OT_Z_BACKUP_CAP]);
        float deliv = plr * net + backup;
        *t_new = (plr < 1.0f) ? t_eval : (rhs + sign * deliv) / c;
        *m_sup = mass * plr;
        *w_sup = wc;
        *q_zone = sign * deliv;
        pw[0] = fan * plr;
        if (cooling) {
            pw[1] = elec;
            pw[4] = total * plr + elec;
            *coil_c = total * plr;
        } else {
            pw[2] = elec + backup;
            pw[4] = -(total * plr - elec);
            *coil_h = total * plr + backup;
        }
        pw[6] = 1.0f;
        return;
    }

    float frac = sys[US_OT_Z_OA];
    float t_mix = t_eval + frac * (t_out - t_eval);
    float w_mix = w_z + frac * (w_out - w_z);
    float cp = us_sz_cp(GPUSIM_FMIN(w_mix, w_z));
    float oa = mass * cp * (t_eval - t_mix);
    int met;
    float plr, run, deliv;
    if (cooling) {
        float total, sens, power;
        us_sz_cooling_coil(sys, t_mix, w_mix, mass, t_out, pb, &total, &sens, &power);
        plr = us_sz_solve_plr(load, sens, oa, -fan, 0.85f, 0.15f, &met);
        run = GPUSIM_FMIN(plr / (0.85f + 0.15f * plr), 1.0f);
        deliv = met && plr < 1.0f ? load : plr * (sens + oa - fan);
        pw[1] = power * run;
        *coil_c = total * plr;
        float t_coil = t_mix - sens / (mass * us_sz_cp(w_mix));
        float h_coil = us_sz_enthalpy(t_mix, w_mix) - total / mass;
        *w_sup = (h_coil - US_SZ_CP_DA * t_coil) / (US_SZ_HFG + US_SZ_CP_V * t_coil);
    } else {
        float cap = sys[US_OT_Z_HEAT_CAP];
        plr = us_sz_solve_plr(load, cap, -oa, fan, 0.8f, 0.2f, &met);
        run = GPUSIM_FMIN(plr / (0.8f + 0.2f * plr), 1.0f);
        deliv = met && plr < 1.0f ? load : plr * (cap - oa + fan);
        pw[3] = cap * run / lp[0];
        *coil_h = cap * plr;
        *w_sup = w_mix;
    }
    pw[0] = fan * run;
    *t_new = (plr < 1.0f) ? t_eval : (rhs + sign * deliv) / c;
    *m_sup = mass * plr;
    *q_zone = sign * deliv;
}

GPUSIM_FN void us_ot_record(GPUSIM_GLOBAL float *out, const float *pw) {
    out[US_VAV_OUT_M] = pw[4];
    out[US_VAV_OUT_T] = pw[5];
    out[US_VAV_OUT_W] = pw[6];
}

GPUSIM_FN void us_ot_building_step(
    int type, int lz, int z1, int hr, int is_warmup, float dt_sec,
    GPUSIM_GLOBAL_CONST float *zone_sys, GPUSIM_GLOBAL float *zone_sys_out, long long sys_stride,
    long long out_stride, int out_hdr
) {
    if (type == US_OT_PTAC) return;
    GPUSIM_GLOBAL_CONST float *lp = zone_sys + (long long)lz * sys_stride + US_VAV_BASE;
    GPUSIM_GLOBAL float *out = zone_sys_out + (long long)lz * out_stride;
    float q0 = 0.0f, q1 = 0.0f, flag = 0.0f;
    for (int z = lz; z < z1; ++z) {
        GPUSIM_GLOBAL_CONST float *zs = zone_sys + (long long)z * sys_stride;
        if ((int)zs[0] != type || z + (int)zs[US_OT_Z_LEAD] != lz) continue;
        GPUSIM_GLOBAL float *zo = zone_sys_out + (long long)z * out_stride;
        q0 += zo[US_VAV_OUT_M];
        q1 += zo[US_VAV_OUT_T];
        flag = GPUSIM_FMAX(flag, zo[US_VAV_OUT_W]);
    }
    float cool = 0.0f, gas = 0.0f, pump = 0.0f, tower = 0.0f;
    if (type == US_OT_WSHP) {
        float water_t = out[US_VAV_OUT_INIT] > 0.5f ? out[US_VAV_OUT_TCND] : lp[US_OT_W_START_T];
        out[US_VAV_OUT_INIT] = 1.0f;
        out[US_VAV_OUT_TCND] = water_t;
        if (flag <= 0.0f) return;
        float rho, cp;
        us_ot_water_props(water_t, &rho, &cp);
        float mcp = GPUSIM_FMAX(lp[US_OT_W_FLOW] * rho * cp, 1.0e-6f);
        float pumped = water_t + lp[US_OT_W_PUMP_EFF] * lp[US_OT_W_PUMP_W] / mcp;
        float coil_t = us_sz_clip(pumped, lp[US_OT_W_LOW], lp[US_OT_W_HIGH]);
        float boiler = 0.0f;
        if (pumped < lp[US_OT_W_LOW]) {
            boiler = GPUSIM_FMIN(mcp * (lp[US_OT_W_LOW] - pumped), lp[US_OT_W_BOILER_CAP]);
            coil_t = pumped + boiler / mcp;
        }
        if (boiler > 0.0f) {
            float plr = boiler / lp[US_OT_W_BOILER_CAP];
            GPUSIM_GLOBAL_CONST float *k = lp + US_OT_W_BOILER_CURVE;
            gas = boiler / (lp[US_OT_W_BOILER_EFF] * (k[0] + k[1] * plr + k[2] * plr * plr));
        }
        pump = lp[US_OT_W_PUMP_W];
        out[US_VAV_OUT_TCND] = coil_t + q0 / mcp;
    } else {
        float hw_w = (q1 > 1.0f && lp[US_VAV_HW_FLOW] > 0.0f) ? lp[US_VAV_HW_PUMP_W] : 0.0f;
        float chw_w = q0 > 1.0f ? lp[US_VAV_CHW_PUMP_W] : 0.0f;
        float cnd_w = q0 > 1.0f ? lp[US_VAV_CND_PUMP_W] : 0.0f;
        gas = us_vav_boiler(lp, GPUSIM_FMAX(0.0f, q1 - hw_w * lp[US_VAV_HW_PUMP_EFF]));
        if (q0 > 1.0f) {
            float q_cond;
            cool = us_vav_chiller(lp, q0 + chw_w * lp[US_VAV_CHW_PUMP_EFF], lp[US_VAV_CND_T], &q_cond);
        }
        pump = hw_w + chw_w + cnd_w;
    }
    if (is_warmup) return;
    GPUSIM_GLOBAL float *e = out + out_hdr;
    e[4 * 8760 + hr] += cool * dt_sec;
    e[6 * 8760 + hr] += gas * dt_sec;
    e[7 * 8760 + hr] += pump * dt_sec;
    e[8 * 8760 + hr] += tower * dt_sec;
}

#endif
