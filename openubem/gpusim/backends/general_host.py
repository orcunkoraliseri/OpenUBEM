"""Native multi-threaded C++17 host backend for ``GeneralBatch`` simulations."""

from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time

import numpy as np

from openubem.gpusim.backends.general_cuda import GeneralSimResult, zone_case_rh
from openubem.gpusim.general_model import (
    SYS_OUT_STRIDE,
    GeneralBatch,
    check_weather_steps,
    coil_outputs,
    zone_hour_inputs,
    needs_sizing,
    size_zone_systems,
    sizing_batch,
)
from openubem.gpusim.weather import WeatherSeries

_KERNEL_DIR = Path(__file__).resolve().parent / "kernel"
_HEADER_PATH = _KERNEL_DIR / "general_common.h"

_HOST_WRAPPER_SRC = r"""
#define GPUSIM_HOST
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <thread>
#include <vector>

#include "general_common.h"

extern "C" {

typedef struct {
    int32_t B;
    int32_t Z;
    int32_t S;
    int32_t sph;
    int32_t steps_per_day;
    int32_t n_run_steps;
    int32_t has_shading;
    int32_t record_zone_temp;
    int32_t max_workers;

    const int32_t *site_idx;
    const int32_t *terrain_idx;
    const int32_t *zone_offset;
    const int32_t *surf_offset;
    const float *site_ground_temp;
    const int32_t *warmup_min_days;
    const int32_t *warmup_max_days;
    const float *loads_conv_tol;
    const float *temp_conv_tol;
    const float *h_conv_min;

    const int32_t *zone_surf_offset;
    const int32_t *zone_sf_offset;
    const float *zone_volume;
    const float *zone_centroid_z;
    const int32_t *zone_has_hvac;
    const int32_t *zone_has_cooling;
    const float *zone_max_heat_sup_t;
    const float *zone_min_cool_sup_t;
    const float *zone_heat_sp_hr;
    const float *zone_cool_sp_hr;
    const float *zone_gain_conv_hr;
    const float *zone_gain_rad_hr;
    const float *zone_vent_flow_hr;
    const float *zone_total_op_aa;
    const float *zone_floor_area_sw;
    const float *zone_floor_alpha_eff;
    const float *zone_total_eps_area;
    const float *zone_skin;

    const int32_t *surf_class;
    const int32_t *surf_boundary;
    const int32_t *surf_partner_idx;
    const float *surf_area;
    const float *surf_tilt_deg;
    const float *surf_cos_tilt;
    const float *surf_sin_tilt;
    const float *surf_azimuth_deg;
    const float *surf_nx;
    const float *surf_ny;
    const float *surf_nz;
    const float *surf_centroid_z;
    const float *surf_height;
    const float *surf_roughness_mult;
    const int32_t *surf_sun_exposed;
    const int32_t *surf_wind_exposed;
    const float *surf_solar_abs_out;
    const float *surf_solar_abs_in;
    const float *surf_eps_in;
    const float *surf_eps_out;
    const float *surf_vf_ground;
    const float *surf_vf_sky;
    const float *surf_vf_sky_ir;
    const float *surf_vf_ground_ir;
    const float *surf_air_sky_split;
    const float *surf_osc_c_const;
    const float *surf_osc_t_const;
    const float *surf_osc_c_out;
    const float *surf_osc_c_zone;
    const float *surf_scon;
    const float *surf_t_norm;
    const float *surf_a_norm;
    const float *surf_tau_diff;
    const float *surf_abs_diff;
    const float *surf_win_curve;
    const int32_t *surf_n_modes;
    const float *surf_ctf_out0;
    const float *surf_ctf_cross0;
    const float *surf_ctf_in0;
    const float *surf_lag_oo;
    const float *surf_lag_oi;
    const float *surf_lag_io;
    const float *surf_lag_ii;
    const float *surf_m_decay;
    const float *surf_m_gno;
    const float *surf_m_gni;
    const float *surf_m_goo;
    const float *surf_m_goi;
    const float *surf_m_co;
    const float *surf_m_ci;
    const float *surf_m_so;
    const float *surf_m_si;

    const float *script_f_sigma;
    const float *surf_dif_sky_shdg;
    const float *surf_dif_hor_shdg;
    const uint8_t *surf_sunlit_u8;

    const float *wu_w[15];
    const float *run_w[15];

    float *hourly_heating_j;
    float *hourly_cooling_j;
    float *zone_annual_kwh;
    float *zone_annual_cool_kwh;
    float *zone_temp_rec;
    int32_t *warmup_days_out;
    int32_t has_sys;
    const float *zone_sys;
    float *zone_sys_out;
    int32_t has_water;
    const float *zone_water;
    int32_t has_water_fix;
    const int32_t *zone_water_fix_offset;
    const float *zone_water_fix;
    int32_t has_mult;
    const float *zone_mult;
    int32_t has_case;
    const int32_t *zone_case_offset;
    const float *zone_case_par;
    const float *zone_case_hr;
    float *zone_case_rh;
    int32_t *unconverged_steps;
} HostBatchArgs;

static void run_one_building(int b, const HostBatchArgs *a,
    std::vector<float> &t_surf_in, std::vector<float> &t_surf_out,
    std::vector<float> &t_surf_in_prev, std::vector<float> &t_surf_out_prev,
    std::vector<float> &t_surf_in_old, std::vector<float> &theta1_win,
    std::vector<float> &theta2_win, std::vector<float> &h_conv_in,
    std::vector<float> &ctf_const_in, std::vector<float> &ctf_const_out,
    std::vector<float> &q_sol_out, std::vector<float> &q_sw_in,
    std::vector<float> &q_sol_win, std::vector<float> &modal_z,
    std::vector<float> &t_mat, std::vector<float> &xmat,
    std::vector<float> &dsxmat, std::vector<float> &w_zone,
    std::vector<float> &w_zone_avg, std::vector<float> &w_prev,
    std::vector<float> &dsw_prev, std::vector<int32_t> &num_sys_last
) {
    int si = a->site_idx[b];
    float t0_site = a->wu_w[0][si * a->steps_per_day];
    float w0_site = a->wu_w[1][si * a->steps_per_day];

    int z0 = a->zone_offset[b];
    int z1 = a->zone_offset[b + 1];
    for (int z = z0; z < z1; ++z) {
        t_mat[z] = 23.0f;
        w_zone[z] = w0_site;
        w_zone_avg[z] = w0_site;
        num_sys_last[z] = 1;
        for (int k = 0; k < 4; ++k) {
            xmat[z * 4 + k] = 23.0f;
            dsxmat[z * 4 + k] = 23.0f;
            w_prev[z * 4 + k] = w0_site;
            dsw_prev[z * 4 + k] = w0_site;
        }
    }

    int s0 = a->surf_offset[b];
    int s1 = a->surf_offset[b + 1];
    for (int s = s0; s < s1; ++s) {
        int bnd = a->surf_boundary[s];
        float ti = 23.0f;
        float to = 23.0f;
        if (bnd == BOUND_OUTDOORS || bnd == BOUND_WINDOW || bnd == BOUND_DOOR) {
            to = gen_out_dry_bulb_at(t0_site, a->surf_centroid_z[s]);
        }
        t_surf_in[s] = ti;
        t_surf_out[s] = to;
        t_surf_in_prev[s] = ti;
        t_surf_out_prev[s] = to;
        theta1_win[s] = to + GEN_KELVIN;
        theta2_win[s] = ti + GEN_KELVIN;
        int nm = a->surf_n_modes[s];
        if (nm > 0) {
            int mbase = s * GEN_MAX_MODES;
            for (int k = 0; k < nm; ++k) {
                modal_z[mbase + k] = (
                    a->surf_m_so[mbase + k] * to + a->surf_m_si[mbase + k] * ti
                );
            }
        }
    }

    float max_t_prev = -9999.0f;
    float min_t_prev = 1000.0f;
    float max_h_prev = -9999.0f;
    int wu_done = 0;
    int max_wu = a->warmup_max_days[b];
    for (int day = 1; day <= max_wu; ++day) {
        float max_t = -9999.0f;
        float min_t = 1000.0f;
        float max_h = -9999.0f;
        for (int step = 0; step < a->steps_per_day; ++step) {
            int begin_env = (day == 1 && step == 0) ? 1 : 0;
            gen_step_building(
                b, step, 1, begin_env, a->sph, a->steps_per_day, a->has_shading, 0,
                a->site_idx, a->terrain_idx, a->zone_offset, a->surf_offset,
                a->site_ground_temp, a->h_conv_min,
                a->zone_surf_offset, a->zone_sf_offset, a->zone_volume,
                a->zone_centroid_z, a->zone_has_hvac, a->zone_has_cooling,
                a->zone_max_heat_sup_t, a->zone_min_cool_sup_t,
                a->zone_heat_sp_hr, a->zone_cool_sp_hr, a->zone_gain_conv_hr,
                a->zone_gain_rad_hr, a->zone_vent_flow_hr, a->zone_total_op_aa,
                a->zone_floor_area_sw, a->zone_floor_alpha_eff, a->zone_total_eps_area, a->zone_skin,
                a->surf_class, a->surf_boundary, a->surf_partner_idx, a->surf_area,
                a->surf_tilt_deg, a->surf_cos_tilt, a->surf_sin_tilt,
                a->surf_azimuth_deg, a->surf_nx, a->surf_ny, a->surf_nz,
                a->surf_centroid_z, a->surf_height, a->surf_roughness_mult,
                a->surf_sun_exposed, a->surf_wind_exposed, a->surf_solar_abs_out,
                a->surf_solar_abs_in, a->surf_eps_in, a->surf_eps_out,
                a->surf_vf_ground, a->surf_vf_sky, a->surf_vf_sky_ir,
                a->surf_vf_ground_ir, a->surf_air_sky_split, a->surf_osc_c_const,
                a->surf_osc_t_const, a->surf_osc_c_out, a->surf_osc_c_zone,
                a->surf_scon, a->surf_t_norm, a->surf_a_norm, a->surf_tau_diff,
                a->surf_abs_diff, a->surf_win_curve, a->surf_n_modes, a->surf_ctf_out0,
                a->surf_ctf_cross0, a->surf_ctf_in0, a->surf_lag_oo, a->surf_lag_oi,
                a->surf_lag_io, a->surf_lag_ii, a->surf_m_decay, a->surf_m_gno,
                a->surf_m_gni, a->surf_m_goo, a->surf_m_goi, a->surf_m_co,
                a->surf_m_ci, a->script_f_sigma, a->surf_dif_sky_shdg, a->surf_dif_hor_shdg,
                a->surf_sunlit_u8,
                a->wu_w[0], a->wu_w[1], a->wu_w[2], a->wu_w[3], a->wu_w[4],
                a->wu_w[5], a->wu_w[6], a->wu_w[7], a->wu_w[8], a->wu_w[9],
                a->wu_w[10], a->wu_w[11], a->wu_w[12], a->wu_w[13], a->wu_w[14],
                t_surf_in.data(), t_surf_out.data(), t_surf_in_prev.data(),
                t_surf_out_prev.data(), t_surf_in_old.data(), theta1_win.data(),
                theta2_win.data(), h_conv_in.data(), ctf_const_in.data(),
                ctf_const_out.data(), q_sol_out.data(), q_sw_in.data(),
                q_sol_win.data(), modal_z.data(), t_mat.data(), xmat.data(),
                dsxmat.data(), w_zone.data(), w_zone_avg.data(), w_prev.data(),
                dsw_prev.data(), num_sys_last.data(),
                a->hourly_heating_j, a->hourly_cooling_j,
                a->zone_annual_kwh, a->zone_annual_cool_kwh, a->zone_temp_rec,
                &max_t, &min_t, &max_h,
                a->has_sys, a->zone_sys, a->zone_sys_out,
                a->has_water, a->zone_water,
                a->has_water_fix, a->zone_water_fix_offset, a->zone_water_fix,
                a->has_mult, a->zone_mult,
                a->has_case, a->zone_case_offset, a->zone_case_par, a->zone_case_hr, a->zone_case_rh,
                nullptr
            );
        }
        int pass_max = (GPUSIM_FABS(max_t_prev - max_t) <= a->temp_conv_tol[b]);
        int pass_min = (GPUSIM_FABS(min_t_prev - min_t) <= a->temp_conv_tol[b]);
        float eff_h = GPUSIM_FABS(GPUSIM_FMAX(max_h, GEN_WARMUP_MIN_LOAD));
        float eff_hp = GPUSIM_FABS(GPUSIM_FMAX(max_h_prev, GEN_WARMUP_MIN_LOAD));
        int pass_h = (max_h > 1.0e-4f)
            ? (GPUSIM_FABS((eff_h - eff_hp) / eff_h) <= a->loads_conv_tol[b])
            : 1;
        if ((pass_max && pass_min && pass_h && day >= a->warmup_min_days[b])
            || (day >= max_wu)) {
            wu_done = day;
            break;
        }
        max_t_prev = max_t;
        min_t_prev = min_t;
        max_h_prev = eff_h;
    }
    a->warmup_days_out[b] = wu_done;

    float d1 = 0.0f, d2 = 0.0f, d3 = 0.0f;
    for (int step = 0; step < a->n_run_steps; ++step) {
        gen_step_building(
            b, step, 0, 0, a->sph, a->n_run_steps, a->has_shading,
            a->record_zone_temp,
            a->site_idx, a->terrain_idx, a->zone_offset, a->surf_offset,
            a->site_ground_temp, a->h_conv_min,
            a->zone_surf_offset, a->zone_sf_offset, a->zone_volume,
            a->zone_centroid_z, a->zone_has_hvac, a->zone_has_cooling,
            a->zone_max_heat_sup_t, a->zone_min_cool_sup_t,
            a->zone_heat_sp_hr, a->zone_cool_sp_hr, a->zone_gain_conv_hr,
            a->zone_gain_rad_hr, a->zone_vent_flow_hr, a->zone_total_op_aa,
            a->zone_floor_area_sw, a->zone_floor_alpha_eff, a->zone_total_eps_area, a->zone_skin,
            a->surf_class, a->surf_boundary, a->surf_partner_idx, a->surf_area,
            a->surf_tilt_deg, a->surf_cos_tilt, a->surf_sin_tilt,
            a->surf_azimuth_deg, a->surf_nx, a->surf_ny, a->surf_nz,
            a->surf_centroid_z, a->surf_height, a->surf_roughness_mult,
            a->surf_sun_exposed, a->surf_wind_exposed, a->surf_solar_abs_out,
            a->surf_solar_abs_in, a->surf_eps_in, a->surf_eps_out,
            a->surf_vf_ground, a->surf_vf_sky, a->surf_vf_sky_ir,
            a->surf_vf_ground_ir, a->surf_air_sky_split, a->surf_osc_c_const,
            a->surf_osc_t_const, a->surf_osc_c_out, a->surf_osc_c_zone,
            a->surf_scon, a->surf_t_norm, a->surf_a_norm, a->surf_tau_diff,
            a->surf_abs_diff, a->surf_win_curve, a->surf_n_modes, a->surf_ctf_out0,
            a->surf_ctf_cross0, a->surf_ctf_in0, a->surf_lag_oo, a->surf_lag_oi,
            a->surf_lag_io, a->surf_lag_ii, a->surf_m_decay, a->surf_m_gno,
            a->surf_m_gni, a->surf_m_goo, a->surf_m_goi, a->surf_m_co,
            a->surf_m_ci, a->script_f_sigma, a->surf_dif_sky_shdg, a->surf_dif_hor_shdg,
            a->surf_sunlit_u8,
            a->run_w[0], a->run_w[1], a->run_w[2], a->run_w[3], a->run_w[4],
            a->run_w[5], a->run_w[6], a->run_w[7], a->run_w[8], a->run_w[9],
            a->run_w[10], a->run_w[11], a->run_w[12], a->run_w[13], a->run_w[14],
            t_surf_in.data(), t_surf_out.data(), t_surf_in_prev.data(),
            t_surf_out_prev.data(), t_surf_in_old.data(), theta1_win.data(),
            theta2_win.data(), h_conv_in.data(), ctf_const_in.data(),
            ctf_const_out.data(), q_sol_out.data(), q_sw_in.data(),
            q_sol_win.data(), modal_z.data(), t_mat.data(), xmat.data(),
            dsxmat.data(), w_zone.data(), w_zone_avg.data(), w_prev.data(),
            dsw_prev.data(), num_sys_last.data(),
            a->hourly_heating_j, a->hourly_cooling_j,
            a->zone_annual_kwh, a->zone_annual_cool_kwh, a->zone_temp_rec,
            &d1, &d2, &d3,
            a->has_sys, a->zone_sys, a->zone_sys_out,
                a->has_water, a->zone_water,
                a->has_water_fix, a->zone_water_fix_offset, a->zone_water_fix,
                a->has_mult, a->zone_mult,
                a->has_case, a->zone_case_offset, a->zone_case_par, a->zone_case_hr, a->zone_case_rh,
                a->unconverged_steps ? a->unconverged_steps + b : nullptr
        );
    }
}

int gen_run_host_batch(const HostBatchArgs *a) {
    if (!a || a->B <= 0) return 0;
    size_t s_tot = static_cast<size_t>(a->S);
    size_t z_tot = static_cast<size_t>(a->Z);

    std::vector<float> t_surf_in(s_tot, 0.0f), t_surf_out(s_tot, 0.0f);
    std::vector<float> t_surf_in_prev(s_tot, 0.0f), t_surf_out_prev(s_tot, 0.0f);
    std::vector<float> t_surf_in_old(s_tot, 0.0f), theta1_win(s_tot, 0.0f);
    std::vector<float> theta2_win(s_tot, 0.0f), h_conv_in(s_tot, 0.0f);
    std::vector<float> ctf_const_in(s_tot, 0.0f), ctf_const_out(s_tot, 0.0f);
    std::vector<float> q_sol_out(s_tot, 0.0f), q_sw_in(s_tot, 0.0f);
    std::vector<float> q_sol_win(s_tot, 0.0f), modal_z(s_tot * 12, 0.0f);

    std::vector<float> t_mat(z_tot, 0.0f), xmat(z_tot * 4, 0.0f);
    std::vector<float> dsxmat(z_tot * 4, 0.0f), w_zone(z_tot, 0.0f);
    std::vector<float> w_zone_avg(z_tot, 0.0f), w_prev(z_tot * 4, 0.0f);
    std::vector<float> dsw_prev(z_tot * 4, 0.0f);
    std::vector<int32_t> num_sys_last(z_tot, 1);

    int hw = std::max(1, static_cast<int>(std::thread::hardware_concurrency()));
    int req = (a->max_workers > 0) ? a->max_workers : hw;
    int n_threads = std::min(static_cast<int>(a->B), std::max(1, req));

    std::atomic<int> next_b{0};
    auto worker = [&]() {
        while (true) {
            int b = next_b.fetch_add(1, std::memory_order_relaxed);
            if (b >= a->B) break;
            run_one_building(
                b, a,
                t_surf_in, t_surf_out, t_surf_in_prev, t_surf_out_prev,
                t_surf_in_old, theta1_win, theta2_win, h_conv_in,
                ctf_const_in, ctf_const_out, q_sol_out, q_sw_in,
                q_sol_win, modal_z, t_mat, xmat, dsxmat, w_zone,
                w_zone_avg, w_prev, dsw_prev, num_sys_last
            );
        }
    };

    if (n_threads <= 1) {
        worker();
        return 0;
    }
    std::vector<std::thread> threads;
    threads.reserve(n_threads);
    for (int t = 0; t < n_threads; ++t) {
        threads.emplace_back(worker);
    }
    for (auto &th : threads) {
        th.join();
    }
    return 0;
}

} // extern "C"
"""

