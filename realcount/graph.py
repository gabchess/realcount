"""Relate storage boundary. All application Cypher lives in this module."""

from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4
from typing import Any, Iterator

# Set before importing the engine or opening any database.
os.environ["DO_NOT_TRACK"] = "1"
import relate  # noqa: E402

from . import bios, protection, rings
from .demo_data import DEFAULT_SEED, SOURCE, SCHEMA_VERSION, DemoData, make_demo
from .signals import (MANAGED_BY, SCORING_VERSION, SIGNALS, Observation, ScoredAccount,
                      analysis_metadata, as_of_time, score_account)
from .values import canonical, digest
from .x_api import LiveError

DEFAULT_DATABASE = Path("data/realcount-demo.rl")
REUSE_DATABASE = "Reuse your original --database argument for each command."


class DemoStoreError(ValueError):
    """Refused a destination or store that is unsafe for demo generation."""


def _require_store(path: Path) -> None:
    if not path.is_file():
        raise DemoStoreError(f"Database does not exist: {path}. Run realcount demo. {REUSE_DATABASE}")


@dataclass(frozen=True)
class DemoResult:
    path: Path
    action: str
    seed: int
    digest: str
    followers: int


@contextmanager
def _connect(path: Path, *, read_only: bool = True) -> Iterator[Any]:
    db = relate.connect(str(path), read_only=read_only)
    try:
        yield db
    finally:
        db.close()


def _destination(path: Path) -> Path:
    absolute = path.absolute()
    resolved = path.resolve()
    for candidate in (absolute, resolved):
        parts = [part.casefold() for part in candidate.parts]
        if any(parts[i:i + 2] == ["data", "live"] for i in range(len(parts) - 1)):
            raise DemoStoreError("Demo generation cannot write inside data/live.")
    if path.is_symlink() or any(parent.is_symlink() for parent in absolute.parents):
        raise DemoStoreError("Choose a destination without symbolic links.")
    if resolved.suffix.lower() != ".rl":
        raise DemoStoreError("A demo destination must be a single .rl file.")
    if resolved.exists() and not resolved.is_file():
        raise DemoStoreError("The destination is not a regular file.")
    return resolved


def _metadata(db: Any) -> dict[str, Any]:
    rows = list(db.execute("MATCH (m:DemoMeta) RETURN properties(m) AS metadata LIMIT 2"))
    if len(rows) != 1:
        raise DemoStoreError("Existing database is not an identified RealCount synthetic demo.")
    metadata = dict(rows[0]["metadata"])
    if (metadata.get("id") != SOURCE or metadata.get("provenance") != SOURCE
            or metadata.get("synthetic") is not True
            or metadata.get("schema_version") != SCHEMA_VERSION):
        raise DemoStoreError("Existing database is not a supported RealCount synthetic demo.")
    for statement in (
        "MATCH (n) WHERE coalesce(n.synthetic, false) <> true OR "
        "coalesce(n.provenance, '') <> $source RETURN count(n) AS foreign_items",
        "MATCH ()-[r]->() WHERE coalesce(r.synthetic, false) <> true OR "
        "coalesce(r.provenance, '') <> $source RETURN count(r) AS foreign_items",
    ):
        if db.execute(statement, {"source": SOURCE}).single()["foreign_items"]:
            raise DemoStoreError("Store contains data outside the synthetic demo; choose a new file.")
    return metadata


def _existing_metadata(path: Path) -> dict[str, Any]:
    try:
        with _connect(path) as db:
            return _metadata(db)
    except DemoStoreError:
        raise
    except Exception as exc:
        raise DemoStoreError("Existing file could not be identified safely; choose a new .rl file.") from exc


def _write_store(path: Path, data: DemoData) -> None:
    source = {"synthetic": True, "provenance": SOURCE}
    with _connect(path, read_only=False) as db:
        db.autocommit = False
        try:
            db.execute("CREATE (m:DemoMeta) SET m = $metadata", {"metadata": {
                **source, "id": SOURCE, "schema_version": SCHEMA_VERSION,
                "seed": data.seed, "reference_time": data.reference_time,
                "logical_digest": data.digest, "followers": len(data.accounts),
            }})
            db.execute("CREATE (m:Me) SET m = $me", {"me": {
                **source, "id": "synthetic-me", "username": "synthetic_creator",
                "name": "Synthetic creator",
            }})
            db.execute("UNWIND $rows AS r CREATE (s:Snapshot) SET s = r", {"rows": [
                {**source, "id": "synthetic-previous", "at": data.previous_snapshot_at},
                {**source, "id": "synthetic-current", "at": data.reference_time},
            ]})
            db.execute("CREATE CONSTRAINT account_id FOR (a:Account) REQUIRE a.id IS UNIQUE")
            db.execute("UNWIND $rows AS r CREATE (a:Account) SET a = r", {
                "rows": [asdict(account) for account in data.accounts],
            })
            db.execute("""MATCH (a:Account), (m:Me), (s:Snapshot {id: $current})
                CREATE (a)-[f:FOLLOWS]->(m) SET f = $source,
                    f.first_seen_snapshot = CASE WHEN a.id <= $previous_last
                        THEN $previous ELSE $current END
                CREATE (s)-[seen:SAW]->(a) SET seen = $source""", {
                "source": source, "current": "synthetic-current",
                "previous": "synthetic-previous", "previous_last": "synthetic-1900",
            })
            db.execute("""MATCH (a:Account), (s:Snapshot {id: $previous})
                WHERE a.id <= $previous_last CREATE (s)-[seen:SAW]->(a)
                SET seen = $source""", {"previous": "synthetic-previous",
                    "previous_last": "synthetic-1900", "source": source})
            db.execute("""MATCH (a:Account)
                MERGE (av:Avatar {hash:a.avatar}) SET av += $source
                CREATE (a)-[ha:HAS_AVATAR]->(av) SET ha = $source
                MERGE (c:Cohort {week:a.cohort}) SET c += $source
                CREATE (a)-[ci:CREATED_IN]->(c) SET ci = $source
                MERGE (w:FollowWave {window:a.wave}) SET w += $source,
                    w.kind = $wave_kind
                CREATE (a)-[ai:ARRIVED_IN]->(w) SET ai = $source""", {
                    "source": source, "wave_kind": "synthetic_observation_bucket",
                })
            db.execute("""MATCH (a:Account) WHERE a.pattern IS NOT NULL
                MERGE (p:Pattern {regex_id:a.pattern}) SET p += $source
                CREATE (a)-[r:HANDLE_SHAPE]->(p) SET r = $source""", {"source": source})
            db.execute("""UNWIND $rows AS r CREATE (p:Post) SET p = r
                WITH p MATCH (m:Me) CREATE (m)-[r:AUTHORED]->(p) SET r = $source""", {
                    "rows": [asdict(post) for post in data.posts], "source": source,
                })
            db.execute("""UNWIND $rows AS r
                MATCH (a:Account {id:r.account_id}), (p:Post {id:r.post_id})
                CREATE (a)-[e:ENGAGED]->(p) SET e = r""", {
                    "rows": [asdict(engagement) for engagement in data.engagements],
                })
            db.execute("""MATCH (a:Account), (m:Me) WHERE a.mutual = true
                CREATE (m)-[f:FOLLOWS]->(a) SET f = $source""", {"source": source})
            db.execute("""CREATE (l:Allowlist) SET l = $allowlist
                WITH l MATCH (a:Account) WHERE a.allowlisted = true
                CREATE (l)-[r:INCLUDES]->(a) SET r = $source""", {
                    "allowlist": {**source, "id": "synthetic-allowlist", "kind": "fixture"},
                    "source": source,
                })
            db.commit()
        except Exception:
            db.rollback()
            raise


