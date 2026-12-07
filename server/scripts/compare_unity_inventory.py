"""Compare sorted, independently normalized Unity inventories without source-sized maps."""

import argparse
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Literal, TextIO, TypedDict

from pydantic import BaseModel, ConfigDict, JsonValue


class InventoryRecord(BaseModel):
    # Provider identity is the join key; mutable locators belong in the explicitly compared content.
    model_config = ConfigDict(extra="forbid", strict=True)
    identity: str
    kind: Literal["catalog", "schema", "table", "view", "column"]
    parents: list[str]
    state: Literal["active", "missing"]
    content: dict[str, JsonValue]
    asset_id: int | None = None


class InventoryComparison(TypedDict):
    # Exact totals and bounded examples are separate from the normalized inventory itself.
    passed: bool
    counts: dict[str, int]
    samples: dict[str, list[str]]


def records(stream: TextIO) -> Iterator[InventoryRecord]:
    # JSON lines permit bounded export/import; sorting must use exact identity order, never case folding.
    for line in stream:
        if line.strip():
            yield InventoryRecord.model_validate_json(line)


def unique(
    rows: Iterable[InventoryRecord],
    side: str,
    counts: Counter[str],
    samples: dict[str, list[str]],
) -> Iterator[InventoryRecord]:
    # Reject unsorted inputs rather than silently misreporting missing identities; duplicates remain explicit failures.
    previous: str | None = None
    for row in rows:
        if previous is not None and row.identity < previous:
            raise ValueError(f"{side} inventory must be sorted by exact identity")
        if row.identity == previous:
            record(f"duplicate_{side}", row.identity, counts, samples)
            continue
        previous = row.identity
        counts[f"{side}_unique"] += 1
        yield row


def record(
    reason: str, identity: str, counts: Counter[str], samples: dict[str, list[str]]
) -> None:
    # Keep exact failure totals while bounding potentially sensitive example identities in the report.
    counts[reason] += 1
    examples = samples.setdefault(reason, [])
    if len(examples) < 100:
        examples.append(identity)


def compare(
    expected: Iterable[InventoryRecord], actual: Iterable[InventoryRecord]
) -> InventoryComparison:
    # Merge two sorted streams; overlapping mismatch facts never inflate unique identity counts.
    counts: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    left = iter(unique(expected, "expected", counts, samples))
    right = iter(unique(actual, "actual", counts, samples))
    want, have = next(left, None), next(right, None)
    while want is not None or have is not None:
        if want is not None and (have is None or want.identity < have.identity):
            record("missing", want.identity, counts, samples)
            want = next(left, None)
        elif have is not None and (want is None or have.identity < want.identity):
            record("extra", have.identity, counts, samples)
            have = next(right, None)
        else:
            assert want is not None and have is not None
            counts["matched_unique"] += 1
            checks = {
                "wrong_type": want.kind != have.kind,
                "wrong_parents": sorted(want.parents) != sorted(have.parents),
                "wrong_state": want.state != have.state,
                # JSON comparison preserves absent/null/empty, boolean/number types and meaningful array order.
                "mismatched_content": json.dumps(want.content, sort_keys=True)
                != json.dumps(have.content, sort_keys=True),
                "changed_asset_id": want.asset_id is not None
                and want.asset_id != have.asset_id,
            }
            for reason, failed in checks.items():
                if failed:
                    record(reason, want.identity, counts, samples)
            want, have = next(left, None), next(right, None)
    failures = sum(
        value for reason, value in counts.items() if not reason.endswith("_unique")
    )
    return {"passed": failures == 0, "counts": dict(counts), "samples": samples}


def main() -> None:
    # This diagnostic never contacts a provider or writes Marketplace data; callers own independent normalization/export.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path)
    parser.add_argument("actual", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        with args.expected.open() as expected, args.actual.open() as actual:
            result = compare(records(expected), records(actual))
    except ValueError:
        # Invalid provider projections can contain private values; fail explicitly without printing their payload.
        args.output.write_text(
            json.dumps({"passed": False, "error": "invalid_or_unsorted_inventory"})
            + "\n"
        )
        raise SystemExit(2) from None
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
