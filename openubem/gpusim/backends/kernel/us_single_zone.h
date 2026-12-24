#ifndef OPENUBEM_US_SINGLE_ZONE_H
#define OPENUBEM_US_SINGLE_ZONE_H

#define US_SZ_TYPE 4

#define US_SZ_P_ECON 1
#define US_SZ_P_DESIGN 2
#define US_SZ_P_HEAT_PUMP 8
#define US_SZ_P_MASS 9
#define US_SZ_P_FAN 10
#define US_SZ_P_T_SP_MIN 11
#define US_SZ_P_COOL_CAP 12
#define US_SZ_P_A0 13
#define US_SZ_P_COOL_COP 14
#define US_SZ_P_HEAT_CAP 15
#define US_SZ_P_HEAT_COP 16
#define US_SZ_P_HP_MIN_T 17
#define US_SZ_P_BACKUP_MAX_T 18
#define US_SZ_P_BACKUP_CAP 19
#define US_SZ_P_BACKUP_EFF 20
#define US_SZ_P_GAS_CAP 21
#define US_SZ_P_GAS_EFF 22
#define US_SZ_P_DEFROST 23
#define US_SZ_P_COUNT 24

#define US_SZ_CP_DA 1.00484e3f
#define US_SZ_CP_V 1.85895e3f
#define US_SZ_HFG 2.50094e6f
#define US_SZ_RD 287.042f

typedef struct {
    float net;
    float frt;
    float fan_w;
    float cool_w;
    float heat_elec_w;
    float defrost_w;
    float gas_w;
    float coil_total_w;
    float coil_sens_w;
    float coil_heat_w;
    float oa_mass;
    float w_removed;
    float mass_run;
} UsSzOut;