def build_demo(path: Path = DEFAULT_DATABASE, *, seed: int = DEFAULT_SEED,
               rebuild: bool = False) -> DemoResult:
    """Reuse a matching demo; only explicitly rebuild identified synthetic data."""
    data = make_demo(seed)
    destination = _destination(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock = destination.with_suffix(destination.suffix + ".generate.lock")
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise DemoStoreError(f"Generation lock exists: {lock}. Check the other generator first.") from exc
    try:
        os.close(descriptor)
        original_hash = None
        if destination.exists():
            metadata = _existing_metadata(destination)
            original_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
            if not rebuild:
                if metadata.get("logical_digest") != data.digest:
                    raise DemoStoreError("Existing demo uses different inputs. Use --rebuild to replace this synthetic demo.")
                summary = inspect_store(destination)
                if summary["followers"] != len(data.accounts):
                    raise DemoStoreError("Existing demo count changed. Use --rebuild to restore the synthetic fixtures.")
                return DemoResult(destination, "reused", seed, data.digest, summary["followers"])
        with tempfile.TemporaryDirectory(prefix=".realcount-", dir=destination.parent) as folder:
            staging = Path(folder) / "demo.rl"
            _write_store(staging, data)
            summary = inspect_store(staging)
            if summary["followers"] != len(data.accounts):
                raise DemoStoreError("Generated store failed its follower-count check.")
            if destination.exists():
                if original_hash is None or hashlib.sha256(destination.read_bytes()).hexdigest() != original_hash:
                    raise DemoStoreError("Destination changed during generation; it was left untouched.")
                _existing_metadata(destination)
            elif original_hash is not None:
                raise DemoStoreError("Destination disappeared during generation; replacement was cancelled.")
            os.replace(staging, destination)
        return DemoResult(destination, "rebuilt" if original_hash else "created", seed, data.digest, len(data.accounts))
    finally:
        lock.unlink()


def inspect_store(path: Path = DEFAULT_DATABASE) -> dict[str, Any]:
    """Read demo counts and provenance without creating or changing a store."""
    _require_store(path)
    with _connect(path) as db:
        metadata = _metadata(db)
        summary: dict[str, Any] = {"metadata": metadata}
        counts = {
            "followers": "MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN count(DISTINCT a) AS n",
            "accounts": "MATCH (:Account) RETURN count(*) AS n",
            "engaged_fans": "MATCH (a:Account)-[:ENGAGED]->(:Post) RETURN count(DISTINCT a) AS n",
            "engagements": "MATCH ()-[:ENGAGED]->() RETURN count(*) AS n",
            "suspicious_looking_fans": "MATCH (a:Account)-[:ENGAGED]->(:Post) WHERE a.suspicious_looking_fan = true RETURN count(DISTINCT a) AS n",
            "mutuals": "MATCH (m:Me)-[:FOLLOWS]->(a:Account)-[:FOLLOWS]->(m) RETURN count(*) AS n",
            "verified": "MATCH (a:Account) WHERE a.verified = true RETURN count(*) AS n",
            "allowlisted": "MATCH (:Allowlist)-[:INCLUDES]->(:Account) RETURN count(*) AS n",
            "unknown_last_post": "MATCH (a:Account) WHERE a.last_post_at IS NULL RETURN count(*) AS n",
            "computed_results": "MATCH (n) WHERE n:Ring OR n:Signal OR n:Rule RETURN count(*) AS n",
        }
        for name, query in counts.items():
            summary[name] = db.execute(query).single()["n"]
        summary["composition"] = {row["kind"]: row["n"] for row in db.execute(
            "MATCH (a:Account) RETURN a.fixture_kind AS kind, count(*) AS n ORDER BY kind")}
        summary["planted_groups"] = {row["group"]: row["n"] for row in db.execute(
            "MATCH (a:Account) WHERE a.planted_group IS NOT NULL "
            "RETURN a.planted_group AS group, count(*) AS n ORDER BY group")}
        summary["snapshots"] = {row["id"]: row["n"] for row in db.execute(
            "MATCH (s:Snapshot)-[:SAW]->(:Account) RETURN s.id AS id, count(*) AS n ORDER BY id")}
        summary["relationships"] = {row["kind"]: row["n"] for row in db.execute(
            "MATCH ()-[r]->() RETURN type(r) AS kind, count(*) AS n ORDER BY kind")}
        return summary


def read_account(path: Path, account_id: str) -> dict[str, Any]:
    """Read one fixture and its outgoing evidence for tests and future displays."""
    _require_store(path)
    with _connect(path) as db:
        row = db.execute("MATCH (a:Account {id:$id}) RETURN properties(a) AS account LIMIT 1",
                         {"id": account_id}).single()
        edges = [dict(item) for item in db.execute(
            "MATCH (a:Account {id:$id})-[r]->(n) RETURN type(r) AS kind, "
            "properties(r) AS properties, labels(n) AS target_labels, properties(n) AS target",
            {"id": account_id})]
        return {"account": dict(row["account"]), "edges": edges}


class AnalysisError(DemoStoreError):
    """Scoring is missing, stale or incomplete; the report must not publish it."""


class PrerequisiteError(AnalysisError):
    """Refresh a source analysis before scoring."""


def _check_me(db: Any) -> None:
    owners = list(db.execute("MATCH (m:Me) RETURN m.id AS id LIMIT 2"))
    if len(owners) != 1 or owners[0]["id"] != "synthetic-me":
        raise DemoStoreError("Analysis requires exactly one identified synthetic Me node.")


BIO_TAG = {"managed_by": bios.OWNER, "analysis_version": bios.VERSION,
           "synthetic": True, "provenance": SOURCE}
BIO_FIELDS = set(BIO_TAG) | {"id", "variants", "size", "intersection", "union", "min_similarity"}
BIO_EDGE_FIELDS = set(BIO_TAG) | {"normalized", "token_count", "min_similarity"}
BIO_RECOVERY = f"Run realcount bios, then realcount cluster, realcount protect and realcount score. {REUSE_DATABASE}"
BIO_INDEX = "realcount_bio_text"
SEARCH_LIMIT = 100


def _bio_index(db: Any) -> bool:
    indexes = [r for r in db.execute("SHOW INDEXES") if r["name"] == BIO_INDEX]
    if not indexes:
        return False
    expected = {"type": "FULLTEXT", "entityType": "NODE", "labelsOrTypes": ["Account"], "properties": ["bio"],
                "state": "ONLINE"}
    if len(indexes) != 1 or any(indexes[0][key] != value for key, value in expected.items()):
        raise DemoStoreError(f"Index {BIO_INDEX} is incompatible. Resolve its name or definition first. {BIO_RECOVERY}")
    return True


def _bio_expected(db: Any, demo_meta: dict):
    _check_me(db)
    if demo_meta.get("bio_owner", bios.OWNER) != bios.OWNER:
        raise DemoStoreError("The bio evidence marker belongs to another owner.")
    raw = {}
    for row in db.execute("MATCH (:Me)<-[:FOLLOWS]-(a:Account) WITH DISTINCT a RETURN a.id AS id,a.bio AS bio"):
        identity = row["id"]
        if not isinstance(identity, str) or not identity.strip() or identity in raw:
            raise DemoStoreError("Current followers must have unique nonblank string ids.")
        raw[identity] = row["bio"]
    counts, templates = bios.analyze(raw)
    nodes, edges = [], []
    for template in templates:
        similarity = template.intersection / template.union
        nodes.append({**BIO_TAG, "id": template.id, "size": len(template.members),
                      "variants": list(template.variants), "intersection": template.intersection,
                      "union": template.union, "min_similarity": similarity})
        for member in template.members:
            tokens = bios.observe(raw[member]).tokens
            edges.append({"id": member, "template": template.id,
                          "properties": {**BIO_TAG, "normalized": " ".join(tokens),
                                         "token_count": len(tokens), "min_similarity": similarity}})
    output = {"nodes": nodes, "edges": edges}
    meta = {**BIO_TAG, "version": bios.VERSION, "denominator": len(raw), "threshold": bios.THRESHOLD,
            "min_tokens": bios.MIN_TOKENS, "coverage": counts, "input_digest": digest(raw),
            "result_digest": _rows_digest(output), "template_count": len(nodes), "membership_count": len(edges)}
    return output, meta


def _bio_edges(db: Any):
    return db.execute("MATCH (a)-[e:BIO_TEMPLATE {managed_by:$owner}]->(t) RETURN "
                      "CASE WHEN a:Account AND EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } THEN a.id END AS id,"
                      "CASE WHEN t:Template AND t.managed_by=$owner THEN t.id END AS template,"
                      "properties(e) AS properties, elementId(e) AS edge,elementId(t) AS target ORDER BY edge",
                      {"owner": bios.OWNER})


def _bio_current(db: Any, demo_meta: dict, meta: dict) -> bool:
    params = {"owner": bios.OWNER}
    records = [_owned(r["m"], meta.keys()) for r in db.execute(
        "MATCH (m:BioAnalysis {managed_by:$owner}) RETURN properties(m) AS m", params)]
    nodes = [_owned(r["t"], BIO_FIELDS) for r in db.execute(
        "MATCH (t:Template {managed_by:$owner}) RETURN properties(t) AS t", params)]
    edges = [{"id": r["id"], "template": r["template"], "properties": _owned(r["properties"], BIO_EDGE_FIELDS)}
             for r in _bio_edges(db)]
    stored_meta = {**meta, "coverage": canonical(meta["coverage"])}
    return (demo_meta.get("bio_owner") == bios.OWNER and canonical(records) == canonical([stored_meta])
            and _rows_digest({"nodes": nodes, "edges": edges}) == meta["result_digest"])


def _bio_changes(db: Any, output: dict, meta: dict):
    params = {"owner": bios.OWNER}
    if db.execute("MATCH (t:Template) WHERE t.id IN $ids AND coalesce(t.managed_by,'') <> $owner "
                  "RETURN count(t) AS n", {**params, "ids": [r["id"] for r in output["nodes"]]}).single()["n"]:
        raise DemoStoreError("A computed Template id belongs to another owner.")
    existing = list(_bio_edges(db))
    preferred = dict.fromkeys((r["target"] for r in existing), 1)
    preferred.update({r["target"]: 2 for r in existing if r["properties"].keys() - BIO_EDGE_FIELDS})
    obsolete = _obsolete_nodes(db, "Template", output["nodes"], BIO_FIELDS, bios.OWNER,
                               "BIO_TEMPLATE", "running bios", key="id", preferred=preferred)
    obsolete.extend(_obsolete_nodes(db, "BioAnalysis", [meta], set(meta), bios.OWNER,
                                    "BIO_TEMPLATE", "running bios"))
    return obsolete, _edge_changes(existing, output["edges"], obsolete, "template", BIO_EDGE_FIELDS,
                                   "BIO_TEMPLATE", "bios")


def _persist_bios(db: Any, output: dict, meta: dict) -> None:
    params = {"owner": bios.OWNER}
    obsolete, changes = _bio_changes(db, output, meta)
    missing = _apply_edge_changes(db, changes, "BIO_TEMPLATE", bios.OWNER)
    db.execute("MATCH (n) WHERE elementId(n) IN $obsolete DELETE n", {"obsolete": obsolete})
    db.execute("UNWIND $rows AS row MERGE (t:Template {id:row.id,managed_by:$owner}) SET t += row",
               {**params, "rows": output["nodes"]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.id}), (t:Template {id:row.template,managed_by:$owner}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } CREATE (a)-[e:BIO_TEMPLATE]->(t) SET e=row.properties",
               {**params, "rows": missing})
    db.execute("MERGE (m:BioAnalysis {managed_by:$owner}) SET m += $meta",
               {**params, "meta": {**meta, "coverage": canonical(meta["coverage"])}})
    db.execute("MATCH (d:DemoMeta) SET d.bio_owner=$owner", params)


