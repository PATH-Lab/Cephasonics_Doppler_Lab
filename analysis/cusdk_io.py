"""CUSDK dump readers with explicit checks for the two lab acquisition modes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np


def load_manifest(folder: Path) -> dict:
    path = folder / "acquisition_manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing acquisition manifest: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def natural_key(path: Path):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", path.name)]


def parse_info(path: Path) -> dict:
    result = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"\s*([^:=]+?)\s*[:=]\s*(.*?)\s*$", line)
        if match:
            result[match.group(1).strip().lower()] = match.group(2).strip()
    return result


def find_data_files(folder: Path, stage: int, mode_hint: str | None = None):
    files = sorted(folder.glob(f"STAGE{stage}_*.dat"), key=natural_key)
    if mode_hint:
        hinted = [p for p in files if mode_hint.lower() in p.name.lower()]
        if hinted:
            files = hinted
    return files


def _is_ascii_integer_table(path: Path) -> bool:
    """Recognize the text tables emitted by DataDumper's default mode."""
    with path.open("rb") as stream:
        prefix = stream.read(4096)
    allowed = frozenset(b" \t\r\n+-0123456789")
    return bool(prefix) and b"\n" in prefix and all(byte in allowed for byte in prefix)


def _load_channel_capture_file(path: Path, channels: int):
    if _is_ascii_integer_table(path):
        raw = np.loadtxt(path, dtype=np.int16)
        if raw.ndim != 2 or raw.shape[1] != channels:
            raise ValueError(
                f"{path.name}: ASCII channel table has shape {raw.shape}; "
                f"expected samples x {channels} channels"
            )
        return raw, "ascii"

    raw = np.fromfile(path, dtype="<i2")
    if raw.size % channels:
        raise ValueError(f"{path.name}: {raw.size} values are not divisible by {channels} channels")
    return raw.reshape(-1, channels), "binary_int16"


def cppa6427_channel_order(channels: int = 64) -> np.ndarray:
    """Column order that restores a continuous aperture for the lab CPPA6427 dumps.

    In the Stage-1 channel captures recorded with the lab probe (mapping 1), the
    first 16 data columns are stored in reverse element order. Reversing that
    block makes specular echoes continuous across columns 15/16 and roughly
    triples the peak-to-mean ratio of the beamformed image.
    """
    order = np.arange(channels)
    block = min(16, channels)
    order[:block] = order[:block][::-1]
    return order


