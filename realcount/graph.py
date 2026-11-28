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

from .demo_data import DEFAULT_SEED, SOURCE, SCHEMA_VERSION, DemoData, make_demo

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
            "followers": "MATCH (:Account)-[:FOLLOWS]->(:Me) RETURN count(*) AS n",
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
            "properties(r) AS properties, labels(n) AS target_labels, properties(n) AS target LIMIT 100",
            {"id": account_id})]
        return {"account": dict(row["account"]), "edges": edges}
