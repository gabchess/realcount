import pytest
import relate
from typer.testing import CliRunner

from realcount.cli import app
from realcount.demo_data import SOURCE, make_demo
from realcount.graph import DemoStoreError, build_demo, inspect_store, read_account
from realcount import graph


@pytest.fixture(scope="module")
def persisted(tmp_path_factory):
    path = tmp_path_factory.mktemp("graph") / "demo.rl"
    result = build_demo(path)
    assert result.action == "created"
    return path


def test_reopen_counts_and_edges(persisted):
    summary = inspect_store(persisted)
    assert summary["accounts"] == summary["followers"] == 2000
    assert summary["metadata"]["logical_digest"] == make_demo().digest
    assert summary["composition"] == make_demo().composition
    assert summary["planted_groups"] == {"avatar_group": 40, "bio_group": 25, "ratio_group": 15}
    assert summary["snapshots"] == {"synthetic-current": 2000, "synthetic-previous": 1900}
    assert summary["engaged_fans"] == 60
    assert summary["engagements"] == 240
    assert summary["suspicious_looking_fans"] == 5
    assert summary["mutuals"] == 20
    assert summary["verified"] == 12
    assert summary["allowlisted"] == 8
    assert summary["unknown_last_post"] == 20
    assert summary["computed_results"] == 0
    assert summary["relationships"] == {
        "ARRIVED_IN": 2000, "AUTHORED": 4, "BIO_TEMPLATE": 25,
        "CREATED_IN": 2000, "ENGAGED": 240, "FOLLOWS": 2020,
        "HANDLE_SHAPE": 40, "HAS_AVATAR": 2000, "INCLUDES": 8, "SAW": 3900,
    }


def test_fan_paths_and_unknown_round_trip(persisted):
    fan = read_account(persisted, "synthetic-0461")
    assert fan["account"]["suspicious_looking_fan"] is True
    engaged = [edge for edge in fan["edges"] if edge["kind"] == "ENGAGED"]
    assert len(engaged) == 4
    assert all(edge["target_labels"] == ["Post"] for edge in engaged)
    assert all(edge["properties"]["provenance"] == SOURCE for edge in fan["edges"])
    waves = [edge for edge in fan["edges"] if edge["kind"] == "ARRIVED_IN"]
    assert waves[0]["target"]["kind"] == "synthetic_observation_bucket"
    unknown = read_account(persisted, "synthetic-0301")["account"]
    assert unknown.get("last_post_at") is None
    assert unknown["last_post_status"] == "unknown"


def test_default_reuse_does_not_mutate_file(persisted):
    original = persisted.read_bytes()
    assert build_demo(persisted).action == "reused"
    assert persisted.read_bytes() == original
    with pytest.raises(DemoStoreError, match="different inputs"):
        build_demo(persisted, seed=9)
    assert persisted.read_bytes() == original


def test_explicit_rebuild_and_reproducibility(tmp_path):
    path = tmp_path / "demo.rl"
    build_demo(path)
    before = inspect_store(path)
    assert build_demo(path, rebuild=True).action == "rebuilt"
    assert inspect_store(path) == before
    assert build_demo(path, seed=12, rebuild=True).digest == make_demo(12).digest
    assert not list(tmp_path.glob(".realcount-*"))
    assert not list(tmp_path.glob("*.generate.lock"))


@pytest.mark.parametrize("rebuild", [False, True])
def test_arbitrary_existing_files_are_preserved(tmp_path, rebuild):
    path = tmp_path / "private.rl"
    path.write_bytes(b"Keep this unrelated user data intact.")
    with pytest.raises(DemoStoreError, match="could not be identified"):
        build_demo(path, rebuild=rebuild)
    assert path.read_bytes() == b"Keep this unrelated user data intact."
    assert not path.with_suffix(".rl.generate.lock").exists()


def test_unmarked_relate_database_is_preserved(tmp_path):
    path = tmp_path / "unrelated.rl"
    relate.connect(str(path)).close()
    original = path.read_bytes()
    with pytest.raises(DemoStoreError, match="not an identified"):
        build_demo(path, rebuild=True)
    assert path.read_bytes() == original


def test_live_directory_and_invalid_extension_are_refused(tmp_path):
    for path in (tmp_path / "data" / "live" / "demo.rl", tmp_path / "data" / "LIVE" / "demo.rl",
                 tmp_path / "demo.db"):
        with pytest.raises(DemoStoreError):
            build_demo(path)
        assert not path.parent.exists() or not path.exists()


def test_generation_lock_prevents_concurrent_replacement(tmp_path):
    path = tmp_path / "demo.rl"
    lock = path.with_suffix(".rl.generate.lock")
    lock.write_text("another generator")
    with pytest.raises(DemoStoreError, match="Generation lock exists"):
        build_demo(path)
    assert lock.read_text() == "another generator"
    assert not path.exists()


def test_staging_failure_preserves_existing_store(persisted, monkeypatch):
    original = persisted.read_bytes()

    def fail_after_partial_write(path, data):
        path.write_bytes(b"unfinished temporary store")
        raise OSError("simulated disk failure")

    monkeypatch.setattr(graph, "_write_store", fail_after_partial_write)
    with pytest.raises(OSError, match="simulated disk failure"):
        build_demo(persisted, rebuild=True)
    assert persisted.read_bytes() == original
    assert not list(persisted.parent.glob(".realcount-*"))
    assert not persisted.with_suffix(".rl.generate.lock").exists()


def test_missing_inspection_never_creates_database(tmp_path):
    path = tmp_path / "missing.rl"
    with pytest.raises(DemoStoreError, match="does not exist"):
        inspect_store(path)
    assert not path.exists()


def test_cli_reports_reuse_and_rejects_live_path(persisted, tmp_path):
    runner = CliRunner()
    result = runner.invoke(app, ["demo", "--database", str(persisted)])
    assert result.exit_code == 0, result.output
    assert '"action": "reused"' in result.output
    result = runner.invoke(app, ["inspect", "--database", str(persisted)])
    assert result.exit_code == 0, result.output
    assert '"followers": 2000' in result.output
    result = runner.invoke(app, ["demo", "--database", str(tmp_path / "data/live/demo.rl")])
    assert result.exit_code == 1
    assert "cannot write inside data/live" in result.output
