"""Reuse expensive warning mappings when the input row and mapping dependencies are unchanged.

This is a disposable cache, not the source of truth. A full current snapshot is still
read on every build, and changed/deleted rows are reflected in the final reports.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
import sqlite3
import sys

import rapidfuzz
from pathlib import Path

import pandas as pd

from .mapper import enrich_warnings

CACHE_VERSION = 'warning-mapping-v2'


def mapping_namespace(warnings: pd.DataFrame, dependencies: list[Path]) -> str:
    h = hashlib.sha256(CACHE_VERSION.encode())
    h.update(json.dumps(list(warnings.columns), ensure_ascii=False).encode('utf-8'))
    h.update(pd.__version__.encode())
    h.update(rapidfuzz.__version__.encode())
    h.update(str(sys.version_info[:3]).encode())
    for path in dependencies:
        path = Path(path)
        h.update(b'\0file\0')
        if not path.is_file():
            h.update(b'<missing>')
            continue
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
    return h.hexdigest()


def enrich_cached(warnings: pd.DataFrame, mapper, namespace: str, cache_path: Path) -> tuple[pd.DataFrame, int, int]:
    """Return (mapped rows, reused count, computed count), preserving input order.

    Invalid or inaccessible cache falls back to full processing. The source files
    and current snapshot, never this cache, define which rows exist.
    """
    if warnings.empty:
        return enrich_warnings(warnings, mapper), 0, 0
    try:
        hashes = pd.util.hash_pandas_object(warnings, index=False, categorize=False).astype(str).tolist()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache_path, timeout=5)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS mapped (namespace TEXT, hash TEXT, value TEXT NOT NULL, PRIMARY KEY(namespace, hash))')
            cached = {key: json.loads(value) for key, value in db.execute('SELECT hash, value FROM mapped WHERE namespace=?', (namespace,))}
            missing = [i for i, key in enumerate(hashes) if key not in cached]
            # Duplicate new rows can be mapped together; their hashes share the result.
            if missing:
                mapped = enrich_warnings(warnings.iloc[missing], mapper)
                # Python's JSON encoder preserves floating-point round trips;
                # pandas.to_json's default precision silently rounds values.
                records = mapped.astype(object).where(pd.notna(mapped), None).to_dict(orient='records')
                for i, record in zip(missing, records):
                    cached[hashes[i]] = record
                db.executemany('INSERT OR REPLACE INTO mapped VALUES (?, ?, ?)',
                               [(namespace, hashes[i], json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(',', ':'), default=lambda x: x.item() if hasattr(x, 'item') else x.isoformat())) for i, record in zip(missing, records)])
            # Old namespaces cannot be valid after a dependency change.
            db.execute('DELETE FROM mapped WHERE namespace <> ?', (namespace,))
            return pd.DataFrame([cached[key] for key in hashes]), len(hashes) - len(missing), len(missing)
    except (sqlite3.Error, OSError, ValueError, TypeError, json.JSONDecodeError):
        return enrich_warnings(warnings, mapper), 0, len(warnings)


def document_signature(rows: pd.DataFrame, entries: dict, dependencies: list[Path]) -> str:
    """Digest everything that can affect the combined 8D document."""
    h = hashlib.sha256(mapping_namespace(rows, dependencies).encode())
    h.update(pd.util.hash_pandas_object(rows, index=False, categorize=False).values.tobytes())
    h.update(json.dumps(entries, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8'))
    return h.hexdigest()


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()