_WEATHER_ATTRS: tuple[str, ...] = (
    "dry_bulb",
    "hum_rat",
    "baro_press",
    "sky_temp",
    "wind_speed",
    "wind_dir",
    "wet_bulb",
    "is_rain",
    "dni",
    "dhi",
    "solcos_x",
    "solcos_y",
    "solcos_z",
    "perez_f1",
    "perez_f2",
)

_C_INT32_P = ctypes.POINTER(ctypes.c_int32)
_C_FLOAT_P = ctypes.POINTER(ctypes.c_float)
_C_UINT8_P = ctypes.POINTER(ctypes.c_uint8)
_FLOAT_PTR_ARRAY_15 = _C_FLOAT_P * 15


class _HostBatchArgs(ctypes.Structure):
    _fields_ = [
        ("B", ctypes.c_int32),
        ("Z", ctypes.c_int32),
        ("S", ctypes.c_int32),
        ("sph", ctypes.c_int32),
        ("steps_per_day", ctypes.c_int32),
        ("n_run_steps", ctypes.c_int32),
        ("has_shading", ctypes.c_int32),
        ("record_zone_temp", ctypes.c_int32),
        ("max_workers", ctypes.c_int32),
        ("site_idx", _C_INT32_P),
        ("terrain_idx", _C_INT32_P),
        ("zone_offset", _C_INT32_P),
        ("surf_offset", _C_INT32_P),
        ("site_ground_temp", _C_FLOAT_P),
        ("warmup_min_days", _C_INT32_P),
        ("warmup_max_days", _C_INT32_P),
        ("loads_conv_tol", _C_FLOAT_P),
        ("temp_conv_tol", _C_FLOAT_P),
        ("h_conv_min", _C_FLOAT_P),
        ("zone_surf_offset", _C_INT32_P),
        ("zone_sf_offset", _C_INT32_P),
        ("zone_volume", _C_FLOAT_P),
        ("zone_centroid_z", _C_FLOAT_P),
        ("zone_has_hvac", _C_INT32_P),
        ("zone_has_cooling", _C_INT32_P),
        ("zone_max_heat_sup_t", _C_FLOAT_P),
        ("zone_min_cool_sup_t", _C_FLOAT_P),
        ("zone_heat_sp_hr", _C_FLOAT_P),
        ("zone_cool_sp_hr", _C_FLOAT_P),
        ("zone_gain_conv_hr", _C_FLOAT_P),
        ("zone_gain_rad_hr", _C_FLOAT_P),
        ("zone_vent_flow_hr", _C_FLOAT_P),
        ("zone_total_op_aa", _C_FLOAT_P),
        ("zone_floor_area_sw", _C_FLOAT_P),
        ("zone_floor_alpha_eff", _C_FLOAT_P),
        ("zone_total_eps_area", _C_FLOAT_P),
        ("zone_skin", _C_FLOAT_P),
        ("surf_class", _C_INT32_P),
        ("surf_boundary", _C_INT32_P),
        ("surf_partner_idx", _C_INT32_P),
        ("surf_area", _C_FLOAT_P),
        ("surf_tilt_deg", _C_FLOAT_P),
        ("surf_cos_tilt", _C_FLOAT_P),
        ("surf_sin_tilt", _C_FLOAT_P),
        ("surf_azimuth_deg", _C_FLOAT_P),
        ("surf_nx", _C_FLOAT_P),
        ("surf_ny", _C_FLOAT_P),
        ("surf_nz", _C_FLOAT_P),
        ("surf_centroid_z", _C_FLOAT_P),
        ("surf_height", _C_FLOAT_P),
        ("surf_roughness_mult", _C_FLOAT_P),
        ("surf_sun_exposed", _C_INT32_P),
        ("surf_wind_exposed", _C_INT32_P),
        ("surf_solar_abs_out", _C_FLOAT_P),
        ("surf_solar_abs_in", _C_FLOAT_P),
        ("surf_eps_in", _C_FLOAT_P),
        ("surf_eps_out", _C_FLOAT_P),
        ("surf_vf_ground", _C_FLOAT_P),
        ("surf_vf_sky", _C_FLOAT_P),
        ("surf_vf_sky_ir", _C_FLOAT_P),
        ("surf_vf_ground_ir", _C_FLOAT_P),
        ("surf_air_sky_split", _C_FLOAT_P),
        ("surf_osc_c_const", _C_FLOAT_P),
        ("surf_osc_t_const", _C_FLOAT_P),
        ("surf_osc_c_out", _C_FLOAT_P),
        ("surf_osc_c_zone", _C_FLOAT_P),
        ("surf_scon", _C_FLOAT_P),
        ("surf_t_norm", _C_FLOAT_P),
        ("surf_a_norm", _C_FLOAT_P),
        ("surf_tau_diff", _C_FLOAT_P),
        ("surf_abs_diff", _C_FLOAT_P),
        ("surf_win_curve", _C_FLOAT_P),
        ("surf_n_modes", _C_INT32_P),
        ("surf_ctf_out0", _C_FLOAT_P),
        ("surf_ctf_cross0", _C_FLOAT_P),
        ("surf_ctf_in0", _C_FLOAT_P),
        ("surf_lag_oo", _C_FLOAT_P),
        ("surf_lag_oi", _C_FLOAT_P),
        ("surf_lag_io", _C_FLOAT_P),
        ("surf_lag_ii", _C_FLOAT_P),
        ("surf_m_decay", _C_FLOAT_P),
        ("surf_m_gno", _C_FLOAT_P),
        ("surf_m_gni", _C_FLOAT_P),
        ("surf_m_goo", _C_FLOAT_P),
        ("surf_m_goi", _C_FLOAT_P),
        ("surf_m_co", _C_FLOAT_P),
        ("surf_m_ci", _C_FLOAT_P),
        ("surf_m_so", _C_FLOAT_P),
        ("surf_m_si", _C_FLOAT_P),
        ("script_f_sigma", _C_FLOAT_P),
        ("surf_dif_sky_shdg", _C_FLOAT_P),
        ("surf_dif_hor_shdg", _C_FLOAT_P),
        ("surf_sunlit_u8", _C_UINT8_P),
        ("wu_w", _FLOAT_PTR_ARRAY_15),
        ("run_w", _FLOAT_PTR_ARRAY_15),
        ("hourly_heating_j", _C_FLOAT_P),
        ("hourly_cooling_j", _C_FLOAT_P),
        ("zone_annual_kwh", _C_FLOAT_P),
        ("zone_annual_cool_kwh", _C_FLOAT_P),
        ("zone_temp_rec", _C_FLOAT_P),
        ("warmup_days_out", _C_INT32_P),
        ("has_sys", ctypes.c_int32),
        ("zone_sys", _C_FLOAT_P),
        ("zone_sys_out", _C_FLOAT_P),
        ("has_water", ctypes.c_int32),
        ("zone_water", _C_FLOAT_P),
        ("has_water_fix", ctypes.c_int32),
        ("zone_water_fix_offset", _C_INT32_P),
        ("zone_water_fix", _C_FLOAT_P),
        ("has_mult", ctypes.c_int32),
        ("zone_mult", _C_FLOAT_P),
        ("has_case", ctypes.c_int32),
        ("zone_case_offset", _C_INT32_P),
        ("zone_case_par", _C_FLOAT_P),
        ("zone_case_hr", _C_FLOAT_P),
        ("zone_case_rh", _C_FLOAT_P),
        ("unconverged_steps", _C_INT32_P),
    ]


