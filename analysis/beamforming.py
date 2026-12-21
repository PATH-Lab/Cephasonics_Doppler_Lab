"""Offline single- and multi-angle plane-wave delay-and-sum beamforming and SVD clutter filtering."""

from __future__ import annotations

import numpy as np


def analytic_signal(data, axis=-2):
    """Hilbert analytic signal implemented with NumPy FFT only."""
    n = data.shape[axis]
    spectrum = np.fft.fft(data, axis=axis)
    multiplier = np.zeros(n, dtype=np.float32)
    if n % 2 == 0:
        multiplier[0] = multiplier[n // 2] = 1
        multiplier[1 : n // 2] = 2
    else:
        multiplier[0] = 1
        multiplier[1 : (n + 1) // 2] = 2
    shape = [1] * data.ndim
    shape[axis] = n
    return np.fft.ifft(spectrum * multiplier.reshape(shape), axis=axis)


def beamform_plane_wave(rf, parameters, grid_config, remove_common_mode: bool = True):
    """Coherently beamform single- or multi-angle plane-wave RF data into (nz, nx, frames).

    Parameters
    ----------
    rf : ndarray
        Shape ``(frames, samples, channels)`` for single-angle data or
        ``(frames, n_angles, samples, channels)`` for multi-angle compounding.
    parameters : dict
        Acquisition metadata including ``sample_rate_hz``, ``speed``,
        ``start_depth``, ``end_depth``, ``element_pitch_m``, and ``angles_deg``
        (or scalar ``angle``).
    grid_config : dict
        Lateral/axial reconstruction grid (``x_min_m``, ``x_max_m``, ``nx``, ``nz``).
    remove_common_mode : bool
        If True, subtract the per-depth median across channels before analytic
        conversion to suppress horizontal AFE/ringdown pickup that otherwise
        creates a bright vertical band across the probe aperture.
    """
    if rf.ndim == 3:
        rf4 = rf[:, None, :, :].astype(np.float32)
    elif rf.ndim == 4:
        rf4 = rf.astype(np.float32)
    else:
        raise ValueError(f"Expected 3-D or 4-D RF array, got shape {rf.shape}")

    frames, n_angles, samples, channels = rf4.shape
    angles_cfg = parameters.get("angles_deg")
    if angles_cfg is not None and len(angles_cfg) == n_angles:
        angles_deg = [float(a) for a in angles_cfg]
    elif n_angles == 1:
        angles_deg = [float(parameters.get("angle", 0.0))]
    else:
        raise ValueError(
            f"RF has {n_angles} angles per frame, but parameters['angles_deg'] is {angles_cfg}"
        )

    if remove_common_mode:
        rf4 = rf4 - np.median(rf4, axis=-1, keepdims=True)

    fs = float(parameters["sample_rate_hz"])
    c = float(parameters["speed"])
    start_depth = float(parameters["start_depth"])
    end_depth = float(parameters["end_depth"])
    pitch = float(parameters["element_pitch_m"])

    nx = int(grid_config["nx"])
    nz = int(grid_config["nz"])
    x = np.linspace(float(grid_config["x_min_m"]), float(grid_config["x_max_m"]), nx)
    z = np.linspace(start_depth, end_depth, nz)
    xx, zz = np.meshgrid(x, z)
    pixels = xx.size
    x_flat = xx.ravel()
    z_flat = zz.ravel()
    element_x = (np.arange(channels) - (channels - 1) / 2) * pitch
    half_aperture = 0.5 * (channels - 1) * pitch

    analytic = analytic_signal(rf4, axis=2).astype(np.complex64)
    output = np.zeros((frames, pixels), dtype=np.complex64)
    acquisition_t0 = 2 * start_depth / c

    # Precompute element-to-pixel receive times once across all steering angles.
    rx_times = [np.sqrt((x_flat - xe) ** 2 + z_flat**2) / c for xe in element_x]

    for angle_idx, angle_deg in enumerate(angles_deg):
        angle = np.deg2rad(angle_deg)
        # Matches plane_wave_capture.cpp where delays[e] = (x_e * sin(theta) + half_aperture * |sin(theta)|) / c.
        tx_offset = half_aperture * abs(np.sin(angle)) / c
        tx_time = (z_flat * np.cos(angle) + x_flat * np.sin(angle)) / c + tx_offset
        angle_analytic = analytic[:, angle_idx, :, :]
        for channel, rx_time in enumerate(rx_times):
            index = (tx_time + rx_time - acquisition_t0) * fs
            valid = (index >= 0) & (index < samples - 1)
            i0 = np.floor(index[valid]).astype(np.int64)
            frac = (index[valid] - i0).astype(np.float32)
            signal = angle_analytic[:, :, channel]
            output[:, valid] += signal[:, i0] * (1 - frac) + signal[:, i0 + 1] * frac

    output /= channels * n_angles
    return output.T.reshape(nz, nx, frames), x, z


def svd_clutter_filter(iq_cube, remove_low_ranks=5, keep_through_rank=None):
    nz, nx, frames = iq_cube.shape
    matrix = iq_cube.reshape(nz * nx, frames)
    u, s, vh = np.linalg.svd(matrix, full_matrices=False)
    first = max(0, int(remove_low_ranks))
    last = len(s) if keep_through_rank is None else min(len(s), int(keep_through_rank))
    if first >= last:
        raise ValueError(f"Invalid SVD rank interval [{first}, {last})")
    filtered = (u[:, first:last] * s[first:last]) @ vh[first:last]
    filtered = filtered.reshape(nz, nx, frames)
    power = np.mean(np.abs(filtered) ** 2, axis=2)
    return filtered, power, s