GPUSIM_FN float us_sz_clip(float x, float lo, float hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

GPUSIM_FN float us_sz_psat(float t) {
    float k = t + 273.15f;
    float v;
    if (t < 0.0f) {
        v = -5.6745359e3f / k + 6.3925247f - 9.677843e-3f * k + 6.2215701e-7f * k * k
            + 2.0747825e-9f * k * k * k - 9.484024e-13f * k * k * k * k + 4.1635019f * logf(k);
    } else {
        v = -5.8002206e3f / k + 1.3914993f - 4.8640239e-2f * k + 4.1764768e-5f * k * k
            - 1.4452093e-8f * k * k * k + 6.5459673f * logf(k);
    }
    return expf(v);
}

GPUSIM_FN float us_sz_wsat(float t, float p) {
    float ps = us_sz_psat(t);
    if (ps > 0.9f * p) ps = 0.9f * p;
    return 0.621945f * ps / (p - ps);
}

GPUSIM_FN float us_sz_enthalpy(float t, float w) {
    return US_SZ_CP_DA * t + w * (US_SZ_HFG + US_SZ_CP_V * t);
}

GPUSIM_FN float us_sz_cp(float w) {
    return US_SZ_CP_DA + US_SZ_CP_V * w;
}

GPUSIM_FN float us_sz_rho(float p, float t, float w) {
    return p / (US_SZ_RD * (t + 273.15f) * (1.0f + 1.607858f * w));
}

GPUSIM_FN float us_sz_wet_bulb(float t, float w, float p) {
    float lo = -50.0f;
    float hi = t;
    for (int i = 0; i < 30; ++i) {
        float mid = 0.5f * (lo + hi);
        float ws = us_sz_wsat(mid, p);
        float wm = ((2501.0f - 2.326f * mid) * ws - 1.006f * (t - mid))
                   / (2501.0f + 1.86f * t - 4.186f * mid);
        if (wm > w) hi = mid;
        else lo = mid;
    }
    return 0.5f * (lo + hi);
}

GPUSIM_FN float us_sz_t_sat_from_h(float h, float p) {
    float lo = -60.0f;
    float hi = 80.0f;
    for (int i = 0; i < 30; ++i) {
        float mid = 0.5f * (lo + hi);
        if (us_sz_enthalpy(mid, us_sz_wsat(mid, p)) > h) hi = mid;
        else lo = mid;
    }
    return 0.5f * (lo + hi);
}

GPUSIM_FN float us_sz_quad(float a, float b, float c, float x) {
    return a + x * (b + x * c);
}

GPUSIM_FN float us_sz_cubic(float a, float b, float c, float d, float x) {
    return a + x * (b + x * (c + x * d));
}

GPUSIM_FN float us_sz_cool_cap_ft(float wb, float t_out) {
    float x = us_sz_clip(wb, 12.77778f, 23.88889f);
    float y = us_sz_clip(t_out, 18.0f, 46.11111f);
    return 0.942587793f + 0.009543347f * x + 0.00068377f * x * x - 0.011042676f * y
           + 0.000005249f * y * y - 0.00000972f * x * y;
}

GPUSIM_FN float us_sz_cool_eir_ft(float wb, float t_out) {
    float x = us_sz_clip(wb, 12.77778f, 23.88889f);
    float y = us_sz_clip(t_out, 18.0f, 46.11111f);
    return 0.342414409f + 0.034885008f * x - 0.0006237f * x * x + 0.004977216f * y
           + 0.000437951f * y * y - 0.000728028f * x * y;
}

GPUSIM_FN void us_sz_cooling_coil(
    GPUSIM_GLOBAL_CONST float *s, float t_in, float w_in, float mass, float t_out, float p,
    float *total_out, float *sens_out, float *power_out
) {
    float ff = us_sz_clip(mass / us_sz_rho(p, t_in, w_in) / s[US_SZ_P_DESIGN], 0.5f, 1.5f);
    float bf = expf(-s[US_SZ_P_A0] / mass);
    float w = w_in;
    float wb = t_in;
    float total = 0.0f;
    float shr = 1.0f;
    for (int it = 0; it < 2; ++it) {
        wb = us_sz_wet_bulb(t_in, w, p);
        total = s[US_SZ_P_COOL_CAP] * us_sz_cool_cap_ft(wb, t_out) * us_sz_quad(0.8f, 0.2f, 0.0f, ff);
        float h_in = us_sz_enthalpy(t_in, w);
        float h_adp = h_in - total / mass / (1.0f - bf);
        float w_adp = us_sz_wsat(us_sz_t_sat_from_h(h_adp, p), p);
        if (w >= w_adp) {
            shr = us_sz_clip((us_sz_enthalpy(t_in, w_adp) - h_adp) / (h_in - h_adp), 0.0f, 1.0f);
            break;
        }
        w = w_adp;
        shr = 1.0f;
    }
    float eir = us_sz_cool_eir_ft(wb, t_out) * us_sz_quad(1.1552f, -0.1808f, 0.0256f, ff)
                / s[US_SZ_P_COOL_COP];
    *total_out = total;
    *sens_out = total * shr;
    *power_out = total * eir;
}

GPUSIM_FN float us_sz_solve_plr(
    float load, float coil, float oa, float fan, float plf0, float plf1, int *met
) {
    float plr = 1.0f;
    for (int i = 0; i < 8; ++i) {
        float denom = coil + oa + fan / (plf0 + plf1 * plr);
        if (denom <= 0.0f) {
            *met = 0;
            return 1.0f;
        }
        plr = load / denom;
        if (plr > 1.0f) plr = 1.0f;
    }
    *met = (coil + oa + fan / (plf0 + plf1 * plr) >= load) ? 1 : 0;
    return plr;
}

GPUSIM_FN void us_sz_cooling(
    GPUSIM_GLOBAL_CONST float *s, float oa_frac, float t_z, float w_z, float load,
    float t_o, float w_o, float p, float mass_prev, UsSzOut *o
) {
    float mass = s[US_SZ_P_MASS];
    float fan_power = s[US_SZ_P_FAN];
    float cp = us_sz_cp(w_z);
    float rise = fan_power / (mass * cp);
    float frac = oa_frac;
    if (s[US_SZ_P_ECON] > 0.5f && t_o < t_z) {
        float t_sp = s[US_SZ_P_T_SP_MIN];
        if (mass_prev > 1.0e-3f) {
            t_sp = us_sz_clip(t_z - load / (mass_prev * cp), s[US_SZ_P_T_SP_MIN], 45.0f);
        }
        float x = (t_sp - rise - t_z) / (t_o - t_z);
        frac = us_sz_clip(x, oa_frac, 1.0f);
    }
    float t_m = t_z + frac * (t_o - t_z);
    float w_m = w_z + frac * (w_o - w_z);
    float oa = mass * cp * (t_z - t_m);
    float air = oa - fan_power;
    if (air >= load * (1.0f - 1.0e-6f)) {
        float frt = load / (air > 1.0e-9f ? air : 1.0e-9f);
        if (frt > 1.0f) frt = 1.0f;
        o->frt = frt;
        o->net = load;
        o->oa_mass = frt * mass * frac;
        return;
    }
    float total, sens, power;
    float t_in = t_m + rise;
    us_sz_cooling_coil(s, t_in, w_m, mass, t_o, p, &total, &sens, &power);
    int met;
    float plr = us_sz_solve_plr(load, sens, oa, -fan_power, 0.85f, 0.15f, &met);
    float frt = plr / (0.85f + 0.15f * plr);
    if (frt > 1.0f) frt = 1.0f;
    float full = sens + oa - fan_power;
    o->frt = frt;
    o->net = (met || load < full) ? load : full;
    o->cool_w = power * frt;
    o->coil_total_w = total * plr;
    o->coil_sens_w = sens * plr;
    o->oa_mass = frt * mass * frac;
    o->w_removed = (total - sens) * plr / (US_SZ_HFG + US_SZ_CP_V * t_in);
}

GPUSIM_FN void us_sz_heating(
    GPUSIM_GLOBAL_CONST float *s, float oa_frac, float t_z, float w_z, float load,
    float t_o, float w_o, float p, UsSzOut *o
) {
    float mass = s[US_SZ_P_MASS];
    float fan_power = s[US_SZ_P_FAN];
    float t_m = t_z + oa_frac * (t_o - t_z);
    float w_m = w_z + oa_frac * (w_o - w_z);
    float cp = us_sz_cp(w_m);
    float rise = fan_power / (mass * cp);
    float oa = mass * cp * (t_m - t_z);
    float net = oa + fan_power;
    int met;
    if (s[US_SZ_P_HEAT_PUMP] < 0.5f) {
        float cap = s[US_SZ_P_GAS_CAP];
        float plr = us_sz_solve_plr(load, cap, oa, fan_power, 0.8f, 0.2f, &met);
        float frt = plr / (0.8f + 0.2f * plr);
        if (frt > 1.0f) frt = 1.0f;
        o->frt = frt;
        o->gas_w = cap * frt / s[US_SZ_P_GAS_EFF];
        o->coil_heat_w = cap * plr;
        o->net = met ? load : cap + net;
        o->oa_mass = frt * mass * oa_frac;
        return;
    }
    float cap_delivered = 0.0f;
    if (t_o > s[US_SZ_P_HP_MIN_T]) {
        float rated = s[US_SZ_P_HEAT_CAP];
        float ff = mass / us_sz_rho(p, t_m + rise, w_m) / s[US_SZ_P_DESIGN];
        float tx = us_sz_clip(t_o, -20.0f, 20.0f);
        float total = rated
            * us_sz_cubic(0.758746f, 0.027626f, 0.000148716f, 0.0000034992f, tx)
            * us_sz_cubic(0.84f, 0.16f, 0.0f, 0.0f, us_sz_clip(ff, 0.5f, 1.5f));
        float eir = us_sz_cubic(1.19248f, -0.0300438f, 0.00103745f, -0.000023328f, tx)
            * us_sz_quad(1.3824f, -0.4336f, 0.0512f, us_sz_clip(ff, 0.0f, 1.0f))
            / s[US_SZ_P_HEAT_COP];
        float cap_mult = 1.0f;
        float pow_mult = 1.0f;
        float q_defrost = 0.0f;
        int defrosting = t_o < 5.0f;
        if (defrosting) {
            float dw = w_o - us_sz_wsat(0.82f * t_o - 8.589f, p);
            if (dw < 1.0e-6f) dw = 1.0e-6f;
            cap_mult = us_sz_clip(0.909f - 107.33f * dw, 0.0f, 1.0f);
            pow_mult = us_sz_clip(0.90f - 36.45f * dw, 0.0f, 1.0f);
            q_defrost = 0.01f * s[US_SZ_P_DEFROST] * (7.222f - t_o) * (rated / 1.01667f);
        }
        float cap = total * cap_mult;
        float power = total * eir;
        float plr = us_sz_solve_plr(load, cap, oa, fan_power, 0.75f, 0.25f, &met);
        if (!met) plr = 1.0f;
        float extra = cap > 0.0f ? q_defrost / cap : 0.0f;
        float plr_eff = plr + extra;
        if (plr_eff > 1.0f) plr_eff = 1.0f;
        float frt = plr_eff / (0.75f + 0.25f * plr_eff);
        if (frt > 1.0f) frt = 1.0f;
        o->heat_elec_w = power * frt * pow_mult;
        if (defrosting) o->defrost_w = rated / 1.01667f * s[US_SZ_P_DEFROST] * frt;
        if (met && plr + extra <= 1.0f) {
            o->frt = frt;
            o->coil_heat_w = cap * plr;
            o->net = load;
            o->oa_mass = frt * mass * oa_frac;
            return;
        }
        cap_delivered = met ? cap : cap - q_defrost;
    }
    float backup = 0.0f;
    if (t_o < s[US_SZ_P_BACKUP_MAX_T]) {
        float limit = mass * cp * (50.0f - (t_m + rise)) - cap_delivered;
        float top = s[US_SZ_P_BACKUP_CAP] < limit ? s[US_SZ_P_BACKUP_CAP] : limit;
        if (top < 0.0f) top = 0.0f;
        backup = us_sz_clip(load - net - cap_delivered, 0.0f, top);
    }
    if (backup > 0.0f) {
        o->gas_w = backup / (s[US_SZ_P_BACKUP_EFF]
                             * us_sz_quad(0.8f, 0.2f, 0.0f, backup / s[US_SZ_P_BACKUP_CAP]));
    }
    float full = net + cap_delivered + backup;
    o->frt = 1.0f;
    o->coil_heat_w = cap_delivered + backup;
    o->net = load < full ? load : full;
    o->oa_mass = mass * oa_frac;
}

GPUSIM_FN void us_sz_step(
    GPUSIM_GLOBAL_CONST float *s, float oa_frac, float t_z, float w_z, float q_cool, float q_heat,
    float t_o, float w_o, float p, float mass_prev, UsSzOut *o
) {
    o->net = 0.0f;
    o->frt = 0.0f;
    o->fan_w = 0.0f;
    o->cool_w = 0.0f;
    o->heat_elec_w = 0.0f;
    o->defrost_w = 0.0f;
    o->gas_w = 0.0f;
    o->coil_total_w = 0.0f;
    o->coil_sens_w = 0.0f;
    o->coil_heat_w = 0.0f;
    o->oa_mass = 0.0f;
    o->w_removed = 0.0f;
    o->mass_run = 0.0f;
    if (q_cool > 0.0f && s[US_SZ_P_COOL_CAP] > 0.0f) {
        us_sz_cooling(s, oa_frac, t_z, w_z, q_cool, t_o, w_o, p, mass_prev, o);
    } else if (q_heat > 0.0f) {
        us_sz_heating(s, oa_frac, t_z, w_z, q_heat, t_o, w_o, p, o);
    }
    o->fan_w = s[US_SZ_P_FAN] * o->frt;
    o->mass_run = o->frt * s[US_SZ_P_MASS];
}

#endif
