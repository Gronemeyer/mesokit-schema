#!/usr/bin/env bash
# Editable-install the four packages that form the protokit pipeline into each
# of the conda envs that consumes them. Single source of truth so contributors
# don't have to remember which env points at which checkout.
#
# Usage:
#   ./scripts/install-dev.sh                 # install into all envs
#   ./scripts/install-dev.sh mesofield       # install into a single env
#   ./scripts/install-dev.sh mesofield databench
#
# Layout assumed (sibling checkouts under ~/dev):
#   ~/dev/mesokit-schema   (this repo)
#   ~/dev/mesofield
#   ~/dev/datakit
#   plus databench somewhere on disk (currently the protokit worktree)
#
# Each env gets the schema editable, plus its own package editable so the
# "which checkout am I on?" question has exactly one answer per env.

set -euo pipefail

CONDA_ENVS_ROOT="${CONDA_ENVS_ROOT:-/Users/anaconda3/envs}"
DEV_ROOT="${DEV_ROOT:-/Users/jakegronemeyer/dev}"
DATABENCH_ROOT="${DATABENCH_ROOT:-/Users/jakegronemeyer/Desktop/protokit/.claude/worktrees/vibrant-jones-fb4241}"

SCHEMA_DIR="${DEV_ROOT}/mesokit-schema"
MESOFIELD_DIR="${DEV_ROOT}/mesofield"
DATAKIT_DIR="${DEV_ROOT}/datakit"

ALL_ENVS="mesofield datakit databench"

pkgs_for_env() {
    case "$1" in
        mesofield) echo "${SCHEMA_DIR} ${MESOFIELD_DIR}" ;;
        datakit)   echo "${SCHEMA_DIR} ${DATAKIT_DIR}" ;;
        databench) echo "${SCHEMA_DIR} ${DATABENCH_ROOT}" ;;
        *)         echo "" ;;
    esac
}

install_env() {
    local env_name="$1"
    local pkgs
    pkgs="$(pkgs_for_env "$env_name")"
    if [[ -z "$pkgs" ]]; then
        echo "unknown env: $env_name (known: ${ALL_ENVS})" >&2
        return 1
    fi
    local pip="${CONDA_ENVS_ROOT}/${env_name}/bin/pip"
    if [[ ! -x "$pip" ]]; then
        echo "skip ${env_name}: ${pip} not found" >&2
        return 0
    fi
    echo "==> ${env_name}"
    for pkg in $pkgs; do
        echo "    pip install -e ${pkg}"
        "$pip" install -e "$pkg" --quiet
    done
}

if [[ $# -eq 0 ]]; then
    for env_name in $ALL_ENVS; do
        install_env "$env_name"
    done
else
    for env_name in "$@"; do
        install_env "$env_name"
    done
fi
