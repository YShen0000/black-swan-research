"""Shared loader for existing read-only paper-trading snapshots."""
from __future__ import annotations

import json

from .freeze import ROOT


def frozen_snapshot(asof):
    """Load the manifest and daily panel for an existing frozen snapshot."""
    folder = ROOT / 'cache' / str(asof)
    manifest_path = folder / 'cn01.json'
    source = folder / 'cn01.parquet'
    if not manifest_path.is_file() or not source.is_file():
        available = sorted(
            path.name for path in (ROOT / 'cache').iterdir()
            if path.is_dir() and (path / 'cn01.json').is_file() and (path / 'cn01.parquet').is_file()
        ) if (ROOT / 'cache').is_dir() else []
        choices = ', '.join(available[-5:]) or 'none'
        raise ValueError(
            f'Frozen snapshot {asof} is missing; expected {source}. '
            f'Available snapshots: {choices}. Use one of them or run research.freeze first.'
        )
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(f'Frozen snapshot manifest is invalid: {manifest_path}') from error
    return folder, manifest, source
