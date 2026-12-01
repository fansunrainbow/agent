from __future__ import annotations

import re
import unicodedata


_HAN = r"[\u3400-\u9fff]"
_FULLWIDTH_QUERY_CHARACTERS = re.compile(r"[Ａ-Ｚａ-ｚ０-９＜＞＝％．／－]")
_CHINESE_WORD_SPACES = re.compile(rf"(?<={_HAN}) +(?=[\w])|(?<=\w) +(?={_HAN})")


def normalize_query_text(query: str) -> str:
    """Normalize typing and copy/paste variants before interpreting a query."""
    query = _FULLWIDTH_QUERY_CHARACTERS.sub(lambda match: unicodedata.normalize("NFKC", match[0]), query)
    query = _CHINESE_WORD_SPACES.sub("", " ".join(query.split()))

    # Compact known date and number formats while preserving other token boundaries.
    query = re.sub(r"(?<=\d) *([./-]) *(?=\d)", r"\1", query)
    query = re.sub(r"(?<=\d) +(?=%)", "", query)
    query = re.sub(r"(?<![A-Za-z])([Qq]) +(?=[1-4](?!\d))", r"\1", query)
    return re.sub(r"(?<![A-Za-z0-9])(\d{2,4}) +(?=[Qq][1-4](?!\d))", r"\1", query)