def bios_store(path: Path = DEFAULT_DATABASE) -> dict:
    """Refresh bio evidence for current followers of the synthetic owner."""
    destination = _destination(path)
    _require_store(destination)
    with _connect(destination) as db:
        demo_meta = _metadata(db)
        output, meta = _bio_expected(db, demo_meta)
        if _bio_index(db) and _bio_current(db, demo_meta, meta):
            return {"action": "unchanged", **meta}
        _bio_changes(db, output, meta)
    with _connect(destination, read_only=False) as db:
        db.autocommit = False
        try:
            demo_meta = _metadata(db)
            output, meta = _bio_expected(db, demo_meta)
            indexed = _bio_index(db)
            if indexed and _bio_current(db, demo_meta, meta):
                db.rollback()
                return {"action": "unchanged", **meta}
            _persist_bios(db, output, meta)
            if not indexed:
                db.execute(f"CREATE FULLTEXT INDEX {BIO_INDEX} FOR (a:Account) ON EACH [a.bio]")
            if not _bio_index(db) or not _bio_current(db, _metadata(db), meta):
                raise AnalysisError("Stored bio evidence failed verification.")
            db.commit()
            return {"action": "computed", **meta}
        except Exception:
            db.rollback()
            raise


def _read_bios(db: Any, demo_meta: dict, *, required: bool = True):
    if not required and "bio_owner" not in demo_meta:
        params = {"owner": bios.OWNER}
        if not any(db.execute(q, params).single()["n"] for q in (
            "MATCH (n:BioAnalysis {managed_by:$owner}) RETURN count(n) AS n",
            "MATCH (n:Template {managed_by:$owner}) RETURN count(n) AS n",
            "MATCH ()-[r:BIO_TEMPLATE {managed_by:$owner}]->() RETURN count(r) AS n",
        )) and not _bio_index(db):
            return None
    if not _bio_index(db):
        raise PrerequisiteError(f"Bio index {BIO_INDEX} is missing. {BIO_RECOVERY}")
    try:
        output, meta = _bio_expected(db, demo_meta)
    except DemoStoreError as exc:
        raise PrerequisiteError(f"{exc} {BIO_RECOVERY}") from exc
    if not _bio_current(db, demo_meta, meta):
        raise PrerequisiteError(f"Bio evidence is incomplete or stale. {BIO_RECOVERY}")
    return output, meta


def search_bios(path: Path, query: str, limit: int = 10) -> dict:
    """Retrieve original bio text from a verified, read-only follower index."""
    _require_store(path)
    if not isinstance(query, str) or not query.strip():
        raise DemoStoreError("The bio search query must contain text.")
    if type(limit) is not int or not 1 <= limit <= SEARCH_LIMIT:
        raise DemoStoreError(f"Search limit must be an integer from 1 to {SEARCH_LIMIT}.")
    with _connect(_destination(path)) as db:
        _, meta = _read_bios(db, _metadata(db))
        # Include every current candidate before breaking relevance ties by account id.
        params = {"query": query, "pool": max(1, meta["denominator"]), "limit": limit}
        try:
            hits = [dict(r) for r in db.execute(
                f"MATCH (:Me)<-[:FOLLOWS]-(a:Account) SEARCH a IN (FULLTEXT INDEX {BIO_INDEX} "
                "FOR $query LIMIT $pool) SCORE AS relevance WITH a,relevance WHERE a.bio IS TYPED STRING NOT NULL "
                "RETURN DISTINCT a.id AS id,a.username AS username,"
                "a.bio AS bio,relevance AS score ORDER BY score DESC,id LIMIT $limit", params)]
        except relate.DatabaseError as exc:
            raise DemoStoreError(f"Bio search query failed: {exc}") from exc
        return {"query": query, "limit": limit, "results": hits}


def _analysis_inputs(db: Any, metadata: dict[str, Any], clusters: rings.Analysis | None
                     ) -> tuple[ScoredAccount, ...]:
    _check_me(db)
    protections: dict[str, list[str]] = {}
    for row in db.execute("MATCH (a:Account)-[:FOLLOWS]->(:Me) "
                          "WITH DISTINCT a MATCH (a)-[p:PROTECTED_BY]->(rule) "
                          "RETURN DISTINCT a.id AS id, properties(rule) AS rule, labels(rule) AS labels, "
                          "elementId(rule) AS target, properties(p) AS edge"):
        if row["edge"].get("managed_by") == protection.OWNER:
            proof = {"rule": _owned(row["rule"], RULE_FIELDS), "edge": _owned(row["edge"], PROTECTION_EDGE_FIELDS),
                     "labels": ["Rule"]}
        else:
            proof = {key: row[key] for key in ("rule", "edge", "labels", "target")}
        protections.setdefault(row["id"], []).append(canonical(proof))
    memberships: dict[str, list[str]] = {}
    for ring in clusters.rings if clusters else ():
        for member in ring.members:
            memberships.setdefault(member, []).append(ring.id)
    rows = list(db.execute("MATCH (a:Account)-[:FOLLOWS]->(:Me) "
                           "RETURN DISTINCT elementId(a) AS node_id, properties(a) AS account"))
    try:
        as_of = as_of_time(metadata.get("reference_time"))
        observed = [Observation.from_properties(dict(row["account"]),
                    tuple(protections.get(row["account"].get("id"), [])),
                    tuple(memberships.get(row["account"].get("id"), []))) for row in rows]
    except ValueError as exc:
        raise DemoStoreError(str(exc)) from exc
    if len({a.id for a in observed}) != len(observed):
        raise DemoStoreError("Follower ids must be unique.")
    return tuple(score_account(a, as_of) for a in sorted(observed, key=lambda a: a.id))


def _account_analysis(account: ScoredAccount) -> dict[str, object]:
    return {"score": account.score, "tier": account.tier, "analysis_owner": MANAGED_BY,
            "analysis_version": SCORING_VERSION, "activity_status": account.activity,
            "analysis_input_digest": digest(account.observation),
            "analysis_dimensions": canonical(account.dimensions)}


def _signal_rows() -> list[dict[str, object]]:
    return [{**asdict(signal), "managed_by": MANAGED_BY, "synthetic": True, "provenance": SOURCE}
            for signal in SIGNALS]


def _flag_rows(accounts: tuple[ScoredAccount, ...]) -> list[dict[str, object]]:
    return [{"id": a.observation.id, "code": f.code, "properties": {
                "weight": f.weight, "evidence": canonical(f.evidence), "managed_by": MANAGED_BY,
                "synthetic": True, "provenance": SOURCE}}
            for a in accounts for f in a.flags]


def _analysis_meta(accounts: tuple[ScoredAccount, ...], reference_time: str) -> dict[str, object]:
    return {**analysis_metadata(accounts, reference_time), "synthetic": True, "provenance": SOURCE}


def _check_analysis(db: Any, accounts: tuple[ScoredAccount, ...], expected: dict[str, object]) -> None:
    """Validate persisted results as well as inputs; a digest alone cannot catch partial writes."""
    stale = "Stored score records differ from the current analysis."
    params = {"owner": MANAGED_BY}
    metadata = [{key: r["metadata"].get(key) for key in expected} for r in db.execute(
        "MATCH (m:AnalysisMeta {managed_by:$owner}) RETURN properties(m) AS metadata", params)]
    if canonical(metadata) != canonical([expected]):
        raise AnalysisError(stale)
    stored_accounts = [dict(r["account"]) if r["current"] else {} for r in db.execute(
        "MATCH (a:Account {analysis_owner:$owner}) RETURN properties(a) AS account, "
        "EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } AS current", params)]
    expected_accounts = [{"id": a.observation.id, **_account_analysis(a)} for a in accounts]
    fields = ("id", "score", "tier", "analysis_owner", "analysis_version", "activity_status",
              "analysis_input_digest", "analysis_dimensions")
    actual_accounts = [{key: a.get(key) for key in fields} for a in stored_accounts]
    definitions = _signal_rows()
    signals = [{key: r["signal"].get(key) for key in definitions[0]} for r in db.execute(
        "MATCH (s:Signal {managed_by:$owner}) RETURN properties(s) AS signal", params)]
    flags = [dict(r) for r in db.execute(
        "MATCH (a)-[f:FLAGGED {managed_by:$owner}]->(s) "
        "RETURN CASE WHEN a:Account AND EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } THEN a.id END AS id, "
        "CASE WHEN s:Signal AND s.managed_by=$owner THEN s.code END AS code, properties(f) AS properties", params)]
    for actual, wanted in ((actual_accounts, expected_accounts), (signals, definitions),
                           (flags, _flag_rows(accounts))):
        if sorted(map(canonical, actual)) != sorted(map(canonical, wanted)):
            raise AnalysisError(stale)


