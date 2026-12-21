#!/usr/bin/env python3
"""Hardware-free tests of CUSDK single/multi-angle channel loading, compounding, and SVD."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from beamforming import beamform_plane_wave, svd_clutter_filter
from cusdk_io import load_channel_capture, load_pwd


def test_channel_capture_formats():
    expected = np.arange(-24, 24, dtype=np.int16).reshape(6, 8)
    parameters = {"frames": 2, "elements": 8}
    with TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        for label, writer, expected_format in (
            ("ascii", lambda path: np.savetxt(path, expected, fmt="%d"), "ascii"),
            ("binary", lambda path: expected.astype("<i2").tofile(path), "binary_int16"),
        ):
            folder = root / label
            folder.mkdir()
            for frame_number in (1, 2):
                writer(folder / f"STAGE1_{frame_number:06d}_CHCAP_000010_CC_00.dat")
            loaded, loaded_parameters = load_channel_capture(folder, parameters)
            assert loaded.shape == (2, 6, 8)
            assert np.array_equal(loaded[0], expected)
            assert loaded_parameters["data_file_format"] == expected_format
            assert loaded_parameters["samples_per_channel"] == 6
            assert loaded_parameters["num_angles"] == 1


def test_multi_angle_compounding():
    # Synthesize a point scatterer at (x0 = +8 mm, z0 = 40 mm) across 5 steered plane waves
    angles_deg = [-20.0, -10.0, 0.0, 10.0, 20.0]
    channels = 64
    pitch = 0.00025
    c = 1540.0
    fs = 10e6
    start_depth = 0.005
    end_depth = 0.060
    samples = int(round(2 * (end_depth - start_depth) / c * fs))
    f0 = 2.5e6
    element_x = (np.arange(channels) - (channels - 1) / 2) * pitch
    half_ap = 0.5 * (channels - 1) * pitch
    t0 = 2 * start_depth / c
    t_fast = t0 + np.arange(samples) / fs

    x_target, z_target = 0.008, 0.040
    rx_d = np.sqrt((x_target - element_x) ** 2 + z_target**2) / c
    rng = np.random.default_rng(42)
    rf_5 = np.zeros((3, len(angles_deg), samples, channels), dtype=np.int16)
    for k, a_deg in enumerate(angles_deg):
        th = np.deg2rad(a_deg)
        tx_d = (z_target * np.cos(th) + x_target * np.sin(th) + half_ap * abs(np.sin(th))) / c
        tau = t_fast[:, None] - (tx_d + rx_d[None, :])
        pulse = 600.0 * np.exp(-((tau * f0) ** 2) * 2.0) * np.cos(2 * np.pi * f0 * tau)
        # Add strong common-mode horizontal ringdown artifact (+300 counts across all channels)
        ring = 300.0 * np.sin(2 * np.pi * 1.8e6 * t_fast)[:, None]
        noise = rng.normal(0.0, 50.0, size=(3, samples, channels))
        rf_5[:, k] = np.round(pulse[None, :, :] + ring[None, :, :] + noise).astype(np.int16)

    params = {
        "frames": 3, "elements": channels, "angles_deg": angles_deg, "angle": 0.0,
        "sample_rate_hz": fs, "speed": c, "start_depth": start_depth, "end_depth": end_depth,
        "element_pitch_m": pitch,
    }
    with TemporaryDirectory() as td:
        folder = Path(td)
        for f_idx in range(3):
            dat_p = folder / f"STAGE1_{f_idx + 1:06d}_CHCAP_000010_CC_00.dat"
            inf_p = folder / f"STAGE1_{f_idx + 1:06d}_CHCAP_000010_INF_00.info"
            blocks = ["\n".join(" ".join(map(str, row)) for row in rf_5[f_idx, k]) for k in range(len(angles_deg))]
            dat_p.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
            inf_p.write_text(f"NumBeams:{len(angles_deg)}\nSamplePerBeam:{samples}\n", encoding="utf-8")

        loaded_rf, loaded_p = load_channel_capture(folder, params)
        assert loaded_rf.shape == (3, 5, samples, channels)
        assert loaded_p["num_angles"] == 5

        grid = {"x_min_m": -0.02, "x_max_m": 0.02, "nx": 81, "nz": 111}
        iq_5, x, z = beamform_plane_wave(loaded_rf, loaded_p, grid, remove_common_mode=True)
        iq_1, _, _ = beamform_plane_wave(loaded_rf[:, 2, :, :], {**loaded_p, "angles_deg": [0.0]}, grid, remove_common_mode=True)

        pwr_5 = np.mean(np.abs(iq_5) ** 2, axis=2)
        pwr_1 = np.mean(np.abs(iq_1) ** 2, axis=2)
        iz, ix = np.unravel_index(np.argmax(pwr_5), pwr_5.shape)
        assert abs(x[ix] - x_target) <= 0.001 and abs(z[iz] - z_target) <= 0.001, (x[ix], z[iz])
        contrast_5 = pwr_5[iz, ix] / np.median(pwr_5)
        contrast_1 = pwr_1[iz, ix] / np.median(pwr_1)
        assert contrast_5 > contrast_1 * 2.5, (contrast_5, contrast_1)
        print(f"PASS 5-angle compounding test: peak=({x[ix]*1e3:.1f}, {z[iz]*1e3:.1f}) mm, "
              f"peak/median contrast 5-angle={10*np.log10(contrast_5):.1f} dB vs 1-angle={10*np.log10(contrast_1):.1f} dB")


def test_manual_pwd_dump_without_manifest():
    parameters = {
        "method": "traditional_pwd",
        "condition": "single_line_long",
        "num_scan_lines": 1,
        "repeat_count": 4,
        "prf_hz": 3000,
    }
    expected = np.arange(24, dtype=np.float32).reshape(1, 4, 6)
    interleaved = np.empty(expected.size * 2, dtype="<i4")
    interleaved[0::2] = expected.ravel().astype(np.int32)
    interleaved[1::2] = -expected.ravel().astype(np.int32)
    with TemporaryDirectory() as temporary_directory:
        folder = Path(temporary_directory)
        interleaved.tofile(folder / "STAGE0_000001_PWD_00.dat")
        loaded, loaded_parameters = load_pwd(folder, parameters)
        assert loaded.shape == (1, 1, 4, 6)
        assert np.array_equal(loaded[0].real, expected)
        assert np.array_equal(loaded[0].imag, -expected)
        assert loaded_parameters["condition"] == "single_line_long"
        assert loaded_parameters["metadata_source"].startswith("fixed notebook")


def main():
    test_channel_capture_formats()
    test_multi_angle_compounding()
    test_manual_pwd_dump_without_manifest()
    rng = np.random.default_rng(7)
    nz, nx, nt = 32, 24, 80
    t = np.arange(nt)
    tissue_space = rng.normal(size=(nz, nx))
    tissue_time = np.exp(1j * 0.015 * t)
    cube = 20 * tissue_space[..., None] * tissue_time
    mask = np.zeros((nz, nx), bool)
    mask[10:15, 6:11] = True
    flow = np.exp(1j * 2 * np.pi * 0.13 * t)
    cube[mask] += 3 * flow
    cube += 0.2 * (rng.normal(size=cube.shape) + 1j * rng.normal(size=cube.shape))
    _, power, singular = svd_clutter_filter(cube, remove_low_ranks=1, keep_through_rank=30)
    ratio = power[mask].mean() / power[~mask].mean()
    assert singular[0] > singular[1] * 3, "synthetic tissue component is not dominant"
    assert ratio > 5, f"flow/background power ratio too small: {ratio:.2f}"
    print(f"PASS channel loaders and synthetic SVD test: flow/background={ratio:.1f}")


if __name__ == "__main__":
    main()
