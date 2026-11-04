"""Plain/gzip experiment record readers. Python 3.10+, standard library only."""
from __future__ import annotations
import gzip
import json
from pathlib import Path

class RPath(type(Path())):
    def read_text(self, encoding=None, errors=None, newline=None):
        plain = Path(str(self)[:-3]) if str(self).endswith(".gz") else Path(self)
        compressed = Path(str(plain) + ".gz")
        if plain.exists() and compressed.exists():
            raise ValueError(f"Ambiguous record: both {plain} and {compressed} exist")
        source = compressed if compressed.exists() else plain
        opener = gzip.open if source == compressed else open
        with opener(source, "rt", encoding=encoding, errors=errors, newline=newline) as stream:
            return stream.read()

    def glob(self, pattern):
        paths = list(super().glob(pattern))
        if not pattern.endswith(".gz"):
            paths += list(super().glob(pattern + ".gz"))
        logical = {}
        for path in paths:
            key = str(path)[:-3] if str(path).endswith(".gz") else str(path)
            if key in logical and logical[key] != path:
                raise ValueError(f"Ambiguous record: both forms of {key} exist")
            logical[key] = path
        return sorted(logical.values())

def json_record(path):
    return json.loads(RPath(path).read_text(encoding="utf-8-sig"))

def jsonl_records(path):
    return [json.loads(line) for line in RPath(path).read_text(
        encoding="utf-8-sig").splitlines() if line.strip()]

def index_cases(rows, universe=None):
    result = {}
    for row in rows:
        case = row["id"]
        if case in result:
            raise ValueError(f"Duplicate case ID: {case}")
        if universe is not None and case not in universe:
            raise ValueError(f"Unknown case ID: {case}")
        result[case] = row
    return result

def flags_from_rows(rows, universe=None, required=None):
    cases = index_cases(rows, universe)
    if required is not None and not set(required) <= cases.keys():
        raise ValueError(f"Missing audit cases: {sorted(set(required) - cases.keys())}")
    flags = set()
    for case, row in cases.items():
        value = row.get("verdict", row).get("is_suspicious")
        if not isinstance(value, bool):
            raise ValueError(f"Unknown/non-boolean audit verdict: {case}")
        if value:
            flags.add(case)
    return flags

