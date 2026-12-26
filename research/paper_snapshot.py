"""Shared loader for existing read-only paper-trading snapshots."""
from __future__ import annotations

import json
import hashlib

from .freeze import ROOT


REQUIRED_FILES = ('cn01.json', 'cn01.parquet', 'limits.parquet', 'recent_halts.json')


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(root=ROOT):
    """Inspect cache directories without admitting incomplete snapshots."""
    cache = root / 'cache'
    if not cache.is_dir():
        return []
    rows = []
    for folder in sorted((path for path in cache.iterdir() if path.is_dir()), reverse=True):
        missing = [name for name in REQUIRED_FILES if not (folder / name).is_file()]
        errors = []
        manifest = {}
        manifest_path = folder / 'cn01.json'
        panel_path = folder / 'cn01.parquet'
        if not missing or manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf8'))
                if not isinstance(manifest, dict):
                    errors.append('cn01.json is not an object')
                elif manifest.get('end') != folder.name:
                    errors.append('manifest end does not match directory')
                elif panel_path.is_file() and manifest.get('sha256') != _digest(panel_path):
                    errors.append('manifest sha256 does not match cn01.parquet')
            except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
                errors.append(f'invalid manifest: {error}')
        status = 'complete' if not missing and not errors else 'incomplete'
        rows.append({
            'snapshot': folder.name,
            'status': status,
            'accepted': status == 'complete',
            'missing': missing,
            'errors': errors,
            'files': sum((folder / name).is_file() for name in REQUIRED_FILES),
            'required_files': len(REQUIRED_FILES),
            'end': manifest.get('end'),
            'stocks': manifest.get('stocks'),
            'rows': manifest.get('rows'),
        })
    return rows


def available(root=ROOT):
    """Return only complete snapshots, newest first."""
    return [row['snapshot'] for row in inventory(root) if row['accepted']]


def frozen_snapshot(asof):
    """Load the manifest and daily panel for an existing frozen snapshot."""
    folder = ROOT / 'cache' / str(asof)
    manifest_path = folder / 'cn01.json'
    source = folder / 'cn01.parquet'
    formal = next((row for row in inventory() if row['snapshot'] == str(asof)), None)
    if not formal or not formal['accepted']:
        choices = ', '.join(available()[:5]) or 'none'
        detail = formal['missing'] + formal['errors'] if formal else [f'missing directory: {folder}']
        raise ValueError(
            f'Frozen snapshot {asof} is not a complete formal snapshot; '
            f'issues: {", ".join(detail)}. Available snapshots: {choices}. '
            'Use one of them or run research.freeze first.'
        )
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(f'Frozen snapshot manifest is invalid: {manifest_path}') from error
    return folder, manifest, source