def load_channel_capture(folder: Path, parameters: dict, channel_order=None):
    """Load Stage-1 channel-capture RF data (single-angle or K-angle compounded).

    Returns ``rf`` with shape ``(frames, samples, channels)`` when ``num_angles == 1``
    or ``(frames, num_angles, samples, channels)`` when ``num_angles > 1``.
    In CUSDK multi-beam CHCAP dumps, each Stage-1 file holds all ``num_angles``
    receives for one compounded frame stacked vertically (``num_angles *
    samples_per_channel`` rows x ``channels`` columns, separated by blank lines
    in ASCII mode), with ``NumBeams`` and ``SamplePerBeam`` recorded in ``.info``.
    """
    folder = Path(folder)
    files = find_data_files(folder, 1, "CHCAP")
    if not files:
        files = find_data_files(folder, 1)
    expected_frames = int(parameters["frames"])
    configured_angles = parameters.get("angles_deg")
    n_cfg_angles = len(configured_angles) if configured_angles else 1
    channels = int(parameters["elements"])

    if len(files) not in (expected_frames, expected_frames * n_cfg_angles):
        raise ValueError(
            f"Expected {expected_frames} (or {expected_frames * n_cfg_angles}) Stage-1 files, "
            f"found {len(files)} in {folder}"
        )

    frames = []
    row_count = None
    file_format = None
    info_beams = None
    info_spb = None
    for path in files:
        if info_beams is None:
            info_path = _matching_info(path)
            info = parse_info(info_path) if info_path else {}
            if "numbeams" in info:
                info_beams = int(info["numbeams"])
            spb_raw = info.get("sampleperbeam", info.get("samplesperbeam"))
            if spb_raw is not None:
                info_spb = int(spb_raw)
        frame, this_format = _load_channel_capture_file(path, channels)
        if file_format is None:
            file_format = this_format
        elif this_format != file_format:
            raise ValueError(
                f"{path.name}: mixed channel-capture formats; "
                f"expected {file_format}, found {this_format}"
            )
        rows = frame.shape[0]
        if row_count is None:
            row_count = rows
        if rows != row_count:
            raise ValueError(f"{path.name}: inconsistent row count {rows} != {row_count}")
        frames.append(frame)

    raw_stack = np.stack(frames)  # (n_files, row_count, channels)
    if len(files) == expected_frames * n_cfg_angles and n_cfg_angles > 1:
        num_angles = n_cfg_angles
        sample_count = row_count
        rf = raw_stack.reshape(expected_frames, num_angles, sample_count, channels)
    else:
        if info_beams is not None and info_beams > 1:
            if row_count % info_beams != 0:
                raise ValueError(
                    f"{folder}: {row_count} rows not divisible by NumBeams={info_beams}"
                )
            num_angles = info_beams
            sample_count = row_count // num_angles
        elif (
            info_beams is None
            and n_cfg_angles > 1
            and "sample_rate_hz" in parameters
            and "start_depth" in parameters
            and "end_depth" in parameters
            and "speed" in parameters
        ):
            approx_spb = (
                2.0
                * (float(parameters["end_depth"]) - float(parameters["start_depth"]))
                / float(parameters["speed"])
                * float(parameters["sample_rate_hz"])
            )
            if (
                row_count % n_cfg_angles == 0
                and abs(row_count / n_cfg_angles - approx_spb) < 32
            ):
                num_angles = n_cfg_angles
                sample_count = row_count // num_angles
            else:
                num_angles = 1
                sample_count = row_count
        else:
            num_angles = 1
            sample_count = row_count

        if info_spb is not None and info_spb != sample_count:
            raise ValueError(
                f"{folder}: decoded {sample_count} samples/beam != .info SamplePerBeam={info_spb}"
            )
        rf = (
            raw_stack.reshape(expected_frames, num_angles, sample_count, channels)
            if num_angles > 1
            else raw_stack
        )

    if channel_order is not None:
        channel_order = np.asarray(channel_order, dtype=int)
        if sorted(channel_order.tolist()) != list(range(channels)):
            raise ValueError("channel_order must be a permutation of the receive channels")
        rf = rf[..., channel_order]

    loaded_parameters = dict(parameters)
    loaded_parameters["data_file_format"] = file_format
    loaded_parameters["samples_per_channel"] = int(sample_count)
    loaded_parameters["num_angles"] = int(num_angles)
    if num_angles == 1:
        single_angle = (
            float(configured_angles[0])
            if configured_angles and len(configured_angles) == 1
            else float(parameters.get("angle", 0.0))
        )
        loaded_parameters["angles_deg"] = [single_angle]
        loaded_parameters["angle"] = single_angle
    else:
        if not configured_angles or len(configured_angles) != num_angles:
            raise ValueError(
                f"{folder}: dump contains {num_angles} angles per frame, "
                f"but pwi_parameters['angles_deg'] has {configured_angles}"
            )
        loaded_parameters["angles_deg"] = [float(a) for a in configured_angles]
    loaded_parameters["channel_order"] = (
        "as_recorded" if channel_order is None else [int(c) for c in channel_order]
    )
    return rf, loaded_parameters


def _pwd_candidates(folder: Path):
    files = find_data_files(folder, 0, "PWD")
    if files:
        return files
    candidates = find_data_files(folder, 0)
    result = []
    for path in candidates:
        info = parse_info(path.with_suffix(".info"))
        mode = info.get("mode", "")
        if mode in {"4", "PWD", "pwd"} or "pwd" in path.name.lower():
            result.append(path)
    return result or candidates


