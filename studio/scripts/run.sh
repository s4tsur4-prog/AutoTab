#!/usr/bin/env bash
set -euo pipefail
studio_repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd -- "$studio_repo_dir"
exec studio/.venv/bin/python -m studio "$@"
