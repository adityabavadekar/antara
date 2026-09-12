"""Kaggle publish: slug construction, metadata, and create-vs-version."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from antara.data import publish as pub


def test_metadata_shape(tmp_path: Path) -> None:
    """The CLI requires this file beside the payload, with the slug as `id`."""
    dst = pub.write_metadata(tmp_path, "owner/antara-goes19-frames", "Antara goes19 TIR frames")
    meta = json.loads(dst.read_text())
    assert meta["id"] == "owner/antara-goes19-frames"
    assert meta["title"] == "Antara goes19 TIR frames"
    assert meta["licenses"] == [{"name": "other"}]


def test_metadata_is_not_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`dataset-metadata.json` is config, not a frame, so it must not be counted."""
    # write_bytes, not write_text: Windows translates "\n" to "\r\n" and the byte count shifts.
    (tmp_path / "a.npz").write_bytes(b"x" * 10)
    (tmp_path / "index.csv").write_bytes(b"sensor\n")

    monkeypatch.setattr(pub, "owned", lambda: set())
    monkeypatch.setattr(pub, "run", lambda args, timeout=3600: (0, "ok"))

    r = pub.publish(tmp_path, "o/s", "T", "notes")
    assert r.files == 2
    assert r.bytes == 10 + len(b"sensor\n")


def test_new_slug_creates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a.npz").write_bytes(b"x")
    seen: list[list[str]] = []
    monkeypatch.setattr(pub, "owned", lambda: set())
    monkeypatch.setattr(pub, "run", lambda args, timeout=3600: (seen.append(args), (0, "ok"))[1])

    assert pub.publish(tmp_path, "o/new", "T", "notes").action == "create"
    assert seen[0][:2] == ["datasets", "create"]


def test_existing_slug_versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A re-run adds a version rather than a second dataset."""
    (tmp_path / "a.npz").write_bytes(b"x")
    seen: list[list[str]] = []
    monkeypatch.setattr(pub, "owned", lambda: {"o/have"})
    monkeypatch.setattr(pub, "run", lambda args, timeout=3600: (seen.append(args), (0, "ok"))[1])

    assert pub.publish(tmp_path, "o/have", "T", "my notes").action == "version"
    assert seen[0][:2] == ["datasets", "version"]
    assert "my notes" in seen[0]


def test_keep_tabular_always_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without it Kaggle rewrites `index.csv`, the corpus's source of truth."""
    (tmp_path / "a.npz").write_bytes(b"x")
    seen: list[list[str]] = []
    monkeypatch.setattr(pub, "owned", lambda: set())
    monkeypatch.setattr(pub, "run", lambda args, timeout=3600: (seen.append(args), (0, "ok"))[1])

    pub.publish(tmp_path, "o/s", "T", "n")
    assert "--keep-tabular" in seen[0]


def test_failure_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a.npz").write_bytes(b"x")
    monkeypatch.setattr(pub, "owned", lambda: set())
    monkeypatch.setattr(pub, "run", lambda args, timeout=3600: (1, "403 Forbidden"))

    with pytest.raises(RuntimeError, match="403"):
        pub.publish(tmp_path, "o/s", "T", "n")


def test_empty_dir_refuses(tmp_path: Path) -> None:
    """Publishing nothing would version a good dataset into an empty one."""
    with pytest.raises(ValueError):
        pub.publish(tmp_path, "o/s", "T", "n")


def test_ambiguous_ownership_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed listing cannot read as absent, since create over an existing slug fails."""
    monkeypatch.setattr(pub, "run", lambda args, timeout=300: (1, "network down"))
    with pytest.raises(RuntimeError, match="cannot list"):
        pub.owned()


def test_stage_puts_frames_in_a_subfolder(tmp_path: Path) -> None:
    """Frames in one folder, so the metadata is not buried among hundreds of rows."""
    src = tmp_path / "frames"
    src.mkdir()
    (src / "a.npz").write_bytes(b"x")
    (src / "b.npz").write_bytes(b"y")
    (src / "index.csv").write_text("sensor\n")

    up = pub.stage(src, tmp_path / "up", "frames")
    assert {p.name for p in (up / "frames").iterdir()} == {"a.npz", "b.npz"}
    assert (up / "index.csv").is_file()
    assert not (up / "a.npz").exists()


def test_stage_does_not_duplicate_bytes(tmp_path: Path) -> None:
    """Hardlinks, so restructuring a multi-GB corpus costs nothing."""
    src = tmp_path / "frames"
    src.mkdir()
    (src / "a.npz").write_bytes(b"x" * 1000)

    up = pub.stage(src, tmp_path / "up", "frames")
    linked = (up / "frames" / "a.npz").stat()
    original = (src / "a.npz").stat()
    if not original.st_ino:
        pytest.skip("no inode numbers on this filesystem")
    assert linked.st_ino == original.st_ino


def test_stage_is_idempotent(tmp_path: Path) -> None:
    """A re-publish drops frames from the previous staging."""
    src = tmp_path / "frames"
    src.mkdir()
    (src / "a.npz").write_bytes(b"x")

    pub.stage(src, tmp_path / "up", "frames")
    (src / "a.npz").unlink()
    (src / "b.npz").write_bytes(b"y")
    up = pub.stage(src, tmp_path / "up", "frames")
    assert {p.name for p in (up / "frames").iterdir()} == {"b.npz"}


def test_fetch_log_keeps_only_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`kernels output` pulls the whole corpus, so only the log is kept."""
    from antara import kaggle as kg

    def fake(*args: str, timeout: int = 900) -> tuple[int, str]:
        dest = Path(args[args.index("-p") + 1])
        (dest / "run.log").write_text('[{"data": "hello", "stream_name": "stdout"}]')
        (dest / "frame.npz").write_bytes(b"x" * 5000)
        (dest / "data").mkdir()
        (dest / "data" / "big.npz").write_bytes(b"y" * 5000)
        return 0, ""

    monkeypatch.setattr(kg, "kaggle", fake)
    dst = tmp_path / "logs"
    tail = kg.fetch_log("owner/kernel", dst)

    assert {p.name for p in dst.iterdir()} == {"run.log"}
    assert "hello" in tail


def test_cli_resolves_from_the_venv() -> None:
    """The pinned copy: this CLI's behaviour is version-specific."""
    if not (Path(sys.executable).parent / "kaggle").exists():
        pytest.skip("kaggle CLI not installed; needs the orchestrate extra")
    cmd = pub._kaggle()
    assert cmd[0].endswith("kaggle")
    assert "tool" not in cmd


def test_missing_cli_says_how_to_fix_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pub.shutil, "which", lambda _: None)
    monkeypatch.setattr(pub.sys, "executable", "/nonexistent/python")
    with pytest.raises(RuntimeError, match="orchestrate"):
        pub._kaggle()


def test_owner_is_not_hardcoded() -> None:
    """A clone publishes under its own account."""
    import yaml

    root = Path(__file__).resolve().parents[1]
    cfg = yaml.safe_load((root / "params.yaml").read_text())["publish"]
    assert cfg["owner"] is None
    assert "{owner}" in cfg["slug_template"]

    meta = json.loads((root / "scripts" / "kernel" / "kernel-metadata.json").read_text())
    assert meta["id"].startswith("OWNER/")
