from __future__ import annotations

import csv
from collections.abc import Callable
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@lru_cache(maxsize=64)
def _load_yaml_file(path_str: str, mtime_ns: int, size: int) -> dict[str, Any]:
    with Path(path_str).open("r", encoding="utf-8") as handle:
        return yaml.load(handle, Loader=_YAML_LOADER) or {}


@lru_cache(maxsize=32)
def _load_csv_file(path_str: str, mtime_ns: int, size: int) -> list[dict[str, str]]:
    with Path(path_str).open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


@lru_cache(maxsize=64)
def _load_csv_column_values(path_str: str, mtime_ns: int, size: int, field: str) -> tuple[str, ...]:
    return tuple(sorted({row[field] for row in _load_csv_file(path_str, mtime_ns, size) if row.get(field)}))


ROOT = Path(__file__).resolve().parents[2]
METADATA_DIR = ROOT / "metadata"


class MetadataStore:
    """Read-only cached access to Stage 1-4 metadata and local entity datasets."""

    def __init__(self, root: Path | None = None, dimension_loader: Callable[[str], tuple[str, ...]] | None = None):
        self.root = (root or ROOT).resolve()
        self.metadata_dir = self.root / "metadata"
        self._yaml_cache: dict[str, dict[str, Any]] = {}
        self._csv_cache: dict[str, list[dict[str, str]]] = {}
        self._dimension_loader = dimension_loader

    def yaml(self, filename: str) -> dict[str, Any]:
        if filename not in self._yaml_cache:
            path = self.metadata_dir / filename
            st = path.stat()
            self._yaml_cache[filename] = deepcopy(_load_yaml_file(str(path), st.st_mtime_ns, st.st_size))
        return self._yaml_cache[filename]

    def csv_path_for_table(self, table_name: str) -> Path | None:
        candidates = sorted(self.root.glob(f"{table_name}_*.csv"))
        return candidates[-1] if candidates else None

    def csv_rows(self, table_name: str) -> list[dict[str, str]]:
        if table_name not in self._csv_cache:
            path = self.csv_path_for_table(table_name)
            if path is None:
                self._csv_cache[table_name] = []
            else:
                st = path.stat()
                self._csv_cache[table_name] = _load_csv_file(str(path), st.st_mtime_ns, st.st_size)
        return self._csv_cache[table_name]

    def source(self, filename: str) -> str:
        return f"metadata/{filename}"

    def dimension_values(self, dimension_id: str) -> tuple[tuple[str, ...], str]:
        definition = self.yaml("dimensions.yaml").get("dimensions", {}).get(dimension_id, {})
        table, field = definition.get("source_table"), definition.get("source_field")
        if not table or not field:
            return (), self.source("dimensions.yaml")
        if self._dimension_loader:
            values = self._dimension_loader(dimension_id)
            if values:
                return values, f"MySQL:{table}.{field}"
        path = self.csv_path_for_table(table)
        if path is not None and type(self).csv_rows is _ORIGINAL_CSV_ROWS and "csv_rows" not in self.__dict__:
            st = path.stat()
            return _load_csv_column_values(str(path), st.st_mtime_ns, st.st_size, field), path.name
        values = {row[field] for row in self.csv_rows(table) if row.get(field)}
        return tuple(sorted(values)), path.name if path else self.source("dimensions.yaml")


_ORIGINAL_CSV_ROWS = MetadataStore.csv_rows