_LOADED_LIBS: dict[str, ctypes.CDLL] = {}


def _find_cpp_compiler() -> str:
    """Return an available C++17 compiler executable path."""
    for candidate in ("clang++", "g++"):
        resolved = shutil.which(candidate)
        if resolved is not None:
            return resolved
    raise RuntimeError(
        "No C++ compiler found on PATH (tried clang++, g++) for general_host backend"
    )


def _load_host_library() -> ctypes.CDLL:
    """Compile on demand and cache the native C++17 shared library."""
    header_src = _HEADER_PATH.read_text(encoding="utf-8")
    for name in ("us_single_zone.h", "us_vav.h", "us_other.h"):
        header_src = header_src.replace(
            f'#include "{name}"', (_KERNEL_DIR / name).read_text(encoding="utf-8")
        )
    full_src = _HOST_WRAPPER_SRC.replace('#include "general_common.h"', header_src)
    digest = hashlib.sha256(full_src.encode("utf-8")).hexdigest()[:16]
    if digest in _LOADED_LIBS:
        return _LOADED_LIBS[digest]

    ext = ".dylib" if platform.system() == "Darwin" else ".so"
    cache_dir = Path.home() / ".cache" / "openubem" / "gpusim_host"
    cache_dir.mkdir(parents=True, exist_ok=True)
    lib_path = cache_dir / f"libgeneral_host_{digest}{ext}"
    if not lib_path.is_file():
        src_path = cache_dir / f"general_host_{digest}.cpp"
        tmp_lib = cache_dir / f"libgeneral_host_{digest}.{os.getpid()}{ext}"
        src_path.write_text(full_src, encoding="utf-8")
        compiler = _find_cpp_compiler()
        cmd = [
            compiler,
            "-O3",
            "-std=c++17",
            "-shared",
            "-fPIC",
            str(src_path),
            "-o",
            str(tmp_lib),
        ]
        if platform.system() != "Darwin":
            cmd.append("-pthread")
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to compile general_host backend ({compiler}):\n"
                f"{proc.stderr}\n{proc.stdout}"
            )
        os.replace(tmp_lib, lib_path)

    lib = ctypes.CDLL(str(lib_path))
    lib.gen_run_host_batch.argtypes = [ctypes.POINTER(_HostBatchArgs)]
    lib.gen_run_host_batch.restype = ctypes.c_int
    _LOADED_LIBS[digest] = lib
    return lib