def load_pwd(folder: Path, fixed_parameters: dict | None = None):
    manifest_path = folder / "acquisition_manifest.json"
    if manifest_path.exists():
        manifest = load_manifest(folder)
        if fixed_parameters is not None:
            selected_condition = fixed_parameters.get("condition")
            saved_condition = manifest.get("condition")
            if selected_condition and saved_condition != selected_condition:
                raise ValueError(
                    f"{folder}: selected as {selected_condition}, but its manifest says {saved_condition}"
                )
    elif fixed_parameters is not None:
        manifest = dict(fixed_parameters)
        manifest["metadata_source"] = "fixed notebook condition selected by the student"
    else:
        raise FileNotFoundError(
            f"Missing acquisition manifest: {manifest_path}. "
            "For a manual cQTuner dump, supply the fixed condition parameters."
        )
    if manifest.get("method") != "traditional_pwd":
        raise ValueError(f"{folder} is not a traditional-PWD dataset")
    files = _pwd_candidates(folder)
    if not files:
        raise FileNotFoundError(f"No Stage-0 PWD .dat files found in {folder}")
    pulses = int(manifest["repeat_count"])
    lines = int(manifest["num_scan_lines"])
    packets = []
    ranges = None
    for path in files:
        raw = np.fromfile(path, dtype="<i4")
        if raw.size % 2:
            raise ValueError(f"{path.name}: IQ payload has an odd int32 count")
        iq = raw[0::2].astype(np.float32) + 1j * raw[1::2].astype(np.float32)
        denominator = lines * pulses
        if iq.size % denominator:
            raise ValueError(
                f"{path.name}: {iq.size} complex samples cannot be reshaped as "
                f"{lines} lines x {pulses} pulses. The instructor must verify the PWD layout."
            )
        this_ranges = iq.size // denominator
        if ranges is None:
            ranges = this_ranges
        if this_ranges != ranges:
            raise ValueError(f"{path.name}: inconsistent PWD range-sample count")
        packets.append(iq.reshape(lines, pulses, ranges))
    return np.stack(packets), manifest



# ---------------------------------------------------------------------------
# Manual cQTuner PWD dumps (RAW_<seq>_PWD_<sframe>_GS_00.dat + .info + input.xml)
# ---------------------------------------------------------------------------

def read_frames_inf(folder: Path) -> dict:
    """Parse frames.inf ("BMode,PWD,\\n15.18,15.16,") into {mode: frame rate in Hz}."""
    path = Path(folder) / "frames.inf"
    if not path.exists():
        return {}
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}
    names = [n.strip() for n in lines[0].split(",") if n.strip()]
    values = [v.strip() for v in lines[1].split(",") if v.strip()]
    result = {}
    for name, value in zip(names, values):
        try:
            result[name] = float(value)
        except ValueError:
            pass
    return result


def _xml_number(node, path, default=None, kind=float):
    if node is None:
        return default
    found = node.find(path)
    if found is None or found.text is None:
        return default
    try:
        return kind(float(found.text.strip()))
    except ValueError:
        return default