def _obsolete_nodes(db: Any, label: str, definitions: list[dict], fields: set[str],
                    owner: str, edge_type: str, operation: str, *, key: str = "code",
                    preferred: dict[str, int] | None = None) -> list[str]:
    """Keep one physical node per definition, preferring nodes that carry other data."""
    wanted = {row.get(key) for row in definitions}
    records = []
    for row in db.execute(
        f"MATCH (n:{label} {{managed_by:$owner}}) RETURN properties(n) AS props, labels(n) AS labels, "
        "elementId(n) AS node, EXISTS { MATCH (n)-[r]-() "
        "WHERE coalesce(r.managed_by,'') <> $owner OR type(r) <> $edge_type } AS referenced",
        {"owner": owner, "edge_type": edge_type},
    ):
        properties = row["props"]
        extra = sorted(properties.keys() - fields)
        labels = sorted(set(row["labels"]) - {label})
        conflicts = []
        if row["referenced"]:
            conflicts.append("external reference")
        if extra:
            conflicts.append("additional properties " + ", ".join(extra))
        if labels:
            conflicts.append("additional labels " + ", ".join(labels))
        code = properties.get(key) if key in fields else None
        records.append((row["node"], code, conflicts))

    obsolete = []
    priority = preferred or {}
    for node, code, conflicts in sorted(records, key=lambda r: (not r[2], -priority.get(r[0], 0), r[0])):
        if (isinstance(code, str) or key not in fields) and code in wanted:
            wanted.remove(code)
        elif conflicts:
            detail = ", ".join(conflicts)
            raise DemoStoreError(f"Cannot retire {label} {code!r} ({node}): {detail}. "
                                 f"Move its independent data or links to a record you want to keep before {operation}.")
        else:
            obsolete.append(node)
    return obsolete


def _persist_analysis(db: Any, accounts: tuple[ScoredAccount, ...], metadata: dict[str, object]) -> None:
    """Replace only this scorer's derived fields and edges, within the caller's transaction."""
    params = {"owner": MANAGED_BY}
    definitions = _signal_rows()
    obsolete = _obsolete_nodes(db, "Signal", definitions, set(definitions[0]), MANAGED_BY, "FLAGGED", "scoring")
    obsolete.extend(_obsolete_nodes(db, "AnalysisMeta", [metadata], set(metadata), MANAGED_BY, "FLAGGED", "scoring"))
    for row in db.execute("MATCH ()-[f:FLAGGED {managed_by:$owner}]->() RETURN keys(f) AS fields, "
                          "elementId(f) AS edge", params):
        extra = set(row["fields"]) - {"weight", "evidence", "managed_by", "synthetic", "provenance"}
        if extra:
            raise DemoStoreError(f"Managed FLAGGED edge {row['edge']} has additional properties: "
                                 f"{', '.join(sorted(extra))}. Move these properties before scoring.")
    db.execute("MATCH ()-[f:FLAGGED {managed_by:$owner}]->() DELETE f", params)
    db.execute("MATCH (n) WHERE elementId(n) IN $obsolete DELETE n", {"obsolete": obsolete})
    db.execute("MATCH (a:Account {analysis_owner:$owner}) "
               "REMOVE a.score, a.tier, a.analysis_owner, a.analysis_version, "
               "a.activity_status, a.analysis_input_digest, a.analysis_dimensions", params)
    db.execute("UNWIND $rows AS row MERGE (s:Signal {managed_by:$owner, code:row.code}) "
               "SET s += row", {**params, "rows": definitions})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.id}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } SET a += row.properties", {
        "rows": [{"id": a.observation.id, "properties": _account_analysis(a)} for a in accounts]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.id}), "
               "(s:Signal {managed_by:$owner, code:row.code}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } "
               "CREATE (a)-[f:FLAGGED]->(s) SET f = row.properties", {**params, "rows": _flag_rows(accounts)})
    db.execute("MERGE (m:AnalysisMeta {managed_by:$owner}) SET m += $metadata", {**params, "metadata": metadata})


def score_store(path: Path = DEFAULT_DATABASE) -> dict[str, object]:
    """Score the current followers of an identified all-synthetic demo, atomically."""
    destination = _destination(path)
    _require_store(destination)
    try:
        _, metadata = read_analysis(destination)
        return {"action": "unchanged", **metadata}
    except PrerequisiteError:
        raise
    except AnalysisError:
        pass
    return _score_transaction(destination)


def _score_transaction(path: Path) -> dict[str, object]:
    with _connect(path, read_only=False) as db:
        db.autocommit = False
        try:
            demo_metadata = _metadata(db)
            clusters, _ = _read_context(db, demo_metadata)
            _read_protection(db, demo_metadata)
            accounts = _analysis_inputs(db, demo_metadata, clusters)
            metadata = _analysis_meta(accounts, demo_metadata["reference_time"])
            try:
                _check_analysis(db, accounts, metadata)
            except AnalysisError:
                pass
            else:
                db.rollback()
                return {"action": "unchanged", **metadata}
            _persist_analysis(db, accounts, metadata)
            _check_analysis(db, accounts, metadata)
            db.commit()
            return {"action": "scored", **metadata}
        except Exception:
            db.rollback()
            raise


def read_analysis(path: Path = DEFAULT_DATABASE) -> tuple[tuple[ScoredAccount, ...], dict[str, object]]:
    """Open read-only, verify freshness and completeness, then expose the persisted analysis."""
    _require_store(path)
    with _connect(path) as db:
        meta = _metadata(db)
        clusters, _ = _read_context(db, meta)
        _read_protection(db, meta)
        return _read_scores(db, meta, clusters)


def _read_scores(db: Any, demo_metadata: dict[str, Any], clusters: rings.Analysis | None
                 ) -> tuple[tuple[ScoredAccount, ...], dict[str, object]]:
    accounts = _analysis_inputs(db, demo_metadata, clusters)
    metadata = _analysis_meta(accounts, demo_metadata["reference_time"])
    try:
        _check_analysis(db, accounts, metadata)
    except AnalysisError as exc:
        raise AnalysisError("Stored scores are incomplete or stale. "
                            f"Run realcount score. {REUSE_DATABASE}") from exc
    return accounts, metadata


def _cluster_inputs(db: Any) -> rings.Analysis:
    _check_me(db)
    ids = [r["id"] for r in db.execute("MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a "
                                      "RETURN a.id AS id")]
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(ids) != len(set(ids)):
        raise DemoStoreError("Current followers must have unique nonblank string ids.")
    neighbors = []
    # Each group of followers comes from one physical target node. Only schema constants enter Cypher.
    for relation, (label, key) in rings.FAMILIES.items():
        owned = "WHERE edge.managed_by=$owner AND n.managed_by=$owner " if relation == "BIO_TEMPLATE" else ""
        query = (f"MATCH (:Me)<-[:FOLLOWS]-(a:Account)-[edge:{relation}]->(n:{label}) {owned}"
                 f"WITH n, collect(DISTINCT a.id) AS members RETURN n.{key} AS value, members")
        for row in db.execute(query, {"owner": bios.OWNER}):
            value = row["value"]
            if isinstance(value, str) and value.strip():
                neighbors.append(rings.Neighborhood(rings.Feature(relation, value), tuple(row["members"])))
    return rings.analyze(ids, neighbors)


CLUSTER_TAG = {"managed_by": rings.OWNER, "analysis_version": rings.VERSION,
               "synthetic": True, "provenance": SOURCE}


def _cluster_rows(analysis: rings.Analysis) -> dict[str, list[dict]]:
    return {
        "pairs": [{"left": p.left, "right": p.right, "properties": {
            **CLUSTER_TAG, "family_count": p.family_count,
            "shared": canonical([f.evidence() for f in p.shared])}} for p in analysis.pairs],
        "groups": [{**CLUSTER_TAG, "id": r.id, "size": len(r.members), "pair_count": r.pair_count,
                    "strength": r.strength,
                    "support": canonical([{**f.evidence(), "pair_count": n} for f, n in r.support])}
                   for r in analysis.rings],
        "memberships": [{"member": member, "ring": r.id, "properties": CLUSTER_TAG}
                        for r in analysis.rings for member in r.members],
    }


def _rows_digest(rows: dict[str, list[dict]]) -> str:
    return digest({key: sorted(map(canonical, values)) for key, values in rows.items()})


