#!/usr/bin/env bash
set -euo pipefail

INIT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd -- "${INIT_DIR}/.." && pwd)"
CUSDK_ROOT="${CUSDK_ROOT:-/usr/local/cusdk}"

[[ -f "${CUSDK_ROOT}/cusdk.bashrc" ]] || { printf 'Missing %s/cusdk.bashrc\n' "${CUSDK_ROOT}" >&2; exit 1; }
[[ -f "${CUSDK_ROOT}/src/app_defs.mk" ]] || {
    printf 'The CUSDK Server source tree is required: missing %s/src/app_defs.mk\n' "${CUSDK_ROOT}" >&2
    exit 1
}
[[ -f "${CUSDK_ROOT}/inc/fal/cmn/firCoeffs.h" ]] || {
    printf 'Missing CUSDK FIR coefficients header: %s/inc/fal/cmn/firCoeffs.h\n' "${CUSDK_ROOT}" >&2
    exit 1
}

pushd "${CUSDK_ROOT}" >/dev/null
# The vendor CUSDK 2.6.4 environment script reads optional variables such as
# PYTHONPATH without first checking whether they are set.
set +u
# shellcheck disable=SC1091
source ./cusdk.bashrc
set -u
popd >/dev/null

make -C "${LAB_DIR}/plane_wave_capture" all
printf 'Built %s\n' "${LAB_DIR}/plane_wave_capture/plane_wave_capture"

