# Cephasonics Ultrasound Doppler Student Lab

Hardware acquisition and Python post-processing repository for the **Traditional Pulsed-Wave Doppler (PWD) vs. Plane-Wave SVD Functional Ultrasound (fUS)** student laboratory on the Cephasonics CICADA / CUSDK platform (`CPPA6427` 64-element phased-array probe).

## Repository Contents

- `PW_Doppler_Lab_Instructions.docx` — Complete student laboratory manual (background theory, pre-lab calculations, B-mode positioning, single-line PWD tuning & axial range gating, pulsatile pump variations, plane-wave channel capture, and home-analysis questions).
- `run_bmode.sh` — Launch `cQTuner` in B-mode for probe positioning, angle measurement, and channel depth measurement.
- `run_pwd.sh` — Launch `cQTuner` (`-s 0`) for single-line Stage-0 PWD acquisition and manual IQ dumping.
- `PWD_Configurations/`
  - `PWD_single_line_ungated.xml` — Full `0–100 mm` axial window (`repeatCnt = 256`) for real-time tuning of `prf`, `startBeamPosition`, and `endBeamPosition`.
  - `PWD_single_line_gated.xml` — Axially gated configuration (`startDepth`–`endDepth` narrowed around the flow channel) used for the gated baseline and modified pump-condition recordings.
- `run_plane_wave.sh` & `plane_wave_capture/` — Native C++ CUSDK Stage-1 channel-capture program (`plane_wave_capture.cpp`, `Makefile`) acquiring 200 5-angle compounded plane-wave frames (`-20, -10, 0, +10, +20` deg) at `500 Hz` (`2500 Hz` firing PRF, `60 Vpp`, `3` cycles, `40 dB` gain, `5–80 mm`).
- `pwi_parameters.json` — Shared plane-wave acquisition and reconstruction parameters loaded by the analysis notebook and acquisition verifier.
- `Initialization/` — One-time laboratory station setup, C++ build, and hardware/license preflight scripts (`initialize_station.sh`, `preflight_lab.sh`, `build_plane_wave.sh`, `INITIALIZATION.txt`).
- `PW_Doppler_Home_Analysis.ipynb` & `analysis/` — Guided Jupyter notebook and Python package (`cusdk_io.py`, `beamforming.py`, `analysis_config.json`, `verify_acquisition.py`, `test_synthetic.py`, `requirements.txt`) for offline PWD spectral/sonogram analysis, multi-angle plane-wave delay-and-sum beamforming, and SVD clutter filtering.

## One-Time Lab-Station Initialization (Instructor)

On the Linux laboratory computer connected to the Cephasonics CICADA (with CUSDK Server 2.6.4 installed at `/usr/local/cusdk`):

```bash
bash Initialization/initialize_station.sh --hardware
```

If CUSDK is installed in a nonstandard path, prefix with `CUSDK_ROOT=/path/to/cusdk`. See `Initialization/INITIALIZATION.txt` for details.

## Student Acquisition Workflow (In the Lab)

Set your group identifier before running the launchers:

```bash
export GROUP_ID=group00
```

1. **B-mode positioning:**
   ```bash
   bash run_bmode.sh
   ```
   Locate the flow channel, establish an acute beam-to-flow angle, lock the probe clamp, and record both the angle and the channel's axial depth range (`[startDepth, endDepth]`).

2. **Single-line PWD tuning, axial gating, and pump variations (`~1 min` each):**
   ```bash
   bash run_pwd.sh
   ```
   - **Run 1 (Ungated baseline — pump `60 RPM`, `50%/50%` systole/diastole):** Tune `prf`, `startBeamPosition`, and `endBeamPosition` (`= startBeamPosition + 1`) in `PWD_Configurations/PWD_single_line_ungated.xml` (search for `EDIT`), reload in `cQTuner` until a clean systolic waveform appears, record `~1 min`, and click **Dump** into a dedicated folder (e.g. `1_ungated_60rpm_50_50`).
   - **Run 2 (Axially gated baseline — pump `60 RPM`, `50%/50%`):** Copy your tuned `prf` and beam indices into `PWD_Configurations/PWD_single_line_gated.xml`, edit `startDepth` and `endDepth` (keeping `focalDepth` inside the interval) to bracket only the flow channel, load in `cQTuner`, record `~1 min`, and **Dump** (e.g. `2_gated_60rpm_50_50`).
   - **Run 3 (Shortened systole — pump `60 RPM`, `25%/75%` systole/diastole):** Keep the gated XML and probe untouched, switch the pump phase ratio to `25%/75%`, wait for flow to stabilize, record `~1 min`, and **Dump** (e.g. `3_gated_60rpm_25_75`).
   - **Run 4 (Higher stroke rate — pump `80 RPM`, `50%/50%`):** Keep the gated XML and probe untouched, return phase ratio to `50%/50%`, set stroke rate to `80 RPM`, wait to stabilize, record `~1 min`, and **Dump** (e.g. `4_gated_80rpm_50_50`). Return the pump to `60 RPM`, `50%/50%`.

3. **5-angle compounded plane-wave channel capture:**
   ```bash
   bash run_plane_wave.sh
   ```
   Verify all dumps before leaving the station:
   ```bash
   python3 analysis/verify_acquisition.py data/${GROUP_ID}/*
   ```

## Home Analysis

1. Open `PW_Doppler_Home_Analysis.ipynb` from the repository root (so `analysis/` and `pwi_parameters.json` are alongside the notebook).
2. Run the package-install cell once (`%pip install -r analysis/requirements.txt`).
3. In **Paths and analysis parameters**, set `GROUP_DIR` to your copied group data folder, enter your measured `BEAM_TO_FLOW_ANGLE_DEG`, optionally map timestamped folder names in `PWD_RUN_LABELS`, and run all cells from top to bottom. Figures and summary tables are saved in `<GROUP_DIR>/analysis_results/`.