def _cluster_metadata(analysis: rings.Analysis, as_of: object, result_digest: str) -> dict:
    try:
        as_of_time(as_of)
    except ValueError as exc:
        raise DemoStoreError(str(exc)) from exc
    return {**CLUSTER_TAG, "version": rings.VERSION, "as_of": as_of,
            "min_families": rings.MIN_FAMILIES, "min_group_size": rings.MIN_GROUP_SIZE,
            "families": canonical(rings.FAMILIES), "input_digest": analysis.input_digest,
            "result_digest": result_digest, "denominator": analysis.denominator,
            "group_count": len(analysis.rings), "pair_count": len(analysis.pairs)}


def _stored_clusters(db: Any) -> dict[str, list[dict]]:
    # Returning null for a bad endpoint keeps the row visible to the completeness check.
    current_a = "a:Account AND EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) }"
    current_b = "b:Account AND EXISTS { MATCH (b)-[:FOLLOWS]->(:Me) }"
    queries = {
        "pairs": "MATCH (a)-[r:LOOKS_LIKE {managed_by:$owner}]->(b) "
                 f"RETURN CASE WHEN {current_a} THEN a.id END AS left, "
                 f"CASE WHEN {current_b} THEN b.id END AS right, properties(r) AS properties",
        "groups": "MATCH (r:Ring {managed_by:$owner}) RETURN properties(r) AS properties",
        "memberships": "MATCH (a)-[m:MEMBER_OF {managed_by:$owner}]->(r) "
                       f"RETURN CASE WHEN {current_a} THEN a.id END AS member, "
                       "CASE WHEN r:Ring AND r.managed_by=$owner THEN r.id END AS ring, "
                       "properties(m) AS properties",
    }
    stored = {key: [dict(row) for row in db.execute(query, {"owner": rings.OWNER})]
              for key, query in queries.items()}
    stored["groups"] = [row["properties"] for row in stored["groups"]]
    return stored


def _cluster_meta_rows(db: Any) -> list[dict]:
    return [dict(r["meta"]) for r in db.execute(
        "MATCH (m:ClusterMeta {managed_by:$owner}) RETURN properties(m) AS meta", {"owner": rings.OWNER})]


def _cluster_current(db: Any, demo_meta: dict, expected: dict) -> bool:
    return (demo_meta.get("cluster_owner") == rings.OWNER
            and canonical(_cluster_meta_rows(db)) == canonical([expected])
            and _rows_digest(_stored_clusters(db)) == expected["result_digest"])


def _persist_clusters(db: Any, output: dict[str, list[dict]], meta: dict) -> None:
    params = {"owner": rings.OWNER, "ids": [r["id"] for r in output["groups"]]}
    if db.execute("MATCH (r:Ring) WHERE r.id IN $ids AND coalesce(r.managed_by,'') <> $owner "
                  "RETURN count(r) AS n", params).single()["n"]:
        raise DemoStoreError("A computed Ring id belongs to another owner.")
    keep = set(params["ids"])
    obsolete = []
    for row in db.execute("MATCH (r:Ring {managed_by:$owner}) RETURN r.id AS id, elementId(r) AS physical "
                          "ORDER BY physical", params):
        if row["id"] in keep:
            keep.remove(row["id"])
        else:
            obsolete.append(row["physical"])
    meta_ids = [row["id"] for row in db.execute(
        "MATCH (m:ClusterMeta {managed_by:$owner}) RETURN elementId(m) AS id ORDER BY id", params)]
    obsolete.extend(meta_ids[1:])
    params["obsolete"] = obsolete
    if db.execute("MATCH (n)-[ref]-() WHERE elementId(n) IN $obsolete "
                  "AND (coalesce(ref.managed_by,'') <> $owner OR NOT type(ref) IN ['LOOKS_LIKE','MEMBER_OF']) "
                  "RETURN count(ref) AS n", params).single()["n"]:
        raise DemoStoreError("An obsolete group record has an external reference. Its links were preserved.")
    db.execute("MATCH ()-[r:LOOKS_LIKE|MEMBER_OF]->() WHERE r.managed_by=$owner DELETE r", params)
    db.execute("MATCH (n) WHERE elementId(n) IN $obsolete DELETE n", params)
    db.execute("UNWIND $rows AS row MERGE (r:Ring {id:row.id,managed_by:$owner}) SET r=row",
               {**params, "rows": output["groups"]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.left}), (b:Account {id:row.right}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } AND EXISTS { MATCH (b)-[:FOLLOWS]->(:Me) } "
               "CREATE (a)-[r:LOOKS_LIKE]->(b) SET r=row.properties", {"rows": output["pairs"]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.member}), (r:Ring {id:row.ring,managed_by:$owner}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } CREATE (a)-[m:MEMBER_OF]->(r) "
               "SET m=row.properties", {**params, "rows": output["memberships"]})
    db.execute("MERGE (m:ClusterMeta {managed_by:$owner}) SET m=$meta", {**params, "meta": meta})
    db.execute("MATCH (d:DemoMeta) SET d.cluster_owner=$owner", params)


def _expected_clusters(db: Any, demo_meta: dict) -> tuple[rings.Analysis, dict[str, list[dict]], dict]:
    if demo_meta.get("cluster_owner", rings.OWNER) != rings.OWNER:
        raise DemoStoreError("The cluster marker belongs to another owner.")
    analysis = _cluster_inputs(db)
    output = _cluster_rows(analysis)
    meta = _cluster_metadata(analysis, demo_meta.get("reference_time"), _rows_digest(output))
    return analysis, output, meta


def cluster_store(path: Path = DEFAULT_DATABASE) -> dict[str, object]:
    """Preflight read-only, then recheck and replace the owned analysis in a transaction."""
    destination = _destination(path)
    _require_store(destination)
    with _connect(destination) as db:
        demo_meta = _metadata(db)
        _read_bios(db, demo_meta)
        _, _, meta = _expected_clusters(db, demo_meta)
        if _cluster_current(db, demo_meta, meta):
            return {"action": "unchanged", **meta}
    with _connect(destination, read_only=False) as db:
        db.autocommit = False
        try:
            demo_meta = _metadata(db)
            _read_bios(db, demo_meta)
            _, output, meta = _expected_clusters(db, demo_meta)
            if _cluster_current(db, demo_meta, meta):
                db.rollback()
                return {"action": "unchanged", **meta}
            _persist_clusters(db, output, meta)
            if not _cluster_current(db, _metadata(db), meta):
                raise AnalysisError("Stored group analysis failed verification.")
            db.commit()
            return {"action": "clustered", **meta}
        except Exception:
            db.rollback()
            raise


def _read_context(db: Any, demo_meta: dict):
    has_clusters = "cluster_owner" in demo_meta or _cluster_meta_rows(db) or any(_stored_clusters(db).values())
    bio = _read_bios(db, demo_meta, required=bool(has_clusters))
    if not has_clusters:
        return None, bio
    try:
        analysis, _, meta = _expected_clusters(db, demo_meta)
    except DemoStoreError as exc:
        raise PrerequisiteError(f"{exc} Correct the input and run realcount cluster. {REUSE_DATABASE}") from exc
    if not _cluster_current(db, demo_meta, meta):
        raise PrerequisiteError("Group analysis is incomplete or stale. Run realcount cluster first. "
                                f"Follow it with realcount protect and finish with realcount score. {REUSE_DATABASE}")
    return analysis, bio


def read_report_inputs(path: Path = DEFAULT_DATABASE
                       ) -> tuple[tuple[ScoredAccount, ...], dict[str, object], rings.Analysis | None]:
    """Read and verify both analyses against the same synthetic store."""
    _require_store(path)
    with _connect(_destination(path)) as db:
        demo_meta = _metadata(db)
        analysis, bio = _read_context(db, demo_meta)
        _read_protection(db, demo_meta)
        accounts, scoring = _read_scores(db, demo_meta, analysis)
        return accounts, {**scoring, "bios": bio[1] if bio else None}, analysis


PROTECT_TAG = {"managed_by": protection.OWNER, "analysis_version": protection.VERSION,
               "synthetic": True, "provenance": SOURCE}
RULE_FIELDS = set(PROTECT_TAG) | {"code", "label"}
PROTECTION_EDGE_FIELDS = set(PROTECT_TAG) | {"evidence"}
PROTECTION_META_FIELDS = set(PROTECT_TAG) | {"version", "as_of", "input_digest", "result_digest",
                                             "account_count", "reason_count"}


def _owned(properties: dict, fields: set[str]) -> dict:
    return {key: properties[key] for key in fields if key in properties}


