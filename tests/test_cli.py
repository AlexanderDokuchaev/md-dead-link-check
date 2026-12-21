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
    async def check(links, config):
        return [LinkStatus(link, Status.ERROR, "404") for link in links]

    filename = str(Path("README.md").resolve()) if name == "absolute" else name
    monkeypatch.setattr(sys, "argv", ["checker", filename])
    monkeypatch.setattr("md_dead_link_check.link_checker.async_check_links", check)
    assert main() == 1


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