def _pack_site_weather_host(
    sites: list[WeatherSeries],
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """Pack per-site run and warm-up weather arrays matching CUDA kernel layout."""

    def _stack(prefix: str, attr: str) -> np.ndarray:
        full_attr = f"{prefix}{attr}"
        n = len(getattr(sites[0], f"{prefix}dry_bulb"))
        rows: list[np.ndarray] = []
        for site in sites:
            val = getattr(site, full_attr)
            if val is None:
                rows.append(np.zeros(n, dtype=np.float32))
            else:
                rows.append(np.asarray(val, dtype=np.float32))
        return np.ascontiguousarray(np.stack(rows, axis=0), dtype=np.float32)

    run_w = [_stack("", attr) for attr in _WEATHER_ATTRS]
    wu_w = [_stack("warmup_", attr) for attr in _WEATHER_ATTRS]
    return run_w, wu_w


def _as_c_int32(arr: np.ndarray) -> tuple[np.ndarray, _C_INT32_P]:
    c_arr = np.ascontiguousarray(arr, dtype=np.int32)
    return c_arr, c_arr.ctypes.data_as(_C_INT32_P)


def _as_c_float(arr: np.ndarray) -> tuple[np.ndarray, _C_FLOAT_P]:
    c_arr = np.ascontiguousarray(arr, dtype=np.float32)
    return c_arr, c_arr.ctypes.data_as(_C_FLOAT_P)


def _as_c_uint8(arr: np.ndarray) -> tuple[np.ndarray, _C_UINT8_P]:
    c_arr = np.ascontiguousarray(arr, dtype=np.uint8)
    return c_arr, c_arr.ctypes.data_as(_C_UINT8_P)


def run_general_host(
    batch: GeneralBatch,
    site_weathers: list[WeatherSeries],
    *,
    record_zone_temp: bool = False,
    max_workers: int | None = None,
) -> GeneralSimResult:
    """Execute a ``GeneralBatch`` on multi-threaded native C++17 host CPU.

    Args:
        batch: Flat-CSR ``GeneralBatch`` compiled by ``general_model``.
        site_weathers: Deduplicated per-site ``WeatherSeries`` list indexed by
            ``batch.site_idx``.
        record_zone_temp: If True, record zone mean air temperatures ``[Z, T]``.
        max_workers: Optional host worker thread count; defaults to CPU count.

    Returns:
        ``GeneralSimResult`` with hourly/annual heating and cooling outputs.
    """
    check_weather_steps(batch, site_weathers)
    if needs_sizing(batch):
        pre = run_general_host(
            sizing_batch(batch), site_weathers, max_workers=max_workers
        )
        batch = size_zone_systems(batch, pre.zone_peak_flow_m3_s)

    lib = _load_host_library()
    b_size = int(batch.batch_size)
    z_tot = int(batch.n_zones_total)
    s_tot = int(batch.n_surfs_total)
    sph = int(batch.steps_per_hour)
    steps_per_day = 24 * sph
    n_run_steps = int(len(site_weathers[0].dry_bulb))

    run_w, wu_w = _pack_site_weather_host(site_weathers)

    hr_heat_j = np.zeros((b_size, 8760), dtype=np.float32)
    hr_cool_j = np.zeros((b_size, 8760), dtype=np.float32)
    z_heat_kwh = np.zeros(z_tot, dtype=np.float32)
    z_cool_kwh = np.zeros(z_tot, dtype=np.float32)
    z_temp = (
        np.zeros((z_tot, n_run_steps), dtype=np.float32)
        if record_zone_temp
        else np.zeros(1, dtype=np.float32)
    )
    wu_days = np.zeros(b_size, dtype=np.int32)

    has_sys = batch.zone_sys is not None
    zone_hour = zone_hour_inputs(batch)
    has_water = zone_hour is not None
    has_water_fix = (
        batch.zone_water_fix is not None and batch.zone_water_fix_offset is not None
    )
    has_mult = batch.zone_multiplier is not None
    unconv = np.zeros(b_size, dtype=np.int32)
    has_case = batch.zone_case_offset is not None
    case_rh = (
        np.zeros((batch.zone_case_par.shape[0], 8760), dtype=np.float32)
        if has_case
        else np.zeros(1, dtype=np.float32)
    )
    sys_out = (
        np.zeros((z_tot, SYS_OUT_STRIDE), dtype=np.float32)
        if has_sys
        else np.zeros(1, dtype=np.float32)
    )

    keepalive: list[np.ndarray] = [*run_w, *wu_w]

    def _i32(arr: np.ndarray) -> _C_INT32_P:
        buf, ptr = _as_c_int32(arr)
        keepalive.append(buf)
        return ptr

    def _f32(arr: np.ndarray) -> _C_FLOAT_P:
        buf, ptr = _as_c_float(arr)
        keepalive.append(buf)
        return ptr

    sunlit_buf, sunlit_ptr = _as_c_uint8(batch.surf_sunlit_u8)
    keepalive.append(sunlit_buf)

    wu_ptrs = _FLOAT_PTR_ARRAY_15(
        *[arr.ctypes.data_as(_C_FLOAT_P) for arr in wu_w]
    )
    run_ptrs = _FLOAT_PTR_ARRAY_15(
        *[arr.ctypes.data_as(_C_FLOAT_P) for arr in run_w]
    )

    eff_workers = int(max_workers) if max_workers is not None else int(os.cpu_count() or 1)
    args = _HostBatchArgs(
        B=b_size,
        Z=z_tot,
        S=s_tot,
        sph=sph,
        steps_per_day=steps_per_day,
        n_run_steps=n_run_steps,
        has_shading=int(batch.has_shading),
        record_zone_temp=1 if record_zone_temp else 0,
        max_workers=max(1, eff_workers),
        site_idx=_i32(batch.site_idx),
        terrain_idx=_i32(batch.terrain_idx),
        zone_offset=_i32(batch.zone_offset),
        surf_offset=_i32(batch.surf_offset),
        site_ground_temp=_f32(batch.site_ground_temp),
        warmup_min_days=_i32(batch.warmup_min_days),
        warmup_max_days=_i32(batch.warmup_max_days),
        loads_conv_tol=_f32(batch.loads_conv_tol),
        temp_conv_tol=_f32(batch.temp_conv_tol),
        h_conv_min=_f32(batch.h_conv_min),
        zone_surf_offset=_i32(batch.zone_surf_offset),
        zone_sf_offset=_i32(batch.zone_sf_offset),
        zone_volume=_f32(batch.zone_volume),
        zone_centroid_z=_f32(batch.zone_centroid_z),
        zone_has_hvac=_i32(batch.zone_has_hvac),
        zone_has_cooling=_i32(batch.zone_has_cooling),
        zone_max_heat_sup_t=_f32(batch.zone_max_heat_supply_t),
        zone_min_cool_sup_t=_f32(batch.zone_min_cool_supply_t),
        zone_heat_sp_hr=_f32(batch.zone_heat_sp_hr),
        zone_cool_sp_hr=_f32(batch.zone_cool_sp_hr),
        zone_gain_conv_hr=_f32(batch.zone_gain_conv_hr),
        zone_gain_rad_hr=_f32(batch.zone_gain_rad_hr),
        zone_vent_flow_hr=_f32(batch.zone_vent_flow_hr),
        zone_total_op_aa=_f32(batch.zone_total_op_aa),
        zone_floor_area_sw=_f32(batch.zone_floor_area_sw),
        zone_floor_alpha_eff=_f32(batch.zone_floor_alpha_eff),
        zone_total_eps_area=_f32(batch.zone_total_eps_area),
        zone_skin=_f32(batch.zone_skin),
        surf_class=_i32(batch.surf_class),
        surf_boundary=_i32(batch.surf_boundary),
        surf_partner_idx=_i32(batch.surf_partner_idx),
        surf_area=_f32(batch.surf_area),
        surf_tilt_deg=_f32(batch.surf_tilt_deg),
        surf_cos_tilt=_f32(batch.surf_cos_tilt),
        surf_sin_tilt=_f32(batch.surf_sin_tilt),
        surf_azimuth_deg=_f32(batch.surf_azimuth_deg),
        surf_nx=_f32(batch.surf_nx),
        surf_ny=_f32(batch.surf_ny),
        surf_nz=_f32(batch.surf_nz),
        surf_centroid_z=_f32(batch.surf_centroid_z),
        surf_height=_f32(batch.surf_height),
        surf_roughness_mult=_f32(batch.surf_roughness_mult),
        surf_sun_exposed=_i32(batch.surf_sun_exposed),
        surf_wind_exposed=_i32(batch.surf_wind_exposed),
        surf_solar_abs_out=_f32(batch.surf_solar_abs_out),
        surf_solar_abs_in=_f32(batch.surf_solar_abs_in),
        surf_eps_in=_f32(batch.surf_eps_in),
        surf_eps_out=_f32(batch.surf_eps_out),
        surf_vf_ground=_f32(batch.surf_vf_ground),
        surf_vf_sky=_f32(batch.surf_vf_sky),
        surf_vf_sky_ir=_f32(batch.surf_vf_sky_ir),
        surf_vf_ground_ir=_f32(batch.surf_vf_ground_ir),
        surf_air_sky_split=_f32(batch.surf_air_sky_split),
        surf_osc_c_const=_f32(batch.surf_osc_c_const),
        surf_osc_t_const=_f32(batch.surf_osc_t_const),
        surf_osc_c_out=_f32(batch.surf_osc_c_out),
        surf_osc_c_zone=_f32(batch.surf_osc_c_zone),
        surf_scon=_f32(batch.surf_scon),
        surf_t_norm=_f32(batch.surf_t_norm),
        surf_a_norm=_f32(batch.surf_a_norm),
        surf_tau_diff=_f32(batch.surf_tau_diff),
        surf_abs_diff=_f32(batch.surf_abs_diff),
        surf_win_curve=_f32(batch.surf_win_curve),
        surf_n_modes=_i32(batch.surf_n_modes),
        surf_ctf_out0=_f32(batch.surf_ctf_out0),
        surf_ctf_cross0=_f32(batch.surf_ctf_cross0),
        surf_ctf_in0=_f32(batch.surf_ctf_in0),
        surf_lag_oo=_f32(batch.surf_lag_oo),
        surf_lag_oi=_f32(batch.surf_lag_oi),
        surf_lag_io=_f32(batch.surf_lag_io),
        surf_lag_ii=_f32(batch.surf_lag_ii),
        surf_m_decay=_f32(batch.surf_m_decay),
        surf_m_gno=_f32(batch.surf_m_gno),
        surf_m_gni=_f32(batch.surf_m_gni),
        surf_m_goo=_f32(batch.surf_m_goo),
        surf_m_goi=_f32(batch.surf_m_goi),
        surf_m_co=_f32(batch.surf_m_co),
        surf_m_ci=_f32(batch.surf_m_ci),
        surf_m_so=_f32(batch.surf_m_so),
        surf_m_si=_f32(batch.surf_m_si),
        script_f_sigma=_f32(batch.script_f_sigma),
        surf_dif_sky_shdg=_f32(batch.surf_dif_sky_shdg),
        surf_dif_hor_shdg=_f32(batch.surf_dif_hor_shdg),
        surf_sunlit_u8=sunlit_ptr,
        wu_w=wu_ptrs,
        run_w=run_ptrs,
        hourly_heating_j=hr_heat_j.ctypes.data_as(_C_FLOAT_P),
        hourly_cooling_j=hr_cool_j.ctypes.data_as(_C_FLOAT_P),
        zone_annual_kwh=z_heat_kwh.ctypes.data_as(_C_FLOAT_P),
        zone_annual_cool_kwh=z_cool_kwh.ctypes.data_as(_C_FLOAT_P),
        zone_temp_rec=z_temp.ctypes.data_as(_C_FLOAT_P),
        warmup_days_out=wu_days.ctypes.data_as(_C_INT32_P),
        has_sys=1 if has_sys else 0,
        zone_sys=_f32(batch.zone_sys if has_sys else np.zeros(1, dtype=np.float32)),
        zone_sys_out=sys_out.ctypes.data_as(_C_FLOAT_P),
        has_water=1 if has_water else 0,
        zone_water=_f32(zone_hour if has_water else np.zeros(1, dtype=np.float32)),
        has_water_fix=1 if has_water_fix else 0,
        zone_water_fix_offset=_i32(
            batch.zone_water_fix_offset if has_water_fix else np.zeros(1, dtype=np.int32)
        ),
        zone_water_fix=_f32(
            batch.zone_water_fix if has_water_fix else np.zeros(1, dtype=np.float32)
        ),
        has_mult=1 if has_mult else 0,
        zone_mult=_f32(
            batch.zone_multiplier if has_mult else np.zeros(1, dtype=np.float32)
        ),
        unconverged_steps=unconv.ctypes.data_as(_C_INT32_P),
        has_case=1 if has_case else 0,
        zone_case_offset=_i32(
            batch.zone_case_offset if has_case else np.zeros(1, dtype=np.int32)
        ),
        zone_case_par=_f32(
            batch.zone_case_par if has_case else np.zeros(1, dtype=np.float32)
        ),
        zone_case_hr=_f32(
            batch.zone_case_hr if has_case else np.zeros(1, dtype=np.float32)
        ),
        zone_case_rh=case_rh.ctypes.data_as(_C_FLOAT_P),
    )

    t0 = time.perf_counter()
    rc = lib.gen_run_host_batch(ctypes.byref(args))
    elapsed_s = time.perf_counter() - t0
    if rc != 0:
        raise RuntimeError(f"gen_run_host_batch exited with code {rc}")

    hr_heat_f64 = hr_heat_j.astype(np.float64)
    hr_cool_f64 = hr_cool_j.astype(np.float64)
    z_heat_f64 = z_heat_kwh.astype(np.float64)
    z_cool_f64 = z_cool_kwh.astype(np.float64)
    coil = coil_outputs(
        batch, sys_out if has_sys else None, hr_heat_f64, hr_cool_f64, z_heat_f64, z_cool_f64
    )
    return GeneralSimResult(
        **coil,
        building_ids=list(batch.building_ids),
        rungs=list(batch.rungs),
        hourly_heating_j=hr_heat_f64,
        annual_heating_kwh=np.sum(hr_heat_f64, axis=1, dtype=np.float64) / 3.6e6,
        zone_names=list(batch.zone_names),
        zone_annual_kwh=z_heat_kwh.astype(np.float64),
        warmup_days=wu_days.copy(),
        zone_mean_air_temp_c=z_temp if record_zone_temp else None,
        gpu_s=elapsed_s,
        max_launch_s=elapsed_s,
        hourly_cooling_j=hr_cool_f64,
        annual_cooling_kwh=np.sum(hr_cool_f64, axis=1, dtype=np.float64) / 3.6e6,
        zone_annual_cool_kwh=z_cool_kwh.astype(np.float64),
        unconverged_steps=unconv.copy(),
        zone_case_rh_pct=zone_case_rh(batch, case_rh if has_case else None),
    )