def _protection_inputs(db: Any, demo_meta: dict) -> protection.Protection:
    _check_me(db)
    try:
        as_of = as_of_time(demo_meta.get("reference_time"))
    except ValueError as exc:
        raise DemoStoreError(str(exc)) from exc
    if demo_meta.get("protection_owner", protection.OWNER) != protection.OWNER:
        raise DemoStoreError("The protection marker belongs to another owner.")
    followers = list(db.execute("MATCH (:Me)<-[:FOLLOWS]-(a:Account) WITH DISTINCT a "
                                "RETURN a.id AS id, a.verified AS verified"))
    ids = [r["id"] for r in followers]
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(ids) != len(set(ids)):
        raise DemoStoreError("Current followers must have unique nonblank string ids.")
    queries = (
        "MATCH (m:Me)<-[:FOLLOWS]-(a:Account)-[e:ENGAGED]->(p) "
        "RETURN DISTINCT a.id AS id, m.id AS owner, p.id AS post, elementId(p) AS post_node, "
        "labels(p) AS target_labels, p.created_at AS post_created_at, "
        "a.created_at AS account_created_at, e.kind AS kind, e.at AS at, "
        "EXISTS { MATCH (m)-[:AUTHORED]->(p) } AS owner_authored",
        "MATCH (m:Me)-[:FOLLOWS]->(a:Account)-[:FOLLOWS]->(m) RETURN DISTINCT a.id AS id, m.id AS owner",
        "MATCH (:Me)<-[:FOLLOWS]-(a:Account)<-[:INCLUDES]-(l:Allowlist) RETURN DISTINCT "
        "a.id AS id, l.id AS allowlist, elementId(l) AS allowlist_node",
    )
    events, mutuals, inclusions = (sorted((dict(r) for r in db.execute(q)), key=canonical) for q in queries)
    return protection.derive(followers, events, mutuals, inclusions, as_of)


def _protection_output(view: protection.Protection) -> dict:
    return {
        "rules": [{**PROTECT_TAG, "code": code, "label": label} for code, label in protection.RULES.items()],
        "edges": [{"id": identity, "code": code, "properties": {**PROTECT_TAG, "evidence": canonical(evidence)}}
                  for identity, reasons in view.reasons.items() for code, evidence in reasons.items()],
    }


def _protection_edges(db: Any):
    return db.execute("MATCH (a)-[p:PROTECTED_BY {managed_by:$owner}]->(r) RETURN "
                      "CASE WHEN a:Account AND EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } THEN a.id END AS id, "
                      "CASE WHEN r:Rule AND r.managed_by=$owner THEN r.code END AS code, "
                      "properties(p) AS properties, elementId(p) AS edge, elementId(r) AS target ORDER BY edge",
                      {"owner": protection.OWNER})


def _stored_protection(db: Any) -> dict:
    params = {"owner": protection.OWNER}
    return {
        "rules": [_owned(r["rule"], RULE_FIELDS) for r in db.execute(
            "MATCH (r:Rule {managed_by:$owner}) RETURN properties(r) AS rule", params)],
        "edges": [{"id": r["id"], "code": r["code"], "properties": _owned(r["properties"], PROTECTION_EDGE_FIELDS)}
                  for r in _protection_edges(db)],
    }


def _expected_protection(db: Any, demo_meta: dict) -> tuple[protection.Protection, dict, dict]:
    view = _protection_inputs(db, demo_meta)
    output = _protection_output(view)
    meta = {**PROTECT_TAG, "version": protection.VERSION, "as_of": demo_meta["reference_time"],
            "input_digest": view.input_digest, "result_digest": _rows_digest(output),
            "account_count": len(view.reasons), "reason_count": len(output["edges"])}
    return view, output, meta


def _protection_current(db: Any, demo_meta: dict, expected: dict) -> bool:
    records = [_owned(r["meta"], PROTECTION_META_FIELDS) for r in db.execute(
        "MATCH (m:ProtectionMeta {managed_by:$owner}) RETURN properties(m) AS meta", {"owner": protection.OWNER})]
    return (demo_meta.get("protection_owner") == protection.OWNER and canonical(records) == canonical([expected])
            and _rows_digest(_stored_protection(db)) == expected["result_digest"])


def _read_protection(db: Any, demo_meta: dict) -> protection.Protection:
    view, _, expected = _expected_protection(db, demo_meta)
    if not _protection_current(db, demo_meta, expected):
        raise PrerequisiteError("Protection results are incomplete or stale. "
                                f"Run realcount protect, then realcount score. {REUSE_DATABASE}")
    return view


def _persist_protection(db: Any, output: dict, meta: dict) -> None:
    params = {"owner": protection.OWNER}
    obsolete = _obsolete_nodes(db, "Rule", output["rules"], RULE_FIELDS, protection.OWNER,
                               "PROTECTED_BY", "running protect")
    obsolete.extend(_obsolete_nodes(db, "ProtectionMeta", [meta], PROTECTION_META_FIELDS,
                                    protection.OWNER, "PROTECTED_BY", "running protect"))
    changes = _edge_changes(_protection_edges(db), output["edges"], obsolete, "code", PROTECTION_EDGE_FIELDS,
                            "PROTECTED_BY", "protect")
    missing = _apply_edge_changes(db, changes, "PROTECTED_BY", protection.OWNER)
    db.execute("MATCH (n) WHERE elementId(n) IN $obsolete DELETE n", {"obsolete": obsolete})
    db.execute("UNWIND $rows AS row MERGE (r:Rule {managed_by:$owner,code:row.code}) SET r += row",
               {**params, "rows": output["rules"]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.id}), (r:Rule {managed_by:$owner,code:row.code}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } CREATE (a)-[p:PROTECTED_BY]->(r) "
               "SET p=row.properties", {**params, "rows": missing})
    db.execute("MERGE (m:ProtectionMeta {managed_by:$owner}) SET m += $meta", {**params, "meta": meta})
    db.execute("MATCH (d:DemoMeta) SET d.protection_owner=$owner", params)


def _edge_changes(existing, expected, obsolete, key, fields, relation, command):
    missing = {(edge["id"], edge[key]): edge for edge in expected}
    discarded = []
    updates = []
    # Keep an annotated edge when an unannotated duplicate connects the same records.
    for row in sorted(existing, key=lambda r: not (r["properties"].keys() - fields)):
        code = row[key]
        desired = None
        if row["target"] not in obsolete and isinstance(code, str) and isinstance(row["id"], str):
            desired = missing.pop((row["id"], code), None)
        if desired is not None:
            if canonical(_owned(row["properties"], fields)) != canonical(desired["properties"]):
                updates.append({"edge": row["edge"], "properties": desired["properties"]})
        else:
            extra = row["properties"].keys() - fields
            if extra:
                raise DemoStoreError(f"Cannot retire {relation} {row['edge']}: additional properties "
                                     f"{', '.join(sorted(extra))}. Move these properties before running {command}.")
            discarded.append(row["edge"])
    return discarded, updates, list(missing.values())


def _apply_edge_changes(db, changes, relation, owner):
    discarded, updates, missing = changes
    db.execute(f"MATCH ()-[p:{relation} {{managed_by:$owner}}]->() WHERE elementId(p) IN $discarded DELETE p",
               {"owner": owner, "discarded": discarded})
    db.execute(f"UNWIND $rows AS row MATCH ()-[p:{relation}]->() WHERE elementId(p)=row.edge "
               "SET p += row.properties", {"rows": updates})
    return missing


def protect_store(path: Path = DEFAULT_DATABASE) -> dict:
    destination = _destination(path)
    _require_store(destination)
    with _connect(destination) as db:
        demo_meta = _metadata(db)
        _, _, meta = _expected_protection(db, demo_meta)
        if _protection_current(db, demo_meta, meta):
            return {"action": "unchanged", **meta}
    with _connect(destination, read_only=False) as db:
        db.autocommit = False
        try:
            demo_meta = _metadata(db)
            _, output, meta = _expected_protection(db, demo_meta)
            if _protection_current(db, demo_meta, meta):
                db.rollback()
                return {"action": "unchanged", **meta}
            _persist_protection(db, output, meta)
            if not _protection_current(db, _metadata(db), meta):
                raise AnalysisError("Stored protection failed verification.")
            db.commit()
            return {"action": "protected", **meta}
        except Exception:
            db.rollback()
            raise


def explain_account(path: Path, identity: str, *, exact_id: bool = False) -> dict:
    """Resolve IDs literally when requested; otherwise accept IDs or @usernames."""
    from .explain import build_explanation

    _require_store(path)
    with _connect(_destination(path)) as db:
        meta = _metadata(db)
        _check_me(db)
        clusters, bio = _read_context(db, meta)
        handle = not exact_id and identity.startswith("@")
        needle = identity[1:].casefold() if handle else identity
        matches = []
        for row in db.execute("MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a "
                              "RETURN a.id AS id,a.username AS username,a.verified AS verified,"
                              "a.protected AS private_profile"):
            key = row["username"] if handle else row["id"]
            if isinstance(key, str) and (key.casefold() if handle else key) == needle and needle:
                matches.append(dict(row))
        if not matches:
            raise DemoStoreError(f"No current follower matches {identity!r}. Use an account id or @username.")
        if len(matches) > 1:
            raise DemoStoreError(f"Ambiguous follower {identity!r}. Use a unique account id.")
        protections = _read_protection(db, meta)
        accounts, scoring = _read_scores(db, meta, clusters)
        current = matches[0]
        account = next(a for a in accounts if a.observation.id == current["id"])
        extra_flags = [dict(r) for r in db.execute(
            "MATCH (:Me)<-[:FOLLOWS]-(a:Account {id:$id}) WITH DISTINCT a MATCH (a)-[f:FLAGGED]->(s) "
            "WHERE coalesce(f.managed_by,'') <> $owner RETURN s.code AS code,f.weight AS weight,"
            "f.evidence AS evidence,properties(s) AS target,properties(f) AS edge",
            {"id": current["id"], "owner": MANAGED_BY})]
        templates = []
        if bio:
            output, _ = bio
            definitions = {row["id"]: row for row in output["nodes"]}
            for edge in output["edges"]:
                if edge["id"] == current["id"]:
                    template = definitions[edge["template"]]
                    templates.append({**_owned(template, BIO_FIELDS - BIO_TAG.keys()),
                                      **_owned(edge["properties"], BIO_EDGE_FIELDS - BIO_TAG.keys())})
        bio_evidence = {"status": bios.observe(account.observation.bio).status if bio else "not computed",
                        "templates": templates}
        return build_explanation(account, current, scoring, clusters, protections, extra_flags, bio=bio_evidence)


