"""The script that picks the version of a release."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / ".github/scripts/set_version.py"


@pytest.mark.parametrize(
    ("in_manifest", "tags", "expected"),
    [
        ("0.2.0", "", "0.2.0"),
        ("0.2.0", "v0.2.0", "0.2.1"),
        ("0.2.0", "v0.2.0 v0.2.9 v0.2.10", "0.2.11"),
        ("0.3.0", "v0.2.10", "0.3.0"),
        ("0.3.0", "v0.2.10 v0.3.0", "0.3.1"),
        ("0.2.0", "v0.2.4 v1.0.0-beta latest 9.9.9", "0.2.5"),
    ],
)
def test_version(tmp_path, in_manifest, tags, expected):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(f'{{\n  "codeowners": ["@someone"],\n  "version": "{in_manifest}"\n}}\n')
    result = subprocess.run(
        [sys.executable, SCRIPT, manifest], input="\n".join(tags.split()), capture_output=True, text=True
    )
    assert result.stdout == f"{expected}\n", result.stderr
    # Only the version changes, not the formatting
    assert manifest.read_text() == f'{{\n  "codeowners": ["@someone"],\n  "version": "{expected}"\n}}\n'


def test_version_in_the_real_manifest_is_usable():
    manifest = Path(__file__).parent.parent / "custom_components/vesitili/manifest.json"
    parts = json.loads(manifest.read_text())["version"].split(".")
    assert len(parts) == 3 and all(part.isdigit() for part in parts)
