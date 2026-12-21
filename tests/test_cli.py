import sys
from pathlib import Path

import pytest
from git import Repo

from md_dead_link_check.__main__ import main
from md_dead_link_check.config import Config
from md_dead_link_check.config import get_config
from md_dead_link_check.link_checker import LinkStatus
from md_dead_link_check.link_checker import Status


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with Repo.init(tmp_path) as repository:
        Path("README.md").write_text("[test](https://example.org/missing)")
        repository.index.add(["README.md"])
        yield repository


@pytest.mark.parametrize("name", ["README.md", "./README.md", "absolute"])
def test_web_file_selection(repo, name, monkeypatch):
    async def check(links, config, *, debug=False):
        return [LinkStatus(link, Status.ERROR, "404") for link in links]

    filename = str(Path("README.md").resolve()) if name == "absolute" else name
    monkeypatch.setattr(sys, "argv", ["checker", filename])
    monkeypatch.setattr("md_dead_link_check.link_checker.async_check_links", check)
    assert main() == 1


def test_debug_statistics(repo, monkeypatch, mocker, capsys):
    Path("README.md").write_text(
        "[missing](https://example.org/missing)\n[duplicate](https://example.org/missing)\n"
        "[slow](https://example.org/slow)\n[ok](https://example.org/ok)\n[local](missing.md)\n"
    )
    repo.index.add(["README.md"])
    Path("pyproject.toml").write_text(
        "[tool.md_dead_link_check]\nthrottle_groups = 2\nthrottle_delay = 5\nthrottle_max_delay = 3\n"
    )

    async def check(link, session, config):
        if link.endswith("/missing"):
            return LinkStatus(link, Status.ERROR, "404: Not Found")
        if link.endswith("/slow"):
            return LinkStatus(link, Status.WARNING, "408: Timeout")
        return LinkStatus(link, Status.OK)

    mocker.patch("md_dead_link_check.link_checker.process_link", check)
    mocker.patch("asyncio.sleep")
    monkeypatch.setattr(sys, "argv", ["checker", "--no-color"])
    assert main() == 1
    normal = capsys.readouterr()
    assert normal.err == ""

    monkeypatch.setattr(sys, "argv", ["checker", "--no-color", "--debug"])
    assert main() == 1
    debug = capsys.readouterr()
    assert debug.out == normal.out
    assert "Checking 3 unique web URLs from 4 occurrences" in debug.err
    assert "Throttling example.org: 2/3 links checked, pausing for 3s" in debug.err
    assert "Links checked: 5 occurrences (OK: 1, warnings: 1, errors: 3)" in debug.err
    assert "Errors by message:\n  2 x 404: Not Found\n  1 x Path not found" in debug.err
    assert "Warnings by message:\n  1 x 408: Timeout" in debug.err

    monkeypatch.setattr(sys, "stderr", sys.stdout)
    assert main() == 1
    combined = capsys.readouterr().out
    assert combined.rindex("File:") < combined.index("Links checked:")
    assert combined.endswith("  1 x 408: Timeout\nFound 3 dead links\n")


def test_throttle_config(tmp_path):
    defaults = get_config(tmp_path, None)
    assert (defaults.throttle_groups, defaults.throttle_delay, defaults.throttle_max_delay) == (100, 20, 100)
    (tmp_path / "pyproject.toml").write_text(
        "[tool.md_dead_link_check]\nthrottle_groups = 2\nthrottle_delay = 5\nthrottle_max_delay = 7\n"
    )
    assert get_config(tmp_path, None) == Config(throttle_groups=2, throttle_delay=5, throttle_max_delay=7)


def test_symlink_file_selection(repo, monkeypatch):
    Path("docs").mkdir()
    Path("docs/content.txt").write_text("# Guide")
    Path("docs/guide.md").symlink_to("content.txt")
    Path("alias").symlink_to("docs", target_is_directory=True)
    repo.index.add(["docs/content.txt", "docs/guide.md"])
    monkeypatch.setattr(sys, "argv", ["checker", "alias/guide.md"])
    assert main() == 0


@pytest.mark.parametrize(
    "contents, section",
    [("tool = false", "tool"), ("[[tool.md_dead_link_check]]", "tool.md_dead_link_check")],
)
def test_invalid_config_section(repo, contents, section, monkeypatch, capfd):
    Path("pyproject.toml").write_text(contents)
    monkeypatch.setattr(sys, "argv", ["checker"])
    assert main() == 2
    error = capfd.readouterr().err
    assert f"pyproject.toml: `{section}` must be a TOML table" in error
    assert "[tool.md_dead_link_check]" in error


@pytest.mark.parametrize("args", [["unknown.md"], ["--config", "missing.toml"]])
def test_missing_input(repo, args, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["checker", *args])
    assert main() == 2