REVIEW_OWNER = "realcount.review.v1"
REVIEW_TAG = {"managed_by": REVIEW_OWNER, "synthetic": True, "provenance": SOURCE}


def _review_context(db: Any, path: Path) -> str:
    """Bind consent to this file and all source observations, excluding our own ledger."""
    file = path.stat()
    signature = hashlib.sha256(canonical([REVIEW_OWNER, str(path), file.st_dev, file.st_ino]).encode())
    queries = (
        "MATCH (n) WHERE coalesce(n.managed_by,'') <> $owner OR NOT (n:Decision OR n:Action) "
        "RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props ORDER BY id",
        "MATCH (n)-[e]->(m) WHERE coalesce(e.managed_by,'') <> $owner "
        "RETURN elementId(e) AS id, elementId(n) AS src, type(e) AS kind, elementId(m) AS dst, "
        "properties(e) AS props ORDER BY id",
    )
    for query in queries:
        for row in db.execute(query, {"owner": REVIEW_OWNER}):
            signature.update(canonical(dict(row)).encode())
            signature.update(b"\n")
    return signature.hexdigest()


def _review_metadata(db):
    try:
        return _metadata(db)
    except DemoStoreError as exc:
        raise DemoStoreError(f"{exc} Restore a supported synthetic working copy and rerun realcount plan. "
                             f"{REUSE_DATABASE}") from exc


def _review_accounts(db: Any) -> tuple[list[dict], dict]:
    meta = _review_metadata(db)
    clusters, _ = _read_context(db, meta)
    _read_protection(db, meta)
    accounts, _ = _read_scores(db, meta, clusters)
    rows = []
    for account in accounts:
        if account.tier == "healthy":
            continue
        obs = account.observation
        rows.append({"id": obs.id, "username": obs.username, "tier": account.tier,
                     "activity": account.activity, "score": account.score,
                     "flags": [asdict(flag) for flag in account.flags],
                     "protection": [json.loads(raw) for raw in obs.protection],
                     "eligible": account.tier != "protected"})
    rows.sort(key=lambda row: (not row["eligible"], row["id"]))
    return rows, {"as_of": meta["reference_time"], "provenance": meta["provenance"], "followers": len(accounts)}


@contextmanager
def _review_connection(path: Path, *, write: bool = False):
    destination = _destination(path)
    _require_store(destination)
    try:
        with _connect(destination, read_only=not write) as db:
            if write:
                db.autocommit = False
            try:
                yield db, destination
                if write:
                    db.commit()
            except Exception:
                if write:
                    db.rollback()
                raise
    except (relate.Error, OSError) as exc:
        raise DemoStoreError("Could not open or update the review. Close other writers before running realcount plan. "
                             f"If the store needs recovery, restore a supported synthetic copy first. {REUSE_DATABASE}") from exc


def _review_page(context, accounts, history, limit, offset):
    if limit < 1 or offset < 0:
        raise DemoStoreError("Choose a positive page size and a nonnegative offset.")
    statuses = {e["id"]: e["steps"]["block"]["status"] for e in history
                if e["context"] == context and e["steps"]["block"]["status"] != "superseded"}
    page = [{**row, "status": statuses.get(row["id"], "unselected")} for row in accounts[offset:offset + limit]]
    pending = [e for e in history if e["steps"]["block"]["status"] == "approved"]
    token = digest([context, limit, offset, history])
    return {"mode": "dry-run", "review_token": f"{offset}.{limit}.{token}", "accounts": page,
            "total": len(accounts), "protected": sum(not row["eligible"] for row in accounts),
            "pending": len(pending), "stale_pending": sum(e["context"] != context for e in pending),
            "history": history, "real_removals": 0}


def plan_review(path: Path = DEFAULT_DATABASE, limit: int = 25, offset: int = 0) -> dict:
    """Read one review page and its consent token without writing to the file."""
    with _review_connection(path) as (db, destination):
        context, accounts, history, audit = _review_data(db, destination)
        return {**_review_page(context, accounts, history, limit, offset), "audit": audit}


_REVIEW_HISTORY_ERROR = "The saved simulation history is incomplete or inconsistent. Restore a working copy before retrying."


def _review_history(db: Any, context: str) -> list[dict]:
    """Read both approved steps through their Decision and exact Account."""
    params = {"owner": REVIEW_OWNER}
    decisions = {}
    actions = set()
    for row in db.execute(
        "MATCH (d:Decision {managed_by:$owner})-[r:APPROVES {managed_by:$owner}]->"
        "(a:Action {managed_by:$owner})-[e:TARGETS {managed_by:$owner}]->(t:Account) "
        "RETURN properties(d) AS decision, properties(a) AS action, elementId(a) AS action_node, "
        "elementId(t) AS target_node, t.id AS account_id ORDER BY d.at, d.id, a.step", params
    ):
        d, a = row["decision"], row["action"]
        step = a.get("step")
        if (not all(isinstance(d.get(k), str) and d[k] for k in ("id", "context", "at", "target_id", "target_node"))
                or d.get("by") != "user" or d.get("mode") != "dry-run" or d.get("owner_id") != "synthetic-me"
                or a.get("kind") != "soft_block" or a.get("mode") != "dry-run"
                or step not in ("block", "unblock") or a.get("decision_id") != d["id"]
                or a.get("target_id") != d["target_id"] or row["target_node"] != d["target_node"]
                or a.get("status") not in ("approved", "superseded", f"simulated_{step}")
                or not isinstance(a.get("at"), str) or row["action_node"] in actions):
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
        # Historical decisions keep the identifier that the user reviewed before a source rename.
        if d["context"] == context and d["target_id"] != row["account_id"]:
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
        entry = decisions.setdefault(d["id"], {"decision_id": d["id"], "id": d["target_id"],
                                     "at": d["at"], "context": d["context"], "steps": {}})
        if step in entry["steps"]:
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
        entry["steps"][step] = {"status": a["status"], "at": a["at"]}
        actions.add(row["action_node"])
    for label, expected in (("Decision", len(decisions)), ("Action", len(actions))):
        if db.execute(f"MATCH (n:{label} {{managed_by:$owner}}) RETURN count(n) AS n", params).single()["n"] != expected:
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
    for entry in decisions.values():
        steps = entry["steps"]
        if set(steps) != {"block", "unblock"}:
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
        pair = (steps["block"]["status"], steps["unblock"]["status"])
        if pair not in (("approved", "approved"), ("superseded", "superseded"), ("simulated_block", "simulated_unblock")):
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
    return list(decisions.values())


def _review_data(db, path):
    accounts, audit = _review_accounts(db)
    context = _review_context(db, path)
    history = _review_history(db, context)
    return context, accounts, history, audit


def _set_step_statuses(db, decisions, *, supersede=False):
    if not decisions:
        return
    updated = db.execute(
        "MATCH (a:Action {managed_by:$owner,status:'approved'}) WHERE a.decision_id IN $decisions "
        "SET a.status = CASE WHEN $supersede THEN 'superseded' ELSE 'simulated_' + a.step END, a.at=$at "
        "RETURN count(a) AS n",
        {"owner": REVIEW_OWNER, "decisions": decisions, "supersede": supersede,
         "at": datetime.now(timezone.utc).isoformat()}).single()["n"]
    if updated != 2 * len(decisions):
        raise DemoStoreError(_REVIEW_HISTORY_ERROR)


def _review_window(token: str) -> tuple[int, int]:
    try:
        start, maximum, _ = token.split(".")
        return int(start), int(maximum)
    except (AttributeError, ValueError) as exc:
        raise DemoStoreError("Run realcount plan and supply its review token.") from exc


def _check_selection(page, ids, token):
    if token != page["review_token"]:
        raise DemoStoreError("This selection no longer matches the current review. Run realcount plan and select again.")
    eligible = {r["id"] for r in page["accounts"] if r["eligible"] and r["status"] == "unselected"}
    if not set(ids) <= eligible:
        raise DemoStoreError("Select only unapproved eligible IDs on the reviewed page. Protected accounts are excluded.")