def parse_pwd_xml(path: Path) -> dict:
    """Read the PWD and reference B-mode settings from a cQTuner input.xml."""
    import xml.etree.ElementTree as ET

    root = ET.parse(path).getroot()
    bmode_frame = pwd_frame = None
    for frame in root.iter("FrameDef"):
        mode = (frame.findtext("PARAMETERS/mode") or "").strip().upper()
        if mode == "BMODE" and bmode_frame is None:
            bmode_frame = frame
        elif mode == "PWD" and pwd_frame is None:
            pwd_frame = frame
    if pwd_frame is None:
        raise ValueError(f"{path}: no PWD FrameDef found")

    ref = pwd_frame.find(".//REFPARAMETERS")
    start_beam = _xml_number(ref, "startBeamPosition", kind=int)
    end_beam = _xml_number(ref, "endBeamPosition", kind=int)
    result = {
        "start_beam": start_beam,
        "end_beam": end_beam,
        "num_scan_lines": None if start_beam is None or end_beam is None else end_beam - start_beam,
        "prf_hz": _xml_number(pwd_frame, ".//SetPRF/prf"),
        "repeat_count": _xml_number(pwd_frame, ".//SetPRF/repeatCnt", kind=int),
        "range_decimation": _xml_number(pwd_frame, ".//SetRangeGateDecimation", kind=int),
    }
    pwd_demod = [float(e.text) for e in pwd_frame.iter("freq") if e.text]
    if bmode_frame is not None:
        sub = bmode_frame.find(".//SubFrameDef/PARAMETERS")
        result.update({
            "tx_frequency_hz": _xml_number(sub, "txFreq"),
            "num_cycles": _xml_number(sub, "numCycles", kind=int),
            "bmode_start_depth_m": _xml_number(sub, "startDepth"),
            "bmode_end_depth_m": _xml_number(sub, "endDepth"),
            "focal_depth_m": _xml_number(sub, "focalDepth"),
            "bmode_num_beams": _xml_number(sub, "numBeams", kind=int),
            "sector_angle_deg": _xml_number(sub, "angle"),
        })
    result["pwd_demod_frequency_hz"] = float(np.median(pwd_demod)) if pwd_demod else result.get("tx_frequency_hz")
    return result


def find_pwd_dump_files(folder: Path):
    folder = Path(folder)
    files = [p for p in folder.glob("RAW_*_PWD_*.dat")]
    if not files:
        files = list(folder.glob("STAGE0_*PWD*.dat")) or list(folder.glob("STAGE0_*.dat"))
    return sorted(files, key=natural_key)


def _matching_info(path: Path) -> Path | None:
    parts = path.stem.split("_")
    # RAW_000001_PWD_002307_GS_00 -> RAW_000001_PWD_002307_*.info
    for keep in (4, 2):
        prefix = "_".join(parts[:keep])
        candidates = sorted(path.parent.glob(f"{prefix}_*.info"))
        if candidates:
            return candidates[0]
    return None


def _read_byte_table(path: Path) -> np.ndarray:
    """Return dump bytes as a 2-D integer table (ASCII DataDumper) or 1-D uint8 (binary)."""
    if _is_ascii_integer_table(path):
        return np.atleast_2d(np.loadtxt(path, dtype=np.int64))
    return np.fromfile(path, dtype=np.uint8).astype(np.int64)


def _decode_iq_bytes(table: np.ndarray, bytes_per_sample: int) -> np.ndarray:
    """Decode little-endian I/Q byte groups (6 bytes = 24-bit I + 24-bit Q)."""
    flat = np.asarray(table, dtype=np.int64).reshape(-1)
    if flat.min() < 0 or flat.max() > 255:
        raise ValueError("PWD byte table contains values outside 0..255")
    if flat.size % bytes_per_sample:
        raise ValueError(f"{flat.size} bytes are not divisible by {bytes_per_sample} bytes per sample")
    groups = flat.reshape(-1, bytes_per_sample)
    width = bytes_per_sample // 2
    if width not in (2, 3, 4):
        raise ValueError(f"Unsupported PWD BytesPerSample={bytes_per_sample}")

    def signed(columns):
        value = np.zeros(columns.shape[0], dtype=np.int64)
        for k in range(width):
            value |= columns[:, k] << (8 * k)
        limit = 1 << (8 * width - 1)
        return np.where(value >= limit, value - (1 << (8 * width)), value)

    i_part = signed(groups[:, :width])
    q_part = signed(groups[:, width:])
    return i_part.astype(np.float64) + 1j * q_part.astype(np.float64)


