"""Exercise the local dashboard against persisted synthetic stores."""

from pathlib import Path
import json
import shutil
import socket
import subprocess
import time
from urllib.request import urlopen

import pytest
import relate
from typer.testing import CliRunner
from streamlit.testing.v1 import AppTest

from realcount import graph
from realcount.cli import app
from realcount.demo_data import SOURCE, SCHEMA_VERSION


ROOT = Path(__file__).resolve().parents[1]


def change(path, query, **params):
    with relate.connect(str(path)) as db:
        db.execute(query, params)


def small_store(path, accounts):
    tag = {"synthetic": True, "provenance": SOURCE}
    change(path, "CREATE (d:DemoMeta),(m:Me) SET d=$tag,d.id=$source,d.schema_version=$schema,"
           "d.reference_time='2026-11-28T12:00:00Z',m=$tag,m.id='synthetic-me'",
           tag=tag, source=SOURCE, schema=SCHEMA_VERSION)
    change(path, "MATCH (m:Me) UNWIND $accounts AS row CREATE (a:Account) SET a=$tag,a += row "
           "CREATE (a)-[f:FOLLOWS]->(m) SET f=$tag", accounts=accounts, tag=tag)
    for operation in (graph.bios_store, graph.cluster_store, graph.protect_store, graph.score_store):
        operation(path)
    return path


def test_ui_rejects_missing_store_before_launch(tmp_path):
    path = tmp_path / "missing.rl"
    result = CliRunner().invoke(app, ["ui", "--database", str(path)])
    assert result.exit_code == 1
    assert "Database does not exist" in result.output
    assert "original --database argument" in result.output
    assert not path.exists()


def dashboard(path):
    return AppTest.from_string(
        f"from pathlib import Path\nfrom realcount.ui_app import main\n"
        f"main(Path({str(path)!r}), {str(path)!r})", default_timeout=40).run()


def test_overview_reads_exact_tiers_and_provenance_without_writes(tmp_path):
    path = Path(shutil.copy2(ROOT / "data/realcount-demo.rl", tmp_path / "audit.rl"))
    before = path.read_bytes()
    at = dashboard(path)
    assert not at.exception
    assert at.header[0].value == "Follower tiers"
    table = at.dataframe[0].value
    assert table["Followers"].tolist() == [100, 74, 160, 300, 1366]
    assert table["Percent"].tolist() == [5.0, 3.7, 8.0, 15.0, 68.3]
    content = " ".join(element.value for element in at.text)
    assert "2026-11-28T12:00:00Z" in content
    assert "realcount.synthetic.v1" in content
    assert "80" in content and "20" in content
    assert path.read_bytes() == before


def test_group_fan_journey_preserves_context_and_exposes_protection(tmp_path):
    path = Path(shutil.copy2(ROOT / "data/realcount-demo.rl", tmp_path / "audit.rl"))
    before = path.read_bytes()
    at = dashboard(path)
    next(b for b in at.button if b.label == "Explore groups").click().run()
    assert not at.exception
    assert at.header[0].value == "Look-alike groups"
    members = next(s for s in at.selectbox if s.label == "Group member")
    assert len(members.options) == 40
    members.select("synthetic-0461").run()
    group_id = at.session_state["group_id"]
    next(b for b in at.button if b.label == "Open account").click().run()
    assert not at.exception
    content = " ".join(e.value for e in at.text)
    assert "Protected by graph evidence" in content
    assert "synthetic-0461" in content and "ENGAGED" in content
    assert "No profile photo" in content and "Profile score: 4" in content
    assert at.get("graphviz_chart")
    assert at.selectbox(key="_account_choice").value == "synthetic-0461"
    next(b for b in at.button if b.label == "Back to group").click().run()
    assert at.session_state["group_id"] == group_id
    assert next(s for s in at.selectbox if s.label == "Group member").value == "synthetic-0461"
    assert path.read_bytes() == before


@pytest.mark.parametrize("accounts", [[], [{"id": "a"}, {"id": "b"}]])
def test_empty_and_no_group_stores_remain_browsable(tmp_path, accounts):
    path = small_store(tmp_path / "small.rl", accounts)
    at = dashboard(path)
    assert not at.exception and not at.error
    assert at.dataframe[0].value["Followers"].sum() == len(accounts)
    next(b for b in at.button if b.label == "Explore groups").click().run()
    assert "No qualifying look-alike groups" in at.info[0].value
    at.radio[0].set_value("Account").run()
    assert not at.exception
    if accounts:
        next(b for b in at.button if b.label == "Inspect selected follower").click().run()
        assert "No qualifying protection observed." in [e.value for e in at.text]
        assert any("missing or invalid observations" in e.value for e in at.text)
    else:
        assert "No current followers to inspect" in at.info[0].value


