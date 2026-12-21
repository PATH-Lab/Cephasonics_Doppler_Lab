#!/usr/bin/env bash
set -eo pipefail

# Launch the supplied CPPA6427 Gammex 403GS B-mode preset for positioning.
# Optional overrides:
#   CUSDK_ROOT=/path/to/cusdk
#   CQTUNER_BIN=/path/to/cQTuner
#   BMODE_XML=/path/to/CPPA6427_Gammex403GS_B.xml

LAB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CUSDK_ROOT="${CUSDK_ROOT:-/usr/local/cusdk}"
CQTUNER_BIN="${CQTUNER_BIN:-${CUSDK_ROOT}/bin/x86_64/cQTuner}"
BMODE_XML="${BMODE_XML:-${CUSDK_ROOT}/data/xscan/CPPA06427/CPPA6427_Gammex403GS_B.xml}"

if [[ -f "${CUSDK_ROOT}/cusdk.bashrc" ]]; then
    # The vendor script sets PROJ_HOME=$PWD, so it must be sourced from the
    # CUSDK installation root rather than from this student-lab directory.
    pushd "${CUSDK_ROOT}" >/dev/null
    # shellcheck disable=SC1091
    source ./cusdk.bashrc
    popd >/dev/null
fi
set -u

CUSDK_ARCH="${MACHTYPE:-$(uname -m)}"
CUSDK_LIB_DIR="${CUSDK_ROOT}/lib/${CUSDK_ARCH}/cpp"
if [[ -d "${CUSDK_LIB_DIR}" ]]; then
    export LD_LIBRARY_PATH="${CUSDK_LIB_DIR}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
fi

if [[ ! -f "${CUSDK_LIB_DIR}/libus_fal.so" ]]; then
    printf 'Error: required CUSDK library was not found: %s\n' \
        "${CUSDK_LIB_DIR}/libus_fal.so" >&2
    printf 'Set CUSDK_ROOT to the directory containing bin/, lib/, data/, and cusdk.bashrc.\n' >&2
    exit 1
fi

if [[ ! -x "${CQTUNER_BIN}" ]]; then
    printf 'Error: cQTuner is not executable: %s\n' "${CQTUNER_BIN}" >&2
    printf 'Set CUSDK_ROOT or CQTUNER_BIN to match this installation.\n' >&2
    exit 1
fi

if [[ ! -f "${BMODE_XML}" ]]; then
    printf 'Error: B-mode XML was not found: %s\n' "${BMODE_XML}" >&2
    printf 'Set BMODE_XML to the installed CPPA6427_Gammex403GS_B.xml file.\n' >&2
    exit 1
fi

cd "${LAB_DIR}"
export CS_USB_FORCE="${CS_USB_FORCE:-1}"
# cQTuner's xScan XML path requires the standard beamforming bitfile.
unset CS_CCMODE
exec "${CQTUNER_BIN}" "${BMODE_XML}"
