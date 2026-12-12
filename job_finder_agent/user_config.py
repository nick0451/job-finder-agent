"""Where each user's personal settings live.

Personal files are git-ignored; the committed *.example.json files are the templates.
Resolution order for each file: environment variable, then the personal file, then the example.

    profile.json        <- copy of profile.example.json: your target roles, skills, pay floor
    search_config.json  <- copy of search_config.example.json: home ZIP, radius, search queries
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PROFILE_FILE = PROJECT_ROOT / "profile.json"
PROFILE_EXAMPLE = PROJECT_ROOT / "profile.example.json"
SEARCH_CONFIG_FILE = PROJECT_ROOT / "search_config.json"
SEARCH_CONFIG_EXAMPLE = PROJECT_ROOT / "search_config.example.json"
SECRETS_FILE = PROJECT_ROOT / "local_secrets.json"  # git-ignored; e.g. the JSearch API key


def _resolve(env_var: str, personal: Path, example: Path) -> Path:
    """The file to read: the override or personal file once it exists, otherwise the example."""
    override = os.environ.get(env_var)
    target = Path(override) if override else personal
    return target if target.exists() else example


def profile_path() -> Path:
    return _resolve("JFA_PROFILE", PROFILE_FILE, PROFILE_EXAMPLE)


def search_config_path() -> Path:
    return _resolve("JFA_SEARCH_CONFIG", SEARCH_CONFIG_FILE, SEARCH_CONFIG_EXAMPLE)


def writable_search_config_path() -> Path:
    """The file settings changes are saved to; created from the example on first save."""
    target = Path(os.environ.get("JFA_SEARCH_CONFIG") or SEARCH_CONFIG_FILE)
    if not target.exists():
        shutil.copyfile(SEARCH_CONFIG_EXAMPLE, target)
    return target


def load_profile_data() -> dict[str, Any]:
    try:
        return json.loads(profile_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def profile_skills() -> list[str]:
    """Every skill named in the profile, so postings are scanned for them even outside the built-in vocabulary."""
    data = load_profile_data()
    return [str(skill).strip().lower() for skill in data.get("must_have_skills", []) + data.get("preferred_skills", []) if str(skill).strip()]


def save_profile_data(data: dict[str, Any]) -> Path:
    target = Path(os.environ.get("JFA_PROFILE") or PROFILE_FILE)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return target


def profile_is_example() -> bool:
    return profile_path() == PROFILE_EXAMPLE


def search_config_is_example() -> bool:
    return search_config_path() == SEARCH_CONFIG_EXAMPLE


def _secrets_path() -> Path:
    return Path(os.environ.get("JFA_SECRETS") or SECRETS_FILE)


def load_secret(name: str) -> str | None:
    try:
        value = json.loads(_secrets_path().read_text(encoding="utf-8")).get(name)
    except (OSError, ValueError):
        return None
    return value or None


def save_secret(name: str, value: str | None) -> None:
    """Store (or with an empty value, remove) a secret in the local, git-ignored secrets file."""
    path = _secrets_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if value:
        data[name] = value
    else:
        data.pop(name, None)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