def test_duplicate_usernames_and_markup_are_literal_and_selectable_by_id(tmp_path):
    username = '![remote](https://example.invalid/user.png) <b>same</b>'
    bio = '[link](https://example.invalid/) <script>alert(1)</script>'
    path = small_store(tmp_path / "small.rl", [{"id": "a", "username": username, "bio": bio},
                                              {"id": "b", "username": username, "bio": bio}])
    at = dashboard(path)
    at.radio[0].set_value("Account").run()
    at.selectbox(key="_account_choice").select("b").run()
    next(b for b in at.button if b.label == "Inspect selected follower").click().run()
    assert not at.exception
    assert any(username + " | b" in e.value for e in at.text)
    assert bio in [e.value for e in at.text]
    assert not at.get("imgs")
    assert all("example.invalid" not in e.value for e in at.markdown)


@pytest.mark.parametrize("peer_username", ["a", "unrelated"])
def test_leading_at_id_keeps_its_identity_tier_and_engagement_receipt(tmp_path, peer_username):
    path = small_store(tmp_path / "small.rl", [
        {"id": "@a", "username": "protected_fan"}, {"id": "b", "username": peer_username}])
    tag = {"synthetic": True, "provenance": SOURCE}
    change(path, "MATCH (m:Me),(a:Account {id:'@a'}) CREATE (p:Post {id:'fan-post'}) "
           "SET p += $tag CREATE (m)-[w:AUTHORED]->(p),(a)-[e:ENGAGED]->(p) "
           "SET w=$tag,e=$tag,e.kind='reply',e.at='2026-11-27T12:00:00Z'", tag=tag)
    graph.protect_store(path)
    graph.score_store(path)
    before = path.read_bytes()
    at = dashboard(path)
    at.radio[0].set_value("Account").run()
    at.selectbox(key="_account_choice").select("@a").run()
    next(b for b in at.button if b.label == "Inspect selected follower").click().run()
    assert not at.exception and not at.error
    content = [e.value for e in at.text]
    assert "@protected_fan | @a" in content
    assert "Tier: Protected by graph evidence" in content
    assert "reply on post fan-post at 2026-11-27T12:00:00Z; owner synthetic-me." in content
    assert "(Account)-[:ENGAGED]->(Post)<-[:AUTHORED]-(Me)" in content
    receipt = next(json.loads(e.value) for e in at.json if json.loads(e.value).get("code") == "engaged")
    assert receipt["evidence"][0]["id"] == "@a"
    assert receipt["evidence"][0]["post"] == "fan-post"
    assert at.selectbox(key="_account_choice").value == "@a"
    if peer_username == "a":
        cli = CliRunner().invoke(app, ["explain", "@a", "--database", str(path), "--json"])
        assert cli.exit_code == 0, cli.output
        assert json.loads(cli.output)["id"] == "b"
        assert json.loads(cli.output)["protection"] == []
    assert path.read_bytes() == before


@pytest.mark.parametrize("query, recovery", [
    ("MATCH (a:Account {id:'a'}) SET a.bio='changed'", "realcount bios"),
    ("MATCH (a:Account {id:'a'}) REMOVE a.score", "realcount score"),
    ("MATCH (m:DemoMeta) SET m.schema_version='unsupported'", "supported RealCount synthetic demo"),
])
def test_navigation_hides_invalid_audit_results(tmp_path, query, recovery):
    path = small_store(tmp_path / "small.rl", [{"id": "a"}])
    at = dashboard(path)
    change(path, query)
    before = path.read_bytes()
    at.radio[0].set_value("Account").run()
    assert not at.exception
    assert at.error and not at.dataframe and not at.get("progress")
    assert any(recovery in e.value for e in at.text)
    assert path.read_bytes() == before


def test_reload_recovers_after_missing_store_without_generating_it(tmp_path):
    path = small_store(tmp_path / "small.rl", [{"id": "a"}])
    at = dashboard(path)
    backup = path.with_suffix(".saved")
    path.rename(backup)
    next(b for b in at.button if b.label == "Reload store").click().run()
    assert at.error and not at.dataframe and not path.exists()
    assert any("realcount demo" in e.value for e in at.text)
    backup.rename(path)
    next(b for b in at.button if b.label == "Reload store").click().run()
    assert not at.error and not at.exception and at.dataframe


def test_removed_account_is_not_silently_replaced_after_refresh(tmp_path):
    path = small_store(tmp_path / "small.rl", [{"id": "a"}, {"id": "b"}])
    at = dashboard(path)
    at.radio[0].set_value("Account").run()
    next(b for b in at.button if b.label == "Inspect selected follower").click().run()
    change(path, "MATCH (:Account {id:'a'})-[f:FOLLOWS]->(:Me) DELETE f")
    for operation in (graph.bios_store, graph.cluster_store, graph.protect_store, graph.score_store):
        operation(path)
    next(b for b in at.button if b.label == "Reload store").click().run()
    assert not at.exception
    assert any("selected account is absent" in e.value for e in at.warning)
    assert not any(e.value == "Account evidence" for e in at.header)


