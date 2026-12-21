#!/usr/bin/env bash
set -euo pipefail

LAB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CUSDK_ROOT="${CUSDK_ROOT:-/usr/local/cusdk}"
CQTUNER_BIN="${CQTUNER_BIN:-${CUSDK_ROOT}/bin/x86_64/cQTuner}"
XML_DIR="${LAB_DIR}/PWD_Configurations"
UNGATED_XML="${XML_DIR}/PWD_single_line_ungated.xml"
GATED_XML="${XML_DIR}/PWD_single_line_gated.xml"

if [[ -f "${CUSDK_ROOT}/cusdk.bashrc" ]]; then
    pushd "${CUSDK_ROOT}" >/dev/null
    set +u
    # shellcheck disable=SC1091
    source ./cusdk.bashrc
    set -u
    popd >/dev/null
fi

[[ -x "${CQTUNER_BIN}" ]] || { printf 'cQTuner not found: %s\n' "${CQTUNER_BIN}" >&2; exit 1; }
[[ -f "${UNGATED_XML}" ]] || { printf 'PWD configuration not found: %s\n' "${UNGATED_XML}" >&2; exit 1; }
[[ -f "${GATED_XML}" ]] || { printf 'Gated PWD configuration not found: %s\n' "${GATED_XML}" >&2; exit 1; }

export CS_USB_FORCE="${CS_USB_FORCE:-1}"
# cQTuner's xScan XML path requires the standard beamforming bitfile.
unset CS_CCMODE

printf 'Starting cQTuner (-s 0) with the ungated single-line PWD configuration.\n'
printf '  1) Ungated tuning & baseline (~1 min, pump 60 RPM, 50/50): %s\n' "${UNGATED_XML}"
printf '     Edit prf, startBeamPosition, endBeamPosition (= start + 1), reload XML in cQTuner, record ~1 min, and Dump.\n'
printf '  2) Axially gated baseline   (~1 min, pump 60 RPM, 50/50): %s\n' "${GATED_XML}"
printf '     Copy optimal prf/beam values, edit startDepth & endDepth around the channel, load XML, record ~1 min, and Dump.\n'
printf '  3) Pump phase 25%%/75%%       (~1 min, pump 60 RPM, 25/75): keep gated XML unchanged, record ~1 min, and Dump.\n'
printf '  4) Pump rate 80 RPM         (~1 min, pump 80 RPM, 50/50): keep gated XML unchanged, record ~1 min, and Dump.\n\n'
printf 'Dump each recording to its own descriptive folder under data/${GROUP_ID:-group00}/ and verify RAW_*_PWD_*.dat + input.xml.\n\n'

cd "${LAB_DIR}"
exec "${CQTUNER_BIN}" -s 0 "${UNGATED_XML}"
