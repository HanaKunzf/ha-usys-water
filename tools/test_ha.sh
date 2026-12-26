#!/usr/bin/env bash
# Tests inside Home Assistant. Needs Linux or WSL, and uv.
#   tools/test_ha.sh [pytest arguments]
# The Home Assistant version is the one the test package is built for. It may lag
# behind the current release.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
cd "$(dirname "$0")/.."

plugin_version="0.13.375"  # Home Assistant 2026.10.4
venv="$HOME/.cache/usys-water-venv-$plugin_version"
python="$venv/bin/python"

if [ ! -e "$venv/ready" ]; then
    uv venv -q --python 3.14 --clear "$venv"
    uv pip install -q --python "$python" "pytest-homeassistant-custom-component==$plugin_version"
    # The test package patches the Bluetooth library, in the version Home Assistant pins.
    "$python" - > "$venv/bluetooth.txt" <<'PY'
import json, pathlib, homeassistant
folder = pathlib.Path(homeassistant.__file__).parent / "components/bluetooth"
print("\n".join(json.loads((folder / "manifest.json").read_text())["requirements"]))
PY
    uv pip install -q --python "$python" -r "$venv/bluetooth.txt"
    touch "$venv/ready"
fi
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
exec "$python" -m pytest -p no:cacheprovider -n 4 tests/ha "$@"
