"""Relate storage boundary. All application Cypher lives in this module."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Any, Iterator

# Set before importing the engine or opening any database.
os.environ["DO_NOT_TRACK"] = "1"
import relate  # noqa: E402

from . import protection, rings
from .demo_data import DEFAULT_SEED, SOURCE, SCHEMA_VERSION, DemoData, make_demo
from .signals import (MANAGED_BY, SCORING_VERSION, SIGNALS, Observation, ScoredAccount,
                      analysis_metadata, as_of_time, score_account)
from .values import canonical, digest

DEFAULT_DATABASE = Path("data/realcount-demo.rl")


class DemoStoreError(ValueError):
    """Refused a destination or store that is unsafe for demo generation."""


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
            db.execute("""MATCH (a:Account) WHERE a.template IS NOT NULL
                MERGE (t:Template {id:a.template}) SET t += $source
                CREATE (a)-[r:BIO_TEMPLATE]->(t) SET r = $source""", {"source": source})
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
    if not path.is_file():
        raise DemoStoreError(f"Database does not exist: {path}")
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
    if not path.is_file():
        raise DemoStoreError(f"Database does not exist: {path}")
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
                    owner: str, edge_type: str, operation: str) -> list[str]:
    """Keep one physical node per definition, preferring nodes that carry other data."""
    wanted = {row.get("code") for row in definitions}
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
        code = properties.get("code") if "code" in fields else None
        records.append((row["node"], code, conflicts))

    obsolete = []
    for node, code, conflicts in sorted(records, key=lambda record: (not record[2], record[0])):
        if (isinstance(code, str) or "code" not in fields) and code in wanted:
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
    if not destination.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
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
            clusters = _read_clusters(db, path, demo_metadata)
            _read_protection(db, path, demo_metadata)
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
    if not path.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
    with _connect(path) as db:
        meta = _metadata(db)
        clusters = _read_clusters(db, path, meta)
        _read_protection(db, path, meta)
        return _read_scores(db, path, meta, clusters)


def _read_scores(db: Any, path: Path, demo_metadata: dict[str, Any], clusters: rings.Analysis | None
                 ) -> tuple[tuple[ScoredAccount, ...], dict[str, object]]:
    accounts = _analysis_inputs(db, demo_metadata, clusters)
    metadata = _analysis_meta(accounts, demo_metadata["reference_time"])
    try:
        _check_analysis(db, accounts, metadata)
    except AnalysisError as exc:
        raise AnalysisError(f'Analysis missing, incomplete or stale. Run realcount score --database "{path}" first.') from exc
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
        query = (f"MATCH (:Me)<-[:FOLLOWS]-(a:Account)-[:{relation}]->(n:{label}) "
                 f"WITH n, collect(DISTINCT a.id) AS members RETURN n.{key} AS value, members")
        for row in db.execute(query):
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
    if not destination.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
    with _connect(destination) as db:
        demo_meta = _metadata(db)
        _, _, meta = _expected_clusters(db, demo_meta)
        if _cluster_current(db, demo_meta, meta):
            return {"action": "unchanged", **meta}
    with _connect(destination, read_only=False) as db:
        db.autocommit = False
        try:
            demo_meta = _metadata(db)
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


def _read_clusters(db: Any, path: Path, demo_meta: dict) -> rings.Analysis | None:
    if "cluster_owner" not in demo_meta and not _cluster_meta_rows(db) and not any(_stored_clusters(db).values()):
        return None
    try:
        analysis, _, meta = _expected_clusters(db, demo_meta)
    except DemoStoreError as exc:
        raise PrerequisiteError(f'{exc} Correct the input and run realcount cluster --database "{path}".') from exc
    if not _cluster_current(db, demo_meta, meta):
        raise PrerequisiteError(f'Group analysis is incomplete or stale. Run realcount cluster --database "{path}", '
                                f'then realcount protect --database "{path}", then realcount score --database "{path}".')
    return analysis


def read_report_inputs(path: Path = DEFAULT_DATABASE
                       ) -> tuple[tuple[ScoredAccount, ...], dict[str, object], rings.Analysis | None]:
    """Read and verify both analyses against the same synthetic store."""
    if not path.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
    with _connect(_destination(path)) as db:
        demo_meta = _metadata(db)
        analysis = _read_clusters(db, path, demo_meta)
        _read_protection(db, path, demo_meta)
        accounts, scoring = _read_scores(db, path, demo_meta, analysis)
        return accounts, scoring, analysis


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


def _read_protection(db: Any, path: Path, demo_meta: dict) -> protection.Protection:
    view, _, expected = _expected_protection(db, demo_meta)
    if not _protection_current(db, demo_meta, expected):
        raise PrerequisiteError(f'Protection missing, incomplete or stale. Run realcount protect --database "{path}", then realcount score --database "{path}".')
    return view


def _persist_protection(db: Any, output: dict, meta: dict) -> None:
    params = {"owner": protection.OWNER}
    obsolete = _obsolete_nodes(db, "Rule", output["rules"], RULE_FIELDS, protection.OWNER,
                               "PROTECTED_BY", "running protect")
    obsolete.extend(_obsolete_nodes(db, "ProtectionMeta", [meta], PROTECTION_META_FIELDS,
                                    protection.OWNER, "PROTECTED_BY", "running protect"))
    missing = {(edge["id"], edge["code"]): edge for edge in output["edges"]}
    discarded = []
    updates = []
    # Keep an annotated edge when an unannotated duplicate connects the same records.
    for row in sorted(_protection_edges(db), key=lambda r: not (r["properties"].keys() - PROTECTION_EDGE_FIELDS)):
        code = row["code"]
        desired = None
        if row["target"] not in obsolete and isinstance(code, str):
            desired = missing.pop((row["id"], code), None)
        if desired is not None:
            if canonical(_owned(row["properties"], PROTECTION_EDGE_FIELDS)) != canonical(desired["properties"]):
                updates.append({"edge": row["edge"], "properties": desired["properties"]})
        else:
            extra = row["properties"].keys() - PROTECTION_EDGE_FIELDS
            if extra:
                raise DemoStoreError(f"Cannot retire PROTECTED_BY {row['edge']}: additional properties "
                                     f"{', '.join(sorted(extra))}. Move these properties before running protect.")
            discarded.append(row["edge"])
    db.execute("MATCH ()-[p:PROTECTED_BY {managed_by:$owner}]->() WHERE elementId(p) IN $discarded DELETE p",
               {**params, "discarded": discarded})
    db.execute("MATCH (n) WHERE elementId(n) IN $obsolete DELETE n", {"obsolete": obsolete})
    db.execute("UNWIND $rows AS row MATCH ()-[p:PROTECTED_BY]->() WHERE elementId(p)=row.edge "
               "SET p += row.properties", {"rows": updates})
    db.execute("UNWIND $rows AS row MERGE (r:Rule {managed_by:$owner,code:row.code}) SET r += row",
               {**params, "rows": output["rules"]})
    db.execute("UNWIND $rows AS row MATCH (a:Account {id:row.id}), (r:Rule {managed_by:$owner,code:row.code}) "
               "WHERE EXISTS { MATCH (a)-[:FOLLOWS]->(:Me) } CREATE (a)-[p:PROTECTED_BY]->(r) "
               "SET p=row.properties", {**params, "rows": list(missing.values())})
    db.execute("MERGE (m:ProtectionMeta {managed_by:$owner}) SET m += $meta", {**params, "meta": meta})
    db.execute("MATCH (d:DemoMeta) SET d.protection_owner=$owner", params)


def protect_store(path: Path = DEFAULT_DATABASE) -> dict:
    destination = _destination(path)
    if not destination.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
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


def explain_account(path: Path, identity: str) -> dict:
    from .explain import build_explanation

    if not path.is_file():
        raise DemoStoreError(f'Database does not exist: {path}. Run realcount demo --database "{path}" first.')
    with _connect(_destination(path)) as db:
        meta = _metadata(db)
        _check_me(db)
        handle = identity.startswith("@")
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
        clusters = _read_clusters(db, path, meta)
        protections = _read_protection(db, path, meta)
        accounts, scoring = _read_scores(db, path, meta, clusters)
        current = matches[0]
        account = next(a for a in accounts if a.observation.id == current["id"])
        extra_flags = [dict(r) for r in db.execute(
            "MATCH (:Me)<-[:FOLLOWS]-(a:Account {id:$id}) WITH DISTINCT a MATCH (a)-[f:FLAGGED]->(s) "
            "WHERE coalesce(f.managed_by,'') <> $owner RETURN s.code AS code,f.weight AS weight,"
            "f.evidence AS evidence,properties(s) AS target,properties(f) AS edge",
            {"id": current["id"], "owner": MANAGED_BY})]
        return build_explanation(account, current, scoring, clusters, protections, extra_flags)
