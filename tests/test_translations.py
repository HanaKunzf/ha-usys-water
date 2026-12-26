"""English and Czech texts must cover the same keys and placeholders."""
import json
import re
from pathlib import Path

FOLDER = Path(__file__).parents[1] / "custom_components" / "usys_water" / "translations"


def flatten(node, path=""):
    if isinstance(node, dict):
        return {k: v for key, child in node.items() for k, v in flatten(child, f"{path}/{key}").items()}
    return {path: sorted(re.findall(r"\{\w+\}", node))}


def test_languages_match():
    english, czech = (
        flatten(json.loads((FOLDER / f"{language}.json").read_text(encoding="utf-8")))
        for language in ("en", "cs")
    )
    assert english == czech
