import json
import pytest
from typer.testing import CliRunner

from realcount import graph
from realcount.cli import app
from realcount.demo_data import SOURCE, SCHEMA_VERSION

SOURCE_PROPERTIES = {"synthetic": True, "provenance": SOURCE}


def change(path, query, **params):
    with graph._connect(path, read_only=False) as db:
        db.execute(query, {"source": SOURCE_PROPERTIES, **params})


def rows(path, query):
    with graph._connect(path) as db:
        return [dict(row) for row in db.execute(query)]


@pytest.fixture
def small(tmp_path):
    path = tmp_path / "graph.rl"
    change(path, "CREATE (d:DemoMeta) SET d = $source, d.id=$id, d.schema_version=$schema, "
           "d.reference_time=$at CREATE (m:Me {id:'synthetic-me'}) SET m += $source",
           id=SOURCE, schema=SCHEMA_VERSION, at="2026-11-28T12:00:00Z")
    change(path, "MATCH (m:Me) UNWIND $ids AS id CREATE (a:Account {id:id, username:id}) "
           "SET a += $source CREATE (a)-[f:FOLLOWS]->(m) SET f = $source",
           ids=list("abcdefghijk"))
    for label, relation, key in (("Avatar", "HAS_AVATAR", "hash"), ("Cohort", "CREATED_IN", "week"),
                                 ("FollowWave", "ARRIVED_IN", "window"), ("Pattern", "HANDLE_SHAPE", "regex_id"),
                                 ("Template", "BIO_TEMPLATE", "id")):
        for members in ("abcde", "efghi", "jk"):
            change(path, f"CREATE (n:{label} {{{key}:$value}}) SET n += $source "
                   f"WITH n MATCH (a:Account) WHERE a.id IN $ids CREATE (a)-[r:{relation}]->(n) "
                   "SET r = $source", value=members, ids=list(members))
    graph.bios_store(path)
    graph.protect_store(path)
    return path


def invoke(command, path, *args):
    return CliRunner().invoke(app, [command, "--database", str(path), *args])


def test_cli_overlap_examples_strength_and_graph_paths(small):
    assert invoke("score", small).exit_code == 0
    result = invoke("cluster", small)
    assert result.exit_code == 0, result.output
    assert invoke("score", small).exit_code == 0
    report = invoke("report", small, "--json")
    assert report.exit_code == 0, report.output
    rings = json.loads(report.output)["rings"]
    assert (rings["group_count"], rings["account_count"], rings["percent"]) == (2, 9, 81.82)
    assert [r["size"] for r in rings["groups"]] == [5, 5]
    assert {tuple(e["id"] for e in r["examples"]) for r in rings["groups"]} == {("a","b","c"), ("e","f","g")}
    assert all(r["strength"] == 4 for r in rings["groups"])
    evidence = rows(small, "MATCH (a)-[r:LOOKS_LIKE]->(b) RETURN a.id AS a, b.id AS b, "
                    "r.shared AS shared, r.family_count AS families")
    assert len(evidence) == 21 and all(r["a"] < r["b"] and r["families"] == 4 for r in evidence)
    assert {(f["relation"], f["label"], f["key"]) for f in json.loads(evidence[0]["shared"])} == {
        ("HAS_AVATAR","Avatar","hash"), ("CREATED_IN","Cohort","week"), ("ARRIVED_IN","FollowWave","window"),
        ("HANDLE_SHAPE","Pattern","regex_id")}
    assert "81.82%" in invoke("report", small).output


@pytest.mark.parametrize(("username", "display"), [(7, "@7"), (0, "@a")])
def test_group_report_renders_numeric_username(small, username, display):
    graph.cluster_store(small)
    change(small, "MATCH (a:Account {id:'a'}) SET a.username=$username", username=username)
    graph.score_store(small)

    report = invoke("report", small, "--json")
    assert report.exit_code == 0, report.output
    groups = json.loads(report.output)["rings"]["groups"]
    example = next(a for group in groups for a in group["examples"] if a["id"] == "a")
    assert example["username"] == username
    assert type(example["username"]) is int

    report = invoke("report", small)
    assert report.exit_code == 0, repr(report.exception)
    assert f"{display}, @b, @c" in report.output


