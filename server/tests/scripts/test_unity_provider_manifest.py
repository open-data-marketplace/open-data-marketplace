"""Independent provider assurance rejects drift without mutating fixture expectations."""

import gzip
import json

import pytest

from scripts import unity_provider_manifest as provider


def test_exact_ten_replicas_and_native_id_drift(tmp_path, monkeypatch):
    # Small independent replicas exercise exact payloads and ordered columns, not only aggregate counts.
    references = tmp_path / "reference/inventories"
    references.mkdir(parents=True)
    roots = [
        {"name": f"banking_scale{index:02}", "id": str(index)} for index in range(1, 11)
    ]
    for index, catalog in enumerate(roots, 1):
        name = catalog["name"]
        rows = [
            {"kind": "catalog", "qualified_name": name, "metadata": catalog},
            {
                "kind": "schema",
                "qualified_name": name + ".s",
                "metadata": {"name": "s"},
            },
            {
                "kind": "table",
                "qualified_name": name + ".s.t",
                "metadata": {
                    "name": "t",
                    "table_id": str(index),
                    "columns": [{"name": "Case", "position": 0}],
                },
            },
        ]
        with gzip.open(
            references
            / f"final-idempotency-repeat-replica{index:02}-full-source.json.gz",
            "wt",
        ) as stream:
            json.dump(rows, stream)

    def listing(_self, kind, **parameters):
        # Native responses remain independent of the persisted expected snapshots.
        if kind == "catalogs":
            return iter(roots)
        if kind == "schemas":
            return iter([{"name": "s"}])
        index = int(parameters["catalog_name"][-2:])
        return iter(
            [
                {
                    "name": "t",
                    "table_id": str(index),
                    "columns": [{"name": "Case", "position": 0}],
                }
            ]
        )

    monkeypatch.setattr(provider.Provider, "listing", listing)
    result = provider.verify(references.parent, tmp_path / "correct")
    assert result["managed_objects"] == 40 and result["passed"]
    roots[0]["id"] = "drop-recreated"
    with pytest.raises(ValueError, match="differs"):
        provider.verify(references.parent, tmp_path / "drift")
    assert (
        json.loads((tmp_path / "drift/replica-01.json").read_text())["passed"] is False
    )


def test_empty_continuation_and_cycle(monkeypatch):
    # Empty pages still continue; a repeated token is an explicit incomplete result.
    documents = iter(
        [
            {"tables": [], "next_page_token": "a"},
            {"tables": [{"name": "t"}], "next_page_token": "b"},
            {"tables": []},
        ]
    )

    class Response:
        def __enter__(self):
            # Provider transport context closes on every accepted page.
            return self

        def __exit__(self, *_):
            # The fake transport has no persistent connection or external effects.
            return None

        def read(self, _):
            # Each request consumes exactly one sequential provider response.
            return json.dumps(next(documents)).encode()

    monkeypatch.setattr(provider, "urlopen", lambda *_args, **_kwargs: Response())
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    client = provider.Provider()
    assert list(client.listing("tables")) == [{"name": "t"}]
    assert client.requests == 3
    documents = iter(
        [{"tables": [], "next_page_token": "a"}, {"tables": [], "next_page_token": "a"}]
    )
    with pytest.raises(ValueError, match="cycle"):
        list(provider.Provider().listing("tables"))