def load_pwd_dump(folder: Path, fixed_parameters: dict | None = None):
    """Load a manual cQTuner PWD dump.

    Returns ``data`` with shape (ensembles, lines, pulses) and a manifest dict.
    Each RAW_*_PWD_*.dat file holds one hardware packet from the PWD range gate
    (``NumBeams`` columns x ``SamplePerBeam`` samples, 24-bit little-endian I
    followed by 24-bit Q, BytesPerSample 6). CUSDK emits fixed-length packets
    (typically ``SamplePerBeam = 128``):
      - ``repeat_count == SamplePerBeam``: one file per ensemble.
      - ``repeat_count < SamplePerBeam`` (e.g. 4x64 or 8x32): ``k =
        SamplePerBeam // repeat_count`` beams are packed contiguously into
        every k-th column (``k - 1, 2*k - 1, ...``).
      - ``repeat_count > SamplePerBeam`` (e.g. 1x256): each ensemble spans
        ``repeat_count // SamplePerBeam`` consecutive packet files.
    """
    folder = Path(folder)
    files = find_pwd_dump_files(folder)
    if not files:
        raise FileNotFoundError(f"No RAW_*_PWD_*.dat or STAGE0_*.dat files found in {folder}")

    manifest = dict(fixed_parameters or {})
    xml_path = folder / "input.xml"
    if xml_path.exists():
        xml = parse_pwd_xml(xml_path)
        manifest["xml"] = xml
        for key in ("prf_hz", "repeat_count", "num_scan_lines", "range_decimation"):
            if xml.get(key) is not None:
                if key in manifest and manifest[key] is not None and manifest[key] != xml[key]:
                    manifest.setdefault("warnings", []).append(
                        f"{key}: notebook condition says {manifest[key]}, input.xml says {xml[key]} (using XML)"
                    )
                manifest[key] = xml[key]
        manifest["start_beam"] = xml.get("start_beam")
        manifest["end_beam"] = xml.get("end_beam")
        manifest["tx_frequency_hz"] = xml.get("tx_frequency_hz")
        manifest["demod_frequency_hz"] = xml.get("pwd_demod_frequency_hz")
    manifest.setdefault("method", "traditional_pwd")

    expected_lines = int(manifest.get("num_scan_lines") or 0)
    expected_pulses = int(manifest.get("repeat_count") or 0)

    packets = []
    shape = None
    for path in files:
        info_path = _matching_info(path)
        info = parse_info(info_path) if info_path else {}
        bps = int(info.get("bytespersample", 6))
        dump_lines = int(info.get("numbeams", expected_lines or 1))
        sample_per_beam = int(
            info.get("sampleperbeam", info.get("samplesperbeam", expected_pulses or 0))
        )
        table = _read_byte_table(path)
        iq = _decode_iq_bytes(table, bps)
        if sample_per_beam <= 0 and dump_lines > 0 and iq.size % dump_lines == 0:
            sample_per_beam = iq.size // dump_lines
        if iq.size != dump_lines * sample_per_beam:
            raise ValueError(
                f"{path.name}: {iq.size} complex samples, expected "
                f"{dump_lines} columns x {sample_per_beam} samples per packet"
            )
        if table.ndim == 2 and table.shape[1] == bps * dump_lines and dump_lines > 1:
            # One text row per sample with all columns side by side.
            packet = iq.reshape(sample_per_beam, dump_lines).T
        else:
            packet = iq.reshape(dump_lines, sample_per_beam)
        if shape is None:
            shape = packet.shape
        elif packet.shape != shape:
            raise ValueError(f"{path.name}: packet shape {packet.shape} differs from {shape}")
        packets.append(packet)

    raw = np.stack(packets)
    dump_lines, sample_per_beam = int(raw.shape[1]), int(raw.shape[2])
    lines = expected_lines or dump_lines
    pulses = expected_pulses or sample_per_beam
    packets_per_ensemble = 1

    if pulses == sample_per_beam and lines == dump_lines:
        data = raw
    elif (
        pulses < sample_per_beam
        and sample_per_beam % pulses == 0
        and lines % (sample_per_beam // pulses) == 0
    ):
        beams_per_col = sample_per_beam // pulses
        active_cols = list(range(beams_per_col - 1, dump_lines, beams_per_col))
        if len(active_cols) != lines // beams_per_col:
            raise ValueError(
                f"{folder.name}: packet shape ({dump_lines}, {sample_per_beam}) cannot unpack "
                f"into {lines} lines x {pulses} pulses"
            )
        data = raw[:, active_cols, :].reshape(raw.shape[0], lines, pulses)
    elif pulses > sample_per_beam and pulses % sample_per_beam == 0 and lines == dump_lines:
        packets_per_ensemble = pulses // sample_per_beam
        if packets_per_ensemble == 2 and raw.shape[0] >= 4 and sample_per_beam >= 2:
            even_jump = float(np.median(np.abs(raw[0::2, :, 1] - raw[0::2, :, 0])))
            odd_jump = float(np.median(np.abs(raw[1::2, :, 1] - raw[1::2, :, 0])))
            if odd_jump > 2.0 * even_jump:
                raw = raw[1:]
                manifest.setdefault("warnings", []).append(
                    "Dropped leading partial PWD packet so ensembles align with the first-pulse transient"
                )
        n_ensembles = raw.shape[0] // packets_per_ensemble
        if n_ensembles == 0:
            raise ValueError(
                f"{folder.name}: need at least {packets_per_ensemble} PWD packets for "
                f"{pulses} pulses, found {raw.shape[0]}"
            )
        trimmed = raw[: n_ensembles * packets_per_ensemble]
        data = (
            trimmed.reshape(n_ensembles, packets_per_ensemble, lines, sample_per_beam)
            .transpose(0, 2, 1, 3)
            .reshape(n_ensembles, lines, pulses)
        )
    else:
        raise ValueError(
            f"{folder.name}: packet shape ({dump_lines}, {sample_per_beam}) is incompatible with "
            f"expected {lines} lines x {pulses} pulses"
        )

    rates = read_frames_inf(folder)
    pwd_packet_rate = rates.get("PWD")
    manifest["pwd_packet_rate_hz"] = pwd_packet_rate
    manifest["packets_per_ensemble"] = int(packets_per_ensemble)
    manifest["ensemble_rate_hz"] = (
        pwd_packet_rate / packets_per_ensemble if pwd_packet_rate else None
    )
    manifest["bmode_frame_rate_hz"] = rates.get("BMode")

    manifest["ensembles"] = int(data.shape[0])
    manifest["dump_lines"] = int(data.shape[1])
    manifest["dump_pulses"] = int(data.shape[2])
    manifest["packet_columns"] = dump_lines
    manifest["packet_samples_per_beam"] = sample_per_beam
    manifest["sample_format"] = "24-bit little-endian I and Q per pulse (decoded from DataDumper byte table)"
    manifest["files"] = len(files)
    return data, manifest


def load_bmode_iq(folder: Path, index: int = 0):
    """Load one B-mode IQ frame saved alongside a PWD dump.

    Returns (iq, beam_angles_rad, ranges_m) with iq shaped (samples, beams).
    The DataDumper table has one row per range sample and I/Q column pairs per beam.
    """
    folder = Path(folder)
    files = sorted(folder.glob("RAW_*_BMode_*_IQ_*.dat"), key=natural_key)
    if not files:
        raise FileNotFoundError(f"No B-mode IQ files in {folder}")
    path = files[min(index, len(files) - 1)]
    table = np.loadtxt(path) if _is_ascii_integer_table(path) else None
    if table is None:
        raise ValueError(f"{path.name}: only ASCII B-mode IQ dumps are supported")
    iq = table[:, 0::2] + 1j * table[:, 1::2]
    info_path = _matching_info(path)
    info = parse_info(info_path) if info_path else {}
    angles = None
    if "beamangle" in info:
        try:
            angles = np.array([float(v) for v in info["beamangle"].split()])
        except ValueError:
            angles = None
    if angles is None or angles.size != iq.shape[1]:
        angles = np.linspace(-np.pi / 4, np.pi / 4, iq.shape[1])
    start, end = 0.0, 0.1
    xml_path = folder / "input.xml"
    if xml_path.exists():
        xml = parse_pwd_xml(xml_path)
        start = xml.get("bmode_start_depth_m") or start
        end = xml.get("bmode_end_depth_m") or end
    ranges = np.linspace(start, end, iq.shape[0])
    return iq, angles, ranges
