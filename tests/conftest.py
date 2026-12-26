"""Tests in tests/ha need Home Assistant and run through tools/test_ha.sh."""
from importlib.util import find_spec

collect_ignore = [] if find_spec("pytest_homeassistant_custom_component") else ["ha"]