def approve_review(path: Path, ids: list[str], token: str) -> dict:
    """Save only the checked exact IDs from the displayed evidence in one transaction."""
    _require_store(path)
    offset, limit = _review_window(token)
    if not ids or len(set(ids)) != len(ids):
        raise DemoStoreError("Select one or more distinct exact account IDs for simulation.")
    # Even rolling back a writable Relate connection can update file bookkeeping.
    _check_selection(plan_review(path, limit, offset), ids, token)
    with _review_connection(path, write=True) as (db, destination):
        context, accounts, history, _ = _review_data(db, destination)
        page = _review_page(context, accounts, history, limit, offset)
        _check_selection(page, ids, token)
        stale = [e["decision_id"] for e in history if e["context"] != context
                 and e["steps"]["block"]["status"] == "approved"]
        _set_step_statuses(db, stale, supersede=True)
        at = datetime.now(timezone.utc).isoformat()
        created = db.execute(
            "UNWIND $choices AS row MATCH (t:Account {id:row.target}) WHERE EXISTS { MATCH (t)-[:FOLLOWS]->(:Me) } "
            "CREATE (d:Decision) SET d=$tag, d.id=row.decision, d.target_id=row.target, d.target_node=elementId(t), "
            "d.by='user', d.owner_id=$owner_id, d.at=$at, d.context=$context, d.mode='dry-run' "
            "WITH d,t UNWIND ['block','unblock'] AS step CREATE (d)-[r:APPROVES]->(a:Action)-[e:TARGETS]->(t) "
            "SET r=$tag,e=$tag,a=$tag,a.kind='soft_block',a.step=step,a.mode='dry-run',a.status='approved', "
            "a.decision_id=d.id,a.target_id=t.id,a.at=$at RETURN count(a) AS n",
            {"tag": REVIEW_TAG, "owner_id": "synthetic-me", "at": at, "context": context,
             "choices": [{"decision": uuid4().hex, "target": target} for target in ids]}).single()["n"]
        if created != 2 * len(ids):
            raise DemoStoreError(_REVIEW_HISTORY_ERROR)
        return {"mode": "dry-run", "approved": ids, "real_removals": 0}


def _pending_simulations(context, accounts, history):
    eligible = {row["id"] for row in accounts if row["eligible"]}
    pending = [entry for entry in history if entry["steps"]["block"]["status"] == "approved"]
    if any(entry["context"] != context or entry["id"] not in eligible for entry in pending):
        raise DemoStoreError("Approval evidence changed. Run realcount plan and approve a fresh selection.")
    return [entry["decision_id"] for entry in pending]


def execute_review(path: Path = DEFAULT_DATABASE, *, review_token: str | None = None) -> dict:
    """Simulate both steps for every current approval; never change a follow edge."""
    result = {"mode": "dry-run", "simulated": 0, "real_removals": 0}
    changed = "The saved review changed. Run realcount plan and review again."
    with _review_connection(path) as (db, destination):
        reviewed_context, accounts, reviewed_history, _ = _review_data(db, destination)
        if review_token is not None:
            offset, limit = _review_window(review_token)
            if _review_page(reviewed_context, accounts, reviewed_history, limit, offset)["review_token"] != review_token:
                raise DemoStoreError(changed)
        if not _pending_simulations(reviewed_context, accounts, reviewed_history):
            return result
    with _review_connection(path, write=True) as (db, destination):
        context, accounts, history, _ = _review_data(db, destination)
        if (context, history) != (reviewed_context, reviewed_history):
            raise DemoStoreError(changed)
        pending = _pending_simulations(context, accounts, history)
        _set_step_statuses(db, pending)
        return {**result, "simulated": len(pending)}



# Live records form one append-only journal. Its typed nodes and edges also expose
# the selected account, approval and each provider observation to read-only Cypher.
_LIVE_SOURCE = "realcount.live.v1"
_LIVE_KINDS = {"Refresh", "Page", "Snapshot", "Decision", "Action", "Observation"}


class LiveJournal:
    def __init__(self, path: Path, owner: str, store_id: str, *, create=False):
        self.path, self.owner, self.store_id = path, owner, store_id
        self.source = {"owner": owner, "provenance": _LIVE_SOURCE}
        self.events = []
        self.tip = store_id
        self.meta = {**self.source, "id": store_id, "path": str(path), "version": 1}
        try:
            if not path.exists():
                if not create:
                    raise LiveError("No authenticated live store. Run live ingest first.")
                with _connect(path, read_only=False) as db:
                    db.execute("CREATE (m:LiveMeta) SET m = $props",
                               {"props": {**self.meta, "tip": store_id, "seq": 0}})
            with _connect(self.path) as db:
                self.events, self.tip = self._read(db)
        except LiveError:
            raise
        except Exception:
            raise LiveError("Live store validation failed. Restore the matching owner files.") from None

    def _record(self, event, seq, prev):
        body = canonical(event)
        return {**self.source, "id": event["id"], "kind": event["kind"], "at": event["at"],
                "target": event.get("target", ""), "decision": event.get("decision", ""),
                "state": event.get("state", ""), "seq": seq, "body": body,
                "hash": digest([self.store_id, seq, prev, event])}

    def _edges(self, event):
        yield self.store_id, "RECORDED", event["id"]
        if event.get("target"):
            yield event["id"], "TARGETS", "user/" + event["target"]
        if event.get("decision"):
            yield event["decision"], "APPROVES", event["id"]
        if event["kind"] == "Page":
            for uid in sorted({row["id"] for row in event["rows"]}):
                yield event["id"], "OBSERVED", "user/" + uid

    def _read(self, db):
        invalid = LiveError("Live store identity, evidence or action links failed validation.")
        events, tip = [], self.store_id
        nodes = {}
        for row in db.execute("MATCH (n) RETURN labels(n) AS labels, properties(n) AS props"):
            props = row["props"]
            key = props.get("id")
            if not key or key in nodes:
                raise invalid
            nodes[key] = (set(row["labels"]), dict(props))
        meta = nodes.pop(self.store_id, None)
        if not meta or meta[0] != {"LiveMeta"}:
            raise invalid
        edges = Counter()
        accounts = set()
        records = sorted((props["seq"], key) for key, (labels, props) in nodes.items()
                         if "LiveRecord" in labels)
        for i, (seq, key) in enumerate(records, 1):
            labels, props = nodes.pop(key)
            event = json.loads(props["body"])
            if (seq != i or event["kind"] not in _LIVE_KINDS
                    or labels != {"LiveRecord", "Live" + event["kind"]}
                    or props != self._record(event, i, tip)):
                raise invalid
            events.append(event)
            tip = props["hash"]
            for edge in self._edges(event):
                edges[edge] += 1
                if edge[2].startswith("user/"):
                    accounts.add(edge[2])
        if meta[1] != {**self.meta, "tip": tip, "seq": len(records)}:
            raise invalid
        if set(nodes) != accounts:
            raise invalid
        for key, (labels, props) in nodes.items():
            if labels != {"LiveAccount"} or props != {**self.source, "id": key, "user_id": key[5:]}:
                raise invalid
        for row in db.execute("MATCH (a)-[r]->(b) RETURN a.id AS a,b.id AS b,type(r) AS kind,"
                              "properties(r) AS props"):
            edge = (row["a"], row["kind"], row["b"])
            if row["props"] != self.source or edges[edge] <= 0:
                raise invalid
            edges[edge] -= 1
        if any(edges.values()):
            raise invalid
        return events, tip

    def validate(self, db):
        _, tip = self._read(db)
        if tip != self.tip:
            raise LiveError("Live journal changed since review. Review again.")

    def validate_confirmation(self):
        with _connect(self.path) as db:
            self.validate(db)

    def append(self, events):
        tip = self.tip
        with _connect(self.path, read_only=False) as db:
            db.autocommit = False
            try:
                if any(e["kind"] == "Decision" or e.get("state", "").endswith("_intent") for e in events):
                    self.validate(db)
                current = db.execute("MATCH (m:LiveMeta) RETURN m.tip AS tip,m.seq AS seq").single()
                if current != {"tip": tip, "seq": len(self.events)}:
                    raise LiveError("The live journal changed. Review again.")
                for seq, event in enumerate(events, len(self.events) + 1):
                    kind = event["kind"]
                    if kind not in _LIVE_KINDS:
                        raise ValueError("Invalid live event kind.")
                    props = self._record(event, seq, tip)
                    db.execute(f"CREATE (n:LiveRecord:Live{kind}) SET n = $props", {"props": props})
                    groups = {}
                    for a, rel, b in self._edges(event):
                        groups.setdefault(rel, []).append({"a": a, "b": b})
                    for rel, links in groups.items():
                        if rel in ("OBSERVED", "TARGETS"):
                            db.execute("UNWIND $rows AS row MERGE (u:LiveAccount {id:row.b}) "
                                       "SET u += $source, u.user_id = row.uid",
                                       {"rows": [{**row, "uid": row["b"][5:]} for row in links],
                                        "source": self.source})
                        db.execute(f"UNWIND $rows AS row MATCH (a {{id:row.a}}), (b {{id:row.b}}) "
                                   f"CREATE (a)-[r:{rel}]->(b) SET r = $source",
                                   {"rows": links, "source": self.source})
                    tip = props["hash"]
                db.execute("MATCH (m:LiveMeta) SET m.tip=$tip,m.seq=$seq",
                           {"tip": tip, "seq": len(self.events) + len(events)})
                db.commit()
            except BaseException:
                db.rollback()
                raise
        self.tip = tip
        self.events.extend(events)
