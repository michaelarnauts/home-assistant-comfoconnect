"""
Tests that the integration can be loaded, and that its manifest matches what it needs.

These don't test any behaviour yet, they make sure the integration imports at all. Home Assistant
imports every platform when it sets up the config entry, so a name that doesn't exist in the
version of aiocomfoconnect we pin takes the whole integration down at runtime, and neither ruff
nor the formatter can see that.
"""

from __future__ import annotations

import importlib
import json
import tomllib
from pathlib import Path

import pytest

COMPONENT_PATH = Path(__file__).parent.parent / "custom_components" / "comfoconnect"
MANIFEST_PATH = COMPONENT_PATH / "manifest.json"
PYPROJECT_PATH = Path(__file__).parent.parent / "pyproject.toml"

# Every module of the integration, so a new platform is covered without touching this file.
MODULES = sorted(path.stem for path in COMPONENT_PATH.glob("*.py"))


@pytest.fixture(name="manifest")
def manifest_fixture() -> dict:
    """Return the parsed manifest."""
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("module", MODULES)
def test_module_can_be_imported(module: str) -> None:
    """Test that every module of the integration can be imported."""
    importlib.import_module(f"custom_components.comfoconnect.{module}")


def test_all_platforms_are_covered() -> None:
    """Test that the platforms the integration sets up are all present."""
    integration = importlib.import_module("custom_components.comfoconnect")

    for platform in integration.PLATFORMS:
        assert platform.value in MODULES


def test_manifest_has_what_home_assistant_needs(manifest: dict) -> None:
    """Test that the manifest has the keys Home Assistant requires from a custom integration."""
    for key in ("domain", "name", "documentation", "codeowners", "requirements", "version"):
        assert manifest.get(key), f"{key} is missing from the manifest"

    assert manifest["domain"] == "comfoconnect"


def test_manifest_version_matches_pyproject(manifest: dict) -> None:
    """Test that both places that carry our version agree, since a release has to bump both."""
    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))

    assert manifest["version"] == pyproject["tool"]["poetry"]["version"]


def test_requirements_use_the_library_test_revision(manifest: dict) -> None:
    """The integration and its development environment use the same tested library revision."""
    repository = "https://github.com/stixif/aiocomfoconnect.git"
    revision = "335837fc23ab8bd8b44f9e9ce45763746fc87624"
    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))

    assert manifest["requirements"] == [f"aiocomfoconnect @ git+{repository}@{revision}"]
    assert pyproject["tool"]["poetry"]["dependencies"]["aiocomfoconnect"] == {"git": repository, "rev": revision}
