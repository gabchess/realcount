import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import relate


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "export_judge_graph.py"


def export(source, output):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(source), str(output)],
        capture_output=True, text=True,
        env={**os.environ, "DO_NOT_TRACK": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )


def test_exports_labels_properties_endpoints_and_float_types_without_mutation(tmp_path):
    source = tmp_path / "fictional.rl"
    with relate.connect(str(source)) as db:
        db.execute(
            "CREATE (a:Account:Example {id:'one',synthetic:true,name:'João',score:1.0,"
            "tags:['one','two'],active:false,number:7}), "
            "(b:Post {id:'two',synthetic:true}), "
            "(a)-[:ENGAGED {synthetic:true,weight:2.0,at:'2026-11-28T12:00:00Z'}]->(b), "
            "(a)-[:ENGAGED {synthetic:true,weight:0.5}]->(b), "
            "(a)-[:SELF {synthetic:true}]->(a)"
        )
    before = source.read_bytes()
    output = tmp_path / "graph.json"
    result = export(source, output)
    assert result.returncode == 0, result.stderr
    fixture = json.loads(output.read_bytes())
    assert set(fixture) == {"format", "source_sha256", "native_version", "results"}
    assert fixture["format"] == "realcount-relate-cypher-replay-v1"
    assert fixture["native_version"] == "1.4.0"
    assert fixture["source_sha256"] == hashlib.sha256(before).hexdigest()
    assert set(fixture["results"]) == {"nodes", "relationships", "node_types", "rel_types"}
    nodes = {row["properties"]["id"]: row for row in fixture["results"]["nodes"]}
    assert len(nodes) == 2
    assert set(nodes["one"]["labels"]) == {"Account", "Example"}
    assert nodes["one"]["properties"] == {
        "id": "one", "synthetic": True, "name": "João", "score": 1.0,
        "tags": ["one", "two"], "active": False, "number": 7,
    }
    assert nodes["two"]["labels"] == ["Post"]
    assert nodes["two"]["properties"] == {"id": "two", "synthetic": True}
    assert all(set(row) == {"source_id", "source_element_id", "labels", "properties"}
               for row in nodes.values())
    links = fixture["results"]["relationships"]
    assert len(links) == 3
    engagements = [row for row in links if row["type"] == "ENGAGED"]
    assert all(row["start"] == nodes["one"]["source_id"]
               and row["end"] == nodes["two"]["source_id"] for row in engagements)
    assert sorted((row["properties"] for row in engagements), key=lambda p: p["weight"]) == [
        {"synthetic": True, "weight": 0.5},
        {"synthetic": True, "weight": 2.0, "at": "2026-11-28T12:00:00Z"},
    ]
    assert [row for row in links if row["type"] == "SELF"] == [{
        "start": nodes["one"]["source_id"], "end": nodes["one"]["source_id"],
        "type": "SELF", "properties": {"synthetic": True},
    }]
    assert {"labels": nodes["one"]["labels"], "key": "score",
            "type": "FLOAT NOT NULL", "count": 1} in fixture["results"]["node_types"]
    assert {"relation": "ENGAGED", "key": "weight", "type": "FLOAT NOT NULL",
            "count": 2} in fixture["results"]["rel_types"]
    assert str(tmp_path).encode() not in output.read_bytes()
    assert source.read_bytes() == before


@pytest.mark.parametrize("alias", ["same", "relative", "hardlink"])
def test_rejects_input_as_output_without_mutation(tmp_path, alias):
    source = tmp_path / "fictional.rl"
    with relate.connect(str(source)) as db:
        db.execute("CREATE (:Example {synthetic:true})")
    before = source.read_bytes()
    output = source
    if alias == "relative":
        output = Path(os.path.relpath(source, Path.cwd()))
    elif alias == "hardlink":
        output = tmp_path / "alias.json"
        os.link(source, output)
    result = export(source, output)
    assert result.returncode == 1
    assert "Source and output must be different files" in result.stderr
    assert source.read_bytes() == before


@pytest.mark.parametrize("query", [
    "CREATE (:Example {synthetic:false})",
    "CREATE (:Example {synthetic:true})-[:LINK]->(:Example {synthetic:true})",
])
def test_rejects_unmarked_graph_and_keeps_existing_output(tmp_path, query):
    source = tmp_path / "unmarked.rl"
    with relate.connect(str(source)) as db:
        db.execute(query)
    before = source.read_bytes()
    output = tmp_path / "graph.json"
    output.write_bytes(b"keep existing output")
    result = export(source, output)
    assert result.returncode == 1
    assert "synthetic:true" in result.stderr
    assert source.read_bytes() == before
    assert output.read_bytes() == b"keep existing output"


@pytest.mark.parametrize("input_kind", ["missing", "directory", "invalid"])
def test_bad_input_leaves_files_unchanged(tmp_path, input_kind):
    source = tmp_path / "source.rl"
    if input_kind == "directory":
        source.mkdir()
    elif input_kind == "invalid":
        source.write_bytes(b"This is not a Relate database.")
    output = tmp_path / "graph.json"
    output.write_bytes(b"keep existing output")
    result = export(source, output)
    assert result.returncode == 1
    assert "Export failed:" in result.stderr
    assert output.read_bytes() == b"keep existing output"
    if input_kind == "invalid":
        assert source.read_bytes() == b"This is not a Relate database."
    elif input_kind == "missing":
        assert not source.exists()
    else:
        assert not list(source.iterdir())


def test_missing_output_directory_does_not_create_it_or_change_source(tmp_path):
    source = tmp_path / "fictional.rl"
    with relate.connect(str(source)) as db:
        db.execute("CREATE (:Example {synthetic:true})")
    before = source.read_bytes()
    output = tmp_path / "missing" / "graph.json"
    result = export(source, output)
    assert result.returncode == 1
    assert not output.parent.exists()
    assert source.read_bytes() == before


def test_committed_source_regenerates_identical_graph_bytes(tmp_path):
    source = ROOT / "data" / "realcount-demo.rl"
    before = source.read_bytes()
    assert hashlib.sha256(before).hexdigest() == (
        "50eb8d7f8b9ef25f69b2f1e48870275188b3e3d246a4d3fd75615ba0725f3695"
    )
    copy = tmp_path / "renamed.rl"
    copy.write_bytes(before)
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    for original, output in ((source, first), (copy, second)):
        result = export(original, output)
        assert result.returncode == 0, result.stderr
    data = first.read_bytes()
    assert data == second.read_bytes()
    assert data == (ROOT / "judge-app" / "public" / "graph-fixture.json").read_bytes()
    assert hashlib.sha256(data).hexdigest() == (
        "935e1d951474fdb2b414510160819b9a3c569f3f43a2303ef44703528a4c6ffc"
    )
    fixture = json.loads(data)
    assert len(fixture["results"]["nodes"]) == 6286
    assert len(fixture["results"]["relationships"]) == 14502
    assert source.read_bytes() == copy.read_bytes() == before
