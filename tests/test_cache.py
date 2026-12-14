import stat

from savant_oracle.cache import Options, Store
from savant_oracle.pack import File


def test_prefix_is_kept_and_edits_are_appended(repo, tmp_path):
    s = Store(tmp_path / "c")
    snap = s.load(repo)
    snap, v0 = s.view(snap)
    assert v0.updates == "" and v0.text == snap.base.text
    (repo / "src/app.py").write_text("import db\nNEW = 1\n")
    (repo / "README.md").unlink()
    (repo / "src/extra.py").write_text("y = 2\n")
    same, v = s.view(snap)
    assert same.id == snap.id
    assert v.text.startswith(v0.text)  # the cached prefix survives
    assert v.changed == ["src/app.py", "src/extra.py"] and v.deleted == ["README.md"]
    assert '<file path="src/app.py">\n1|import db\n2|NEW = 1\n</file>' in v.updates
    assert "<deleted>\nREADME.md\n</deleted>" in v.updates
    assert v.files["src/app.py"].lines[1] == "NEW = 1"  # citations are checked against the new version


def test_reverting_an_edit_removes_the_update(repo, tmp_path):
    s = Store(tmp_path / "c")
    snap = s.load(repo)
    old = (repo / "src/app.py").read_text()
    (repo / "src/app.py").write_text("x\n")
    assert s.view(snap)[1].updates
    (repo / "src/app.py").write_text(old)
    assert s.view(snap)[1].updates == ""


def test_large_changes_start_a_new_snapshot(repo, tmp_path):
    s = Store(tmp_path / "c")
    snap = s.load(repo)
    (repo / "src/app.py").write_text("value = 12345\n" * 10_000)
    new, v = s.view(snap)
    assert new.id != snap.id and v.updates == "" and "src/app.py" in v.files


def test_a_new_process_reuses_the_prefix(repo, tmp_path):
    first = Store(tmp_path / "c").load(repo)
    (repo / "src/db.py").write_text("TIMEOUT = 6\n")
    s = Store(tmp_path / "c")
    again = s.load(repo)
    assert again.id == first.id and s.view(again)[1].changed == ["src/db.py"]
    assert Store(tmp_path / "c").get(first.id).root == repo
    assert s.load(repo, refresh=True).id != first.id


def test_options_make_separate_snapshots(repo, tmp_path):
    s = Store(tmp_path / "c")
    assert s.load(repo).id != s.load(repo, Options(include=["src/**"])).id


def test_disk_copy_is_private_redacted_and_checked(repo, tmp_path):
    secret = "q7RtmZp4Kw9LxB2v"
    (repo / "conf.py").write_text(f'password = "{secret}"\n')
    s = Store(tmp_path / "c")
    snap = s.load(repo)
    f = tmp_path / "c" / f"{snap.id}.json.gz"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    import gzip
    assert secret.encode() not in gzip.decompress(f.read_bytes())
    f.write_bytes(b"damaged")
    assert Store(tmp_path / "c").get(snap.id) is None
    assert Store(tmp_path / "c").load(repo).id == snap.id  # repacked
    assert "conf.py:1" in s.manifest_path(snap).read_text()


def test_unknown_ids_do_not_touch_the_filesystem(tmp_path):
    assert Store(tmp_path).get("../../etc/passwd") is None


def test_measured_tokens_persist(repo, tmp_path):
    s = Store(tmp_path / "c")
    snap = s.load(repo)
    s.record_tokens(snap, 4321)
    assert Store(tmp_path / "c").load(repo).tokens == 4321


def test_file_type_is_plain():
    assert File("a", "x\n").render() == '<file path="a">\n1|x\n</file>\n'


def test_old_snapshots_are_deleted(repo, tmp_path, monkeypatch):
    monkeypatch.setattr("savant_oracle.cache.KEEP", 2)
    s = Store(tmp_path / "c")
    for i in range(4):
        (repo / "README.md").write_text(f"{i}\n")
        last = s.load(repo, refresh=True)
        s.manifest_path(last)
    assert len(list((tmp_path / "c").glob("*.json.gz"))) == 2
    assert Store(tmp_path / "c").get(last.id)
