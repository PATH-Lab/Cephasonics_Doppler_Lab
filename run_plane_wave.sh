#!/usr/bin/env bash
set -euo pipefail

LAB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CUSDK_ROOT="${CUSDK_ROOT:-/usr/local/cusdk}"
GROUP_ID="${GROUP_ID:-group00}"
readonly PWI_FRAMES=200
readonly PWI_PRF_HZ=500                     # compounded frame rate (firing PRF = 5 * 500 = 2500 Hz)
readonly PWI_TX_FREQ_HZ=2500000
readonly PWI_TX_CYCLES=3
readonly PWI_TX_ANGLES_DEG="-20,-10,0,10,20"
readonly PWI_START_DEPTH_M=0.005
readonly PWI_END_DEPTH_M=0.080
readonly PWI_DECIMATION=4
readonly PWI_VOLTAGE_VPP=60
readonly PWI_VGA_GAIN_DB=40
readonly SPEED_OF_SOUND_M_S=1540
readonly PROBE_MAPPING=1
DATA_ROOT="${DATA_ROOT:-data}"

if (( PWI_VOLTAGE_VPP > 60 )); then
    printf 'Blocked: PWI_VOLTAGE_VPP exceeds the lab hard limit of 60 Vpp.\n' >&2
    exit 2
fi

BIN="${LAB_DIR}/plane_wave_capture/plane_wave_capture"
SRC="${LAB_DIR}/plane_wave_capture/plane_wave_capture.cpp"
if [[ ! -x "${BIN}" || "${SRC}" -nt "${BIN}" ]]; then
    if [[ -f "${LAB_DIR}/Initialization/build_plane_wave.sh" ]] && command -v make >/dev/null 2>&1; then
        printf 'Building updated plane-wave capture binary...\n'
        CUSDK_ROOT="${CUSDK_ROOT}" bash "${LAB_DIR}/Initialization/build_plane_wave.sh"
    fi
fi
if [[ ! -x "${BIN}" ]]; then
    printf 'Plane-wave acquisition is not initialized: %s is missing or not executable.\n' "${BIN}" >&2
    printf 'Ask the instructor to follow Initialization/INITIALIZATION.txt.\n' >&2
    exit 1
fi
if [[ "${SRC}" -nt "${BIN}" ]]; then
    printf 'Plane-wave binary %s is older than %s; run Initialization/build_plane_wave.sh.\n' "${BIN}" "${SRC}" >&2
    exit 1
fi

pushd "${CUSDK_ROOT}" >/dev/null
set +u
# shellcheck disable=SC1091
source ./cusdk.bashrc
set -u
popd >/dev/null

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${LAB_DIR}/${DATA_ROOT}/${GROUP_ID}/${STAMP}_pwi"
mkdir -p "${OUT_DIR}"

printf 'Acquiring %s 5-angle compounded plane-wave frames (%s deg) at %s Hz into %s\n' \
    "${PWI_FRAMES}" "${PWI_TX_ANGLES_DEG}" "${PWI_PRF_HZ}" "${OUT_DIR}"
cd "${OUT_DIR}"
export CS_USB_FORCE="${CS_USB_FORCE:-1}"
"${BIN}" \
    --frames "${PWI_FRAMES}" --prf "${PWI_PRF_HZ}" \
    --tx-frequency "${PWI_TX_FREQ_HZ}" --cycles "${PWI_TX_CYCLES}" \
    --angles "${PWI_TX_ANGLES_DEG}" --start-depth "${PWI_START_DEPTH_M}" \
    --end-depth "${PWI_END_DEPTH_M}" --decimation "${PWI_DECIMATION}" \
    --voltage "${PWI_VOLTAGE_VPP}" --gain "${PWI_VGA_GAIN_DB}" \
    --speed "${SPEED_OF_SOUND_M_S}" --mapping "${PROBE_MAPPING}" 2>&1 | tee acquisition.log
printf 'Plane-wave acquisition complete: %s\n' "${OUT_DIR}"
