#!/usr/bin/env bash
set -euo pipefail

INIT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd -- "${INIT_DIR}/.." && pwd)"

shopt -s nullglob
executable_files=("${LAB_DIR}"/*.sh "${LAB_DIR}"/*.py "${INIT_DIR}"/*.sh)
shopt -u nullglob
if ((${#executable_files[@]} > 0)) && ! chmod +x "${executable_files[@]}" 2>/dev/null; then
    printf 'Warning: this filesystem does not allow permission changes; continuing through Bash.\n' >&2
fi

bash "${INIT_DIR}/preflight_lab.sh" "$@"