def test_cluster_uses_physical_typed_neighbors_and_current_followers(small):
    change(small, "MATCH (a:Account)-[r]->(n) WHERE type(r) <> 'FOLLOWS' DELETE r")
    change(small, "MATCH (a:Account {id:'b'}), (m:Me) CREATE (a)-[r:FOLLOWS]->(m) SET r=$source")
    change(small, "MATCH (a:Account {id:'c'})-[r:FOLLOWS]->() DELETE r")
    change(small, "CREATE (v:Avatar {hash:'same'}) SET v += $source "
           "WITH v MATCH (a:Account) WHERE a.id IN ['a','b','c','d'] "
           "CREATE (a)-[r:HAS_AVATAR]->(v) SET r=$source CREATE (a)-[s:HAS_AVATAR]->(v) SET s=$source")
    change(small, "MATCH (a:Account) WHERE a.id IN ['a','b','c','d'] "
           "CREATE (n:Cohort {week:'same'}) SET n += $source CREATE (a)-[r:CREATED_IN]->(n) SET r=$source")
    change(small, "CREATE (n:Wrong {week:'week'}) SET n += $source WITH n MATCH (a:Account) "
           "CREATE (a)-[r:CREATED_IN]->(n) SET r=$source")
    for value in ("", "   ", None):
        change(small, "CREATE (n:Template) SET n += $source, n.id=$value WITH n MATCH (a:Account) "
               "CREATE (a)-[r:BIO_TEMPLATE]->(n) SET r=$source", value=value)
    change(small, "CREATE (n:Pattern {regex_id:'observed'}) SET n += $source WITH n MATCH (a:Account) "
           "WHERE a.id IN ['a','b','c'] CREATE (a)-[r:HANDLE_SHAPE]->(n) SET r=$source")
    graph.bios_store(small)
    graph.cluster_store(small)
    assert rows(small, "MATCH (a)-[r:LOOKS_LIKE]->(b) RETURN a.id AS a,b.id AS b,r.family_count AS n") == [
        {"a":"a","b":"b","n":2}]
    change(small, "MATCH (a:Account) SET a.fixture_kind='other', a.planted_group='other', "
           "a.engaged=true, a.suspicious_looking_fan=true, a.avatar='same', a.wave='same'")
    before = small.read_bytes()
    assert graph.cluster_store(small)["action"] == "unchanged"
    assert before == small.read_bytes()


@pytest.mark.parametrize("mutation", [
    "MATCH (a:Account {id:'k'})-[r:FOLLOWS]->() DELETE r",
    "MATCH (n:Pattern {regex_id:'jk'}) SET n.regex_id='different'",
    "MATCH (a:Account {id:'k'})-[r:CREATED_IN]->() DELETE r",
    "MATCH (m:DemoMeta) SET m.reference_time='2026-11-29T00:00:00Z'",
    "MATCH (m:ClusterMeta) SET m.version='old'",
    "MATCH (m:ClusterMeta) SET m.min_group_size=4",
    "MATCH (m:ClusterMeta) DELETE m",
    "MATCH (r:Ring) SET r.strength=0",
    "MATCH (:Account {id:'e'})-[r:MEMBER_OF]->() DELETE r",
    "MATCH (:Account {id:'j'})-[r:LOOKS_LIKE]->() DELETE r",
    "MATCH (a)-[r:LOOKS_LIKE]->(b) WHERE a.id='j' SET r.shared='[]'",
])
def test_report_rejects_stale_groups_including_ungrouped_edges(small, mutation):
    graph.score_store(small)
    graph.cluster_store(small)
    change(small, mutation)
    before = small.read_bytes()
    report = invoke("report", small)
    assert report.exit_code == 1 and "realcount cluster" in report.output
    assert "original --database argument" in report.output
    assert small.read_bytes() == before
    graph.bios_store(small)
    assert graph.cluster_store(small)["action"] == "clustered"


def test_cleanup_preserves_other_owners_and_rolls_back_on_future_reference(small):
    graph.cluster_store(small)
    change(small, "MATCH (r:Ring)<-[:MEMBER_OF]-(:Account {id:'a'}) CREATE (d:Decision) "
           "SET d=$source CREATE (d)-[ref:TARGETS]->(r) SET ref=$source")
    change(small, "MATCH (a:Account {id:'a'})-[r:FOLLOWS]->() DELETE r")
    graph.bios_store(small)
    before = rows(small, "MATCH (a)-[r]->(b) RETURN elementId(r) AS id ORDER BY id")
    with pytest.raises(graph.DemoStoreError, match="reference"):
        graph.cluster_store(small)
    assert rows(small, "MATCH (a)-[r]->(b) RETURN elementId(r) AS id ORDER BY id") == before
    change(small, "MATCH ()-[r:TARGETS]->() DELETE r")
    change(small, "MATCH (a:Account {id:'b'}) CREATE (x:Ring {id:'future'}) SET x += $source "
           "CREATE (a)-[m:MEMBER_OF]->(x) SET m=$source")
    graph.cluster_store(small)
    assert rows(small, "MATCH (r:Ring)<-[:MEMBER_OF]-(a) RETURN r.id AS id,count(a) AS n ORDER BY n")[0] == {
        "id":"future","n":1}
    assert not rows(small, "MATCH (:Account {id:'a'})-[r:LOOKS_LIKE|MEMBER_OF]-() RETURN type(r)")


