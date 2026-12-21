#!/usr/bin/env bash
set -euo pipefail

INIT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd -- "${INIT_DIR}/.." && pwd)"
CUSDK_ROOT="${CUSDK_ROOT:-/usr/local/cusdk}"

for command in bash make g++; do
    command -v "${command}" >/dev/null || { printf 'Missing command: %s\n' "${command}" >&2; exit 1; }
done
[[ -f "${CUSDK_ROOT}/cusdk.bashrc" ]] || { printf 'Missing CUSDK root: %s\n' "${CUSDK_ROOT}" >&2; exit 1; }
[[ -x "${CUSDK_ROOT}/bin/x86_64/cQTuner" ]] || { printf 'Missing cQTuner binary.\n' >&2; exit 1; }
[[ -f "${CUSDK_ROOT}/src/app_defs.mk" ]] || {
    printf 'Missing CUSDK Server source tree: %s/src/app_defs.mk\n' "${CUSDK_ROOT}" >&2
    exit 1
}
[[ -f "${CUSDK_ROOT}/inc/fal/cmn/firCoeffs.h" ]] || {
    printf 'Missing CUSDK FIR coefficients header: %s/inc/fal/cmn/firCoeffs.h\n' "${CUSDK_ROOT}" >&2
    exit 1
}

[[ -s "${LAB_DIR}/pwi_parameters.json" ]] || { printf 'Missing shared PWI parameters file.\n' >&2; exit 1; }
for xml in \
    "${LAB_DIR}/PWD_Configurations/PWD_single_line_ungated.xml" \
    "${LAB_DIR}/PWD_Configurations/PWD_single_line_gated.xml"; do
    [[ -s "${xml}" ]] || { printf 'Missing fixed PWD configuration: %s\n' "${xml}" >&2; exit 1; }
done
bash "${INIT_DIR}/build_plane_wave.sh"

if [[ "${1:-}" == "--hardware" ]]; then
    pushd "${CUSDK_ROOT}" >/dev/null
    # The vendor CUSDK 2.6.4 environment script reads optional variables such
    # as PYTHONPATH without first checking whether they are set.
    set +u
    # shellcheck disable=SC1091
    source ./cusdk.bashrc
    set -u
    popd >/dev/null
    export CS_USB_FORCE="${CS_USB_FORCE:-1}"
    "${LAB_DIR}/plane_wave_capture/plane_wave_capture" --preflight
    printf 'Hardware preflight passed. Power-cycle the CICADA before starting cQTuner B-mode/PWD so it reloads the standard beamforming bitfile.\n'
else
    printf 'Station initialization passed. Run "%s --hardware" with the system connected for license/hardware checks.\n' "$0"
fi

