from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

from agent.models import ToolResult
from agent.services.metadata_store import MetadataStore, _ORIGINAL_CSV_ROWS

from .matching import normalize_text


def _index_rows(rows: list[dict[str, str]], search_fields: tuple[str, ...]) -> tuple[dict[str, list[int]], tuple[int, ...]]:
    index: dict[str, list[int]] = {}
    lengths = set()
    for position, row in enumerate(rows):
        values = {normalize_text(row.get(field)) for field in search_fields}
        for value in values - {""}:
            index.setdefault(value, []).append(position)
            if len(value) >= 2:
                lengths.add(len(value))
    return index, tuple(sorted(lengths))


@lru_cache(maxsize=32)
def _build_index_from_csv(
    path_str: str, mtime_ns: int, size: int, search_fields: tuple[str, ...],
) -> tuple[dict[str, list[int]], tuple[int, ...]]:
    from agent.services.metadata_store import _load_csv_file

    return _index_rows(_load_csv_file(path_str, mtime_ns, size), search_fields)


class EntityTool:
    def __init__(self, store: MetadataStore | None = None):
        self.store = store or MetadataStore()
        self.rules = self.store.yaml("entity_rules.yaml").get("entities", {})
        self._index = lru_cache(maxsize=len(self.rules))(self._build_index)

    def _build_index(self, entity_type: str) -> tuple[dict[str, list[int]], tuple[int, ...]]:
        rule = self.rules[entity_type]
        table = rule["source_table"]
        search_fields = tuple(rule["search_fields"])
        can_use_file_cache = (
            type(self.store).csv_rows is _ORIGINAL_CSV_ROWS
            and "csv_rows" not in self.store.__dict__
        )
        if can_use_file_cache:
            path = self.store.csv_path_for_table(table)
            if path is not None:
                st = path.stat()
                return _build_index_from_csv(str(path), st.st_mtime_ns, st.st_size, search_fields)
        return _index_rows(self.store.csv_rows(table), search_fields)

    def _resolved_record(self, entity_type: str, row: dict[str, str], score: float) -> dict[str, Any]:
        rule = self.rules[entity_type]
        id_fields = [field for field in rule.get("return_fields", []) if field.endswith("_id")]
        name_fields = [field for field in rule.get("return_fields", []) if field.endswith("_name")]
        identifier = next((row.get(field) for field in id_fields if row.get(field)), None)
        if identifier is None:
            identifier = next((row.get(field) for field in name_fields if row.get(field)), None)
        name = next((row.get(field) for field in name_fields if row.get(field)), identifier)
        return {
            "id": identifier,
            "name": name or str(identifier),
            "entity_type": entity_type,
            "score": round(score, 4),
            "attributes": {field: row.get(field) for field in rule.get("return_fields", [])},
        }

    def search(self, entity_type: str, surface: str, max_candidates: int | None = None) -> ToolResult:
        rule = self.rules.get(entity_type)
        if rule is None:
            return ToolResult.fail("UNKNOWN_ENTITY_TYPE", f"未注册实体类型: {entity_type}", self.store.source("entity_rules.yaml"))

        rows = self.store.csv_rows(rule.get("source_table"))
        search_fields = rule.get("search_fields", [])
        normalized_surface = normalize_text(surface)
        index, _ = self._index(entity_type)
        exact_rows = [rows[position] for position in index.get(normalized_surface, [])]

        limit = max_candidates or int(rule.get("matching", {}).get("max_candidates", 10))
        if exact_rows:
            candidates = [self._resolved_record(entity_type, row, 1.0) for row in exact_rows[:limit]]
            unique = {str(item["id"]): item for item in candidates if item["id"] is not None}
            status = "resolved" if len(unique) == 1 else "ambiguous"
            return ToolResult.ok(
                {"surface": surface, "entity_type": entity_type, "status": status, "candidates": list(unique.values())},
                str(self.store.csv_path_for_table(rule.get("source_table"))),
                0.98 if status == "resolved" else 0.75,
            )

        if not rule.get("matching", {}).get("fuzzy_match") or len(normalized_surface) < 2:
            return ToolResult.ok(
                {"surface": surface, "entity_type": entity_type, "status": "not_found", "candidates": []},
                str(self.store.csv_path_for_table(rule.get("source_table"))),
                0.0,
            )

        surface_len = len(normalized_surface)
        min_len = int(surface_len * 0.5625)
        max_len = int(surface_len / 0.5625) + 1
        surface_chars = set(normalized_surface)
        matcher = SequenceMatcher(None, "", normalized_surface)
        best_by_pos: dict[int, float] = {}
        for key, positions in index.items():
            key_len = len(key)
            if key_len < min_len or key_len > max_len or surface_chars.isdisjoint(key):
                continue
            matcher.set_seq1(key)
            if matcher.quick_ratio() < 0.72:
                continue
            score = matcher.ratio()
            if score >= 0.72:
                for pos in positions:
                    if score > best_by_pos.get(pos, 0.0):
                        best_by_pos[pos] = score
        scored = sorted(
            ((score, pos, rows[pos]) for pos, score in best_by_pos.items()),
            key=lambda item: (-item[0], item[1]),
        )
        candidates = [self._resolved_record(entity_type, row, score) for score, _, row in scored[:limit]]
        if not candidates:
            status = "not_found"
            confidence = 0.0
        elif candidates[0]["score"] >= 0.9 and (len(candidates) == 1 or candidates[0]["score"] - candidates[1]["score"] >= 0.08):
            status = "resolved"
            confidence = min(0.9, candidates[0]["score"])
        else:
            status = "ambiguous"
            confidence = min(0.85, candidates[0]["score"])
        return ToolResult.ok(
            {"surface": surface, "entity_type": entity_type, "status": status, "candidates": candidates},
            str(self.store.csv_path_for_table(rule.get("source_table"))),
            confidence,
        )

    def exact_mentions(self, query: str) -> ToolResult:
        normalized_query = normalize_text(query)
        mentions: list[dict[str, str]] = []
        for entity_type, rule in self.rules.items():
            index, lengths = self._index(entity_type)
            matching_keys = {
                key for size in lengths if size <= len(normalized_query)
                for start in range(len(normalized_query) - size + 1)
                if (key := normalized_query[start:start + size]) in index
            }
            positions = sorted({position for key in matching_keys for position in index[key]})
            rows = self.store.csv_rows(rule["source_table"])
            for position in positions:
                row = rows[position]
                for field in rule["search_fields"]:
                    value = row.get(field, "")
                    if normalize_text(value) in matching_keys:
                        mentions.append({"entity_type": entity_type, "surface": value})
        unique = {(item["entity_type"], item["surface"]): item for item in mentions}
        ordered = sorted(unique.values(), key=lambda item: len(normalize_text(item["surface"])), reverse=True)
        return ToolResult.ok(ordered, self.store.source("entity_rules.yaml"), 1.0 if ordered else 0.0)
