#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Read-only preflight: no packages, services or permission changes.
bash "$script_dir/run-kb-autonomous.sh" check
codex login status
git -C "$script_dir/.." branch --show-current
echo 'Không cài gói hoặc sửa OS. Dùng run-kb-autonomous.sh schedule để hẹn 23:13.'