def test_failed_cluster_rolls_back_writes(small, monkeypatch):
    graph.cluster_store(small)
    change(small, "MATCH (n:Pattern) SET n.regex_id='changed'")
    snapshot = "MATCH ()-[r:LOOKS_LIKE]->() RETURN elementId(r) AS id,r.shared AS shared ORDER BY id"
    before = rows(small, snapshot)
    original = graph._persist_clusters
    def fail(*args):
        original(*args)
        raise RuntimeError("before commit")
    monkeypatch.setattr(graph, "_persist_clusters", fail)
    with pytest.raises(RuntimeError, match="before commit"):
        graph.cluster_store(small)
    assert rows(small, snapshot) == before


def test_recluster_refuses_foreign_ring_id_collision(small):
    graph.cluster_store(small)
    change(small, "MATCH (r:Ring) SET r.managed_by='future-owner'")
    with pytest.raises(graph.DemoStoreError, match="another owner"):
        graph.cluster_store(small)
    assert len(rows(small, "MATCH (r:Ring {managed_by:'future-owner'}) RETURN r.id")) == 2


def test_demo_recovers_planted_sets_and_reuses_distinct_followers(tmp_path, monkeypatch):
    path = tmp_path / "audit.rl"
    assert invoke("demo", path).exit_code == 0
    memberships = rows(path, "MATCH (r:Ring)<-[:MEMBER_OF]-(a:Account) "
                       "RETURN r.size AS size,collect(a.id) AS ids")
    assert {r["size"]: set(r["ids"]) for r in memberships} == {
        size: {f"synthetic-{i:04d}" for i in range(start, start + size)}
        for start, size in ((461, 40), (501, 25), (526, 15))}
    full = json.loads(invoke("report", path, "--json").output)
    assert {k: v["count"] for k,v in full["tiers"].items()} == {
        "protected": 100, "ring": 74, "low_signal": 160, "dormant": 300, "healthy": 1366}
    overlapping = rows(path, "MATCH (m:Me)<-[:FOLLOWS]-(a:Account)-[:ENGAGED]->(:Post)<-[:AUTHORED]-(m) "
                       "WHERE a.planted_group IS NOT NULL RETURN DISTINCT a.id AS id")
    assert len(overlapping) == 5
    for member in overlapping:
        fan = json.loads(invoke("explain", path, member["id"], "--json").output)
        assert fan["tier"] == "protected" and len(fan["memberships"]) == 1
        assert len(fan["flags"]) == 5 and len(fan["protection"][0]["evidence"]) == 4
    change(path, "MATCH (a:Account {id:'synthetic-0461'}), (m:Me) "
           "CREATE (a)-[r:FOLLOWS]->(m) SET r=$source")
    before = path.read_bytes()
    connect = graph._connect

    def only_reads(path, *, read_only=True):
        assert read_only
        return connect(path)

    monkeypatch.setattr(graph, "_connect", only_reads)
    result = invoke("demo", path)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["clusters"]["action"] == "unchanged"
    assert path.read_bytes() == before


def test_invalid_group_reference_date_names_repair_command(small):
    graph.score_store(small)
    graph.cluster_store(small)
    change(small, "MATCH (m:DemoMeta) SET m.reference_time='unknown'")
    before = small.read_bytes()
    report = invoke("report", small)
    assert report.exit_code == 1 and "realcount cluster" in report.output
    assert "original --database argument" in report.output
    cluster = invoke("cluster", small)
    assert cluster.exit_code == 1 and "timezone-aware" in cluster.output
    assert small.read_bytes() == before


def test_recluster_repairs_duplicate_owned_records(small):
    graph.score_store(small)
    graph.cluster_store(small)
    change(small, "MATCH (r:Ring) WITH r LIMIT 1 CREATE (extra:Ring) SET extra=properties(r)")
    change(small, "MATCH (m:ClusterMeta) CREATE (extra:ClusterMeta) SET extra=properties(m)")
    assert invoke("report", small).exit_code == 1
    result = invoke("cluster", small)
    assert result.exit_code == 0, result.output
    assert len(rows(small, "MATCH (r:Ring) RETURN r.id")) == 2
    assert len(rows(small, "MATCH (m:ClusterMeta) RETURN m.version")) == 1


def test_historical_same_id_cannot_stand_in_for_a_pair_endpoint(small):
    graph.score_store(small)
    graph.cluster_store(small)
    change(small, "MATCH (a:Account {id:'j'})-[r:LOOKS_LIKE]->(b:Account) "
           "CREATE (old:Account {id:'j'}) SET old += $source CREATE (old)-[bad:LOOKS_LIKE]->(b) "
           "SET bad=properties(r) DELETE r")
    report = invoke("report", small)
    assert report.exit_code == 1 and "realcount cluster" in report.output
    assert graph.cluster_store(small)["action"] == "clustered"
    assert rows(small, "MATCH (:Me)<-[:FOLLOWS]-(a:Account {id:'j'})-[:LOOKS_LIKE]->(b:Account) "
                "RETURN b.id AS peer") == [{"peer": "k"}]
