"""Export the fictional native graph for the browser's Relate 1.4.0 worker."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import tempfile

os.environ.setdefault("DO_NOT_TRACK", "1")
import relate


QUERIES = {
    "nodes": "MATCH (n) RETURN id(n) AS source_id, elementId(n) AS source_element_id, "
             "labels(n) AS labels, properties(n) AS properties ORDER BY source_id",
    "relationships": "MATCH (a)-[r]->(b) RETURN id(a) AS start, id(b) AS end, "
                     "type(r) AS type, properties(r) AS properties",
    "node_types": "MATCH (n) UNWIND keys(n) AS k RETURN labels(n) AS labels, k AS key, "
                  "valueType(n[k]) AS type, count(*) AS count ORDER BY labels,key,type",
    "rel_types": "MATCH ()-[r]->() UNWIND keys(r) AS k RETURN type(r) AS relation, k AS key, "
                 "valueType(r[k]) AS type, count(*) AS count ORDER BY relation,key,type",
}


def export_graph(source: Path, output: Path) -> dict:
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise ValueError("Source and output must be different files.")
    original = source.read_bytes()
    with tempfile.TemporaryDirectory(prefix="realcount-export-") as directory:
        copy = Path(directory) / "source.rl"
        copy.write_bytes(original)
        with relate.connect(str(copy), read_only=True) as db:
            results = {name: [dict(row) for row in db.execute(query)]
                       for name, query in QUERIES.items()}
    for row in results["nodes"] + results["relationships"]:
        if row["properties"].get("synthetic") is not True:
            raise ValueError("Every node and relationship must be marked synthetic:true.")
    fixture = {
        "format": "realcount-relate-cypher-replay-v1",
        "source_sha256": hashlib.sha256(original).hexdigest(),
        "native_version": importlib.metadata.version("relate-db"),
        "results": results,
    }
    data = json.dumps(fixture, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    output.write_bytes(data)
    return {"source_sha256": fixture["source_sha256"], "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data), "nodes": len(results["nodes"]),
            "relationships": len(results["relationships"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Fictional native .rl source")
    parser.add_argument("output", type=Path, help="Graph JSON destination")
    args = parser.parse_args()
    try:
        result = export_graph(args.source, args.output)
    except (OSError, ValueError, relate.Error) as exc:
        parser.exit(1, f"Export failed: {exc}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
