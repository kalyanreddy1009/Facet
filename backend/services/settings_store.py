"""User settings — currently just optional API keys for the job aggregators
that require one (Adzuna, Jooble). Stored next to feeds.json, never in git.

Keys are optional by design: every keyless provider works without this file,
and a missing key disables exactly one provider instead of erroring.
"""

import json
import logging
import os
import shutil
import tempfile

from services import paths

logger = logging.getLogger("facet.settings")

DEFAULTS = {
    # Which of the seven resume templates the last cut used. Stored here rather
    # than in the browser because it is a property of the person's documents,
    # not of the tab they happened to be in — a cut queued from one device and
    # collected on another must produce the same resume either way.
    "resume_template": "chicago",
    "adzuna_app_id": "",
    "adzuna_app_key": "",
    "adzuna_country": "in",
    "jooble_key": "",
    "default_location": "",
    "enabled_sources": [],  # empty = all available sources
    # Whether the person has dismissed the first-run checklist.
    "onboarding_dismissed": False,
}


def _parse(raw: bytes) -> dict | None:
    """The settings object in `raw`, or None when the bytes are not one."""
    try:
        stored = json.loads(raw.decode("utf-8"))
    except ValueError:  # JSONDecodeError and UnicodeDecodeError both
        return None
    return stored if isinstance(stored, dict) else None


def _stored_settings() -> dict:
    """What settings.json holds, and nothing else: no defaults, no environment.
    A file that cannot be read or parsed falls back to defaults, so a bad file
    never takes the app down."""
    if not paths.SETTINGS_PATH.exists():
        return {}
    try:
        raw = paths.SETTINGS_PATH.read_bytes()
    except OSError as exc:
        logger.warning("[Facet] settings: could not read %s (%s); using defaults", paths.SETTINGS_PATH.name, exc)
        return {}
    stored = _parse(raw)
    if stored is None:
        logger.warning("[Facet] settings: %s is not valid settings; using defaults", paths.SETTINGS_PATH.name)
        return {}
    return stored


def _stored_for_save() -> dict:
    """The stored settings a save starts from. A file that exists but does not
    parse is copied aside as settings.json.bad before anything is written, so
    its contents are never lost. A file that cannot be read at all stops the
    save: the error propagates rather than overwriting what we could not see."""
    if not paths.SETTINGS_PATH.exists():
        return {}
    raw = paths.SETTINGS_PATH.read_bytes()
    stored = _parse(raw)
    if stored is None:
        bad = paths.SETTINGS_PATH.with_name(paths.SETTINGS_PATH.name + ".bad")
        shutil.copyfile(paths.SETTINGS_PATH, bad)
        logger.warning("[Facet] settings: %s was not valid; kept as %s", paths.SETTINGS_PATH.name, bad.name)
        return {}
    return stored


def _write_atomic(stored: dict) -> None:
    """Write through a temp file in the same folder, then replace, so a crash
    mid-write never leaves a half-written settings file."""
    folder = paths.SETTINGS_PATH.parent
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=folder, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(stored, indent=2))
        os.replace(tmp_name, paths.SETTINGS_PATH)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _merged(stored: dict) -> dict:
    settings = dict(DEFAULTS)
    settings.update(stored)

    # Env vars win over the file so a key can be supplied without writing it to disk.
    for key, env in (
        ("adzuna_app_id", "ADZUNA_APP_ID"),
        ("adzuna_app_key", "ADZUNA_APP_KEY"),
        ("jooble_key", "JOOBLE_KEY"),
    ):
        if os.environ.get(env):
            settings[key] = os.environ[env]

    return settings


def load_settings() -> dict:
    return _merged(_stored_settings())


def save_settings(patch: dict) -> dict:
    # Written from the file's own contents, so an environment value never reaches disk.
    stored = _stored_for_save()
    stored.update({k: v for k, v in patch.items() if k in DEFAULTS})
    _write_atomic(stored)
    return _merged(stored)


def redacted(settings: dict) -> dict:
    """What the frontend is allowed to see — whether a key is set, never its value."""
    out = {k: v for k, v in settings.items() if not k.endswith(("_key", "_app_id"))}
    out["adzuna_configured"] = bool(settings.get("adzuna_app_id") and settings.get("adzuna_app_key"))
    out["jooble_configured"] = bool(settings.get("jooble_key"))
    return out