@pytest.mark.parametrize("port", ["0", "1023", "65536", "text"])
def test_ui_validates_port_without_starting_a_server(port):
    result = CliRunner().invoke(app, ["ui", "--port", port])
    assert result.exit_code == 2


def test_ui_explains_unreadable_store_before_launch(tmp_path):
    path = tmp_path / "corrupt.rl"
    path.write_bytes(b"not a Relate file")
    result = CliRunner().invoke(app, ["ui", "--database", str(path)])
    assert result.exit_code == 1
    assert "could not be read" in result.output
    assert path.read_bytes() == b"not a Relate file"


def test_composed_audit_rejects_a_file_changed_between_reads(tmp_path, monkeypatch):
    from realcount.dashboard import read_audit
    path = small_store(tmp_path / "small.rl", [{"id": "a"}])
    inspect = graph.inspect_store

    def edited_after_read(selected):
        result = inspect(selected)
        change(selected, "MATCH (a:Account) SET a.protected=true")
        return result

    monkeypatch.setattr(graph, "inspect_store", edited_after_read)
    with pytest.raises(graph.DemoStoreError, match="store changed while reading"):
        read_audit(path)


def test_dot_labels_cannot_introduce_attributes_or_nodes():
    from realcount.dashboard import pair_dot
    identity = 'a" ]; attacker [URL="https://example.invalid/"] //'
    value = 'café\nline two\\" ]; x -> y; //'
    dot = pair_dot(identity, {"peer": "b", "shared": [
        {"relation": "HAS_AVATAR", "label": "Avatar", "key": "hash", "value": value}]})
    lines = dot.splitlines()
    account_line = next(line for line in lines if line.startswith("a [label="))
    feature_line = next(line for line in lines if line.startswith("f0 [label="))
    assert json.loads(account_line.removeprefix("a [label=").removesuffix("];")) == identity
    assert json.loads(feature_line.removeprefix("f0 [label=").removesuffix("];")) == "Avatar.hash\n" + value
    assert "café" in dot  # DOT does not decode JSON's Unicode escape syntax.
    assert len([line for line in lines if " -> " in line]) == 3  # One is inside the quoted feature label.


def test_missing_ui_dependency_is_actionable_after_store_validation(tmp_path, monkeypatch):
    from realcount import dashboard as ui
    path = small_store(tmp_path / "small.rl", [])
    monkeypatch.setattr(ui, "find_spec", lambda name: None)
    result = CliRunner().invoke(app, ["ui", "--database", str(path)])
    assert result.exit_code == 1
    assert 'python -m pip install -e ".[ui]"' in result.output


def test_ui_passes_paths_as_data_and_stops_its_recorded_child(tmp_path, monkeypatch):
    from realcount import dashboard as ui
    path = small_store(tmp_path / "literal $value; file.rl", [])
    commands = []

    class Child:
        pid = 123
        stopped = False

        def wait(self, timeout=None):
            if not self.stopped:
                raise KeyboardInterrupt
            return 0

        def poll(self):
            return 0 if self.stopped else None

        def terminate(self):
            self.stopped = True

    child = Child()

    def start(command, **kwargs):
        commands.append((command, kwargs))
        return child

    monkeypatch.setattr(ui.subprocess, "Popen", start)
    result = CliRunner().invoke(app, ["ui", "--database", str(path), "--port", "8765"])
    assert result.exit_code == 0, result.output
    command, options = commands[0]
    assert isinstance(command, list) and "shell" not in options
    assert "--server.address=127.0.0.1" in command and "--server.port=8765" in command
    assert "--browser.gatherUsageStats=false" in command
    assert json.loads(command[-1]) == {"database": str(path.resolve()), "original_database": str(path)}
    assert child.stopped


def test_real_local_server_serves_health_and_shutdown_releases_port(tmp_path, monkeypatch):
    from realcount import dashboard as ui
    path = small_store(tmp_path / "server.rl", [])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    children = []
    process_type = subprocess.Popen

    class Server(process_type):
        first_wait = True

        def wait(self, timeout=None):
            if self.first_wait:
                self.first_wait = False
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    try:
                        with urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as response:
                            assert response.read() == b"ok"
                        raise KeyboardInterrupt
                    except OSError:
                        if self.poll() is not None:
                            pytest.fail("Server exited before its health endpoint responded")
                        time.sleep(0.1)
                pytest.fail("Local dashboard did not start within 25 seconds")
            return super().wait(timeout)

    def start(command, **kwargs):
        child = Server(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(ui.subprocess, "Popen", start)
    ui.launch(str(path), port)
    assert children[0].poll() is not None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with socket.socket() as client:
            if client.connect_ex(("127.0.0.1", port)) != 0:
                break
        time.sleep(0.05)
    else:
        pytest.fail("The dashboard port stayed open after shutdown")
