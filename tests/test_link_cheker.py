import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import pytest
from aiohttp import ClientResponseError
from aiohttp import RequestInfo
from aiohttp.client_exceptions import NonHttpUrlClientError
from pytest_mock import MockerFixture
from yarl import URL

from md_dead_link_check import link_checker
from md_dead_link_check.config import Config
from md_dead_link_check.link_checker import LinkStatus
from md_dead_link_check.link_checker import MarkdownInfo
from md_dead_link_check.link_checker import Status
from md_dead_link_check.link_checker import StatusInfo
from md_dead_link_check.link_checker import async_check_links
from md_dead_link_check.link_checker import check_all_links
from md_dead_link_check.link_checker import check_web_links
from md_dead_link_check.preprocess import LinkInfo
from md_dead_link_check.preprocess import process_md_file

ERROR_404 = [
    "https://github.com/AlexanderDokuchaev/FAILELINK",
    "https://github.com/AlexanderDokuchaev/FAILED",
    "https://example.com/(bracket)",
    "https://not_exist_github.githubcom/",
]
CLIENT_CONNECTION_ERROR = [
    "error://urls/",
]


@pytest.fixture(autouse=True)
def session_mock(mocker: MockerFixture):
    requests = []

    @asynccontextmanager
    async def request(method, url, **kwargs):
        requests.append((method, url))
        if url in CLIENT_CONNECTION_ERROR:
            raise NonHttpUrlClientError(URL(url))
        response = mocker.Mock(status=200)
        if url in ERROR_404:
            response.status = 404
            response.raise_for_status.side_effect = ClientResponseError(
                RequestInfo(url=URL(url), method=method, headers={}), (), status=404, message="Not Found"
            )
        yield response

    mocker.patch("aiohttp.ClientSession.get", side_effect=partial(request, "GET"))
    mocker.patch("aiohttp.ClientSession.head", side_effect=partial(request, "HEAD"))
    return requests


@pytest.mark.parametrize(
    "url, msg",
    (
        ("https://github.com/AlexanderDokuchaev", None),
        ("https://github.com/AlexanderDokuchaev/FAILELINK", "404: Not Found"),
    ),
)
def test_check_link(url, msg):
    config = Config()
    data = {"test.md": MarkdownInfo("test.md", links=[LinkInfo(url, Path("test.md"), 0)])}
    [r] = check_web_links(data, config, ["test.md"])
    assert r.msg == msg


TEST_FILES = [Path("tests/test_md_files/fail.md"), Path("tests/test_md_files/a.md")]


def test_fails():
    path = "tests/test_md_files/fail.md"
    root_dir = Path(__file__).parent.parent
    md_data = {path: process_md_file(Path(path), root_dir)}
    ret = check_all_links(md_data, Config(), root_dir, list(md_data.keys()), TEST_FILES)

    # Output message depends on proxy settings
    ret[1].msg = None
    ret[1].status = None
    ret[7].msg = None
    ret[7].status = None
    ref = [
        StatusInfo(
            link_info=LinkInfo(
                link="https://github.com/AlexanderDokuchaev/FAILED",
                location=Path("tests/test_md_files/fail.md"),
                line_num=3,
            ),
            status=Status.ERROR,
            msg="404: Not Found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="https://not_exist_github.githubcom/",
                location=Path("tests/test_md_files/fail.md"),
                line_num=4,
            ),
            status=None,
            msg=None,
        ),
        StatusInfo(
            link_info=LinkInfo(link="/test/fail.md1", location=Path("tests/test_md_files/fail.md"), line_num=8),
            status=Status.ERROR,
            msg="Path not found",
        ),
        StatusInfo(
            link_info=LinkInfo(link="fail.md1", location=Path("tests/test_md_files/fail.md"), line_num=9),
            status=Status.ERROR,
            msg="Path not found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="/tests/test_md_files/fail.md#fail",
                location=Path("tests/test_md_files/fail.md"),
                line_num=13,
            ),
            status=Status.ERROR,
            msg="Fragment not found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="not_exist_dir",
                location=Path("tests/test_md_files/fail.md"),
                line_num=15,
            ),
            status=Status.ERROR,
            msg="Path not found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="error://urls/",
                location=Path("tests/test_md_files/fail.md"),
                line_num=17,
            ),
            status=Status.ERROR,
            msg="error://urls/",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="https://example.com/(bracket)",
                location=Path("tests/test_md_files/fail.md"),
                line_num=19,
            ),
            msg=None,
            status=None,
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="https://example.com]https://example.com",
                location=Path("tests/test_md_files/fail.md"),
                line_num=21,
            ),
            status=Status.ERROR,
            msg="Error parsing link",
        ),
    ]
    assert ret == ref


@pytest.mark.parametrize(
    "files, directories",
    (
        ([], []),
        (["LICENSE"], ["."]),
        (
            ["assets/icons/a.png", "assets/icons/b.png", "assets/fonts/bold.ttf", "assets/icons/a.png"],
            [".", "assets", "assets/icons", "assets/fonts"],
        ),
    ),
    ids=["empty", "root_file", "shared_ancestors_and_duplicates"],
)
def test_index_repo_paths(files, directories):
    paths = [Path(name) for name in files]
    assert link_checker._index_repo_paths(paths) == {Path(name) for name in files + directories}


def test_index_repo_paths_lazy_reuse(tmp_path, mocker: MockerFixture):
    index = mocker.spy(link_checker, "_index_repo_paths")
    source = Path("docs/index.md")
    target = Path("docs/guide.md")
    files = [source, target, Path("assets/icons/logo.png")]
    guide = LinkInfo("guide.md", source, 1)
    markdowns = {
        source.as_posix(): MarkdownInfo(source, links=[guide]),
        target.as_posix(): MarkdownInfo(target),
    }
    config = Config(check_web_links=False)
    expected = [StatusInfo(guide, Status.OK)]
    assert link_checker.check_path_links(markdowns, tmp_path, config, files) == expected
    index.assert_not_called()

    logo = LinkInfo("../assets/icons/logo.png", source, 2)
    directory = LinkInfo("/assets/", target, 1)
    markdowns[source.as_posix()].links.append(logo)
    markdowns[target.as_posix()].links.append(directory)
    expected.extend([StatusInfo(logo, Status.OK), StatusInfo(directory, Status.OK)])
    assert link_checker.check_path_links(markdowns, tmp_path, config, files) == expected
    index.assert_called_once_with(files)


@dataclass
class PathLinkCase:
    name: str
    link: str
    files_in_repo: list[Path]
    status: Status
    msg: str | None = None

    def __str__(self) -> str:
        return self.name


@pytest.mark.parametrize(
    "case",
    (
        PathLinkCase(
            "prefix_of_filename",
            "dir/file.pn",
            [Path("tests/test_md_files/dir/file.png")],
            Status.ERROR,
            "Path not found",
        ),
        PathLinkCase(
            "file_without_extension",
            "dir/file",
            [Path("tests/test_md_files/dir/file.png")],
            Status.ERROR,
            "Path not found",
        ),
        PathLinkCase(
            "prefix_of_dirname",
            "di",
            [Path("tests/test_md_files/dir/file.png")],
            Status.ERROR,
            "Path not found",
        ),
        PathLinkCase(
            "dir_prefix_of_other_dir",
            "dir",
            [Path("tests/test_md_files/dirty/file.png")],
            Status.ERROR,
            "Path not found",
        ),
        PathLinkCase(
            "exact_file",
            "dir/file.png",
            [Path("tests/test_md_files/dir/file.png")],
            Status.OK,
            None,
        ),
        PathLinkCase(
            "exact_file_among_many",
            "dir/file.png",
            [Path("tests/test_md_files/other/img.png"), Path("tests/test_md_files/dir/file.png")],
            Status.OK,
            None,
        ),
        PathLinkCase(
            "directory",
            "dir",
            [Path("tests/test_md_files/dir/file.png")],
            Status.OK,
            None,
        ),
        PathLinkCase(
            "nested_directory",
            "a/b",
            [Path("tests/test_md_files/a/b/c/file.png")],
            Status.OK,
            None,
        ),
    ),
    ids=str,
)
def test_path_link_prefix_not_silently_accepted(case: PathLinkCase):
    root_dir = Path(__file__).parent.parent
    md_path = "tests/test_md_files/prefix.md"
    link_info = LinkInfo(case.link, Path(md_path), 1)
    md_data = {md_path: MarkdownInfo(Path(md_path), links=[link_info])}
    ret = check_all_links(md_data, Config(check_web_links=False), root_dir, [md_path], case.files_in_repo)
    assert ret == [StatusInfo(link_info, case.status, case.msg)]


@pytest.mark.parametrize(
    "link, message",
    (
        ("#CAF%C3%89", None),
        ("../%C3%A9%20%23.md#CAF%C3%89", None),
        ("/docs/../é%20%23.md#caf%C3%A9", None),
        ("/é%20%23.md#missing", "Fragment not found"),
        ("/assets%20dir/", None),
        ("%2Fasset.png", None),
        ("%2Froot.png", "Path not found"),
        ("/%2Froot.png", None),
        ("/%2E%2E/outside.md", "Path not found"),
    ),
)
def test_local_url_resolution(tmp_path, link, message):
    source = Path("docs/index.md")
    target = Path("é #.md")
    info = LinkInfo(link, source, 1)
    markdowns = {
        source.as_posix(): MarkdownInfo(source, fragments=["café"], links=[info]),
        target.as_posix(): MarkdownInfo(target, fragments=["café"]),
    }
    files = [source, target, Path("assets dir/img.png"), Path("docs/asset.png"), Path("root.png")]
    result = check_all_links(markdowns, Config(check_web_links=False), tmp_path, list(markdowns), files)
    assert result == [StatusInfo(info, Status.ERROR if message else Status.OK, message)]


@pytest.mark.parametrize(
    "link, message",
    (
        ("/alias.md#missing", "Fragment not found"),
        ("../alias.md#heading", None),
        ("/docs/../alias.md#missing", "Fragment not found"),
        ("/tracked.txt", None),
        ("/untracked.txt", "Path not added to repository"),
        ("/outside.txt", "Path not found"),
    ),
)
def test_symlink_resolution(tmp_path, link, message):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "content.txt").write_text("# Heading\n", encoding="utf8")
    (root / "local.txt").touch()
    (tmp_path / "external.txt").touch()
    (root / "alias.md").symlink_to("content.txt")
    (root / "tracked.txt").symlink_to("local.txt")
    (root / "untracked.txt").symlink_to("content.txt")
    (root / "outside.txt").symlink_to("../external.txt")

    source = Path("docs/index.md")
    info = LinkInfo(link, source, 1)
    markdowns = {
        source.as_posix(): MarkdownInfo(source, links=[info]),
        "alias.md": process_md_file(Path("alias.md"), root),
    }
    files = [source, Path("alias.md"), Path("content.txt"), Path("tracked.txt"), Path("outside.txt")]
    result = link_checker.check_path_links(markdowns, root, Config(), files)
    assert result == [StatusInfo(info, Status.ERROR if message else Status.OK, message)]


@pytest.mark.parametrize(
    "candidate, expected",
    (
        ("jump/guide.md", "docs/deep/guide.md"),
        ("jump/../guide.md", "docs/guide.md"),
        ("jump/../../guide.md", "guide.md"),
        ("jump/../next/../guide.md", "assets/guide.md"),
    ),
)
def test_resolve_candidate_with_windows_normalization(tmp_path, monkeypatch, candidate, expected):
    (tmp_path / "docs/deep").mkdir(parents=True)
    (tmp_path / "assets/deep").mkdir(parents=True)
    (tmp_path / "jump").symlink_to("docs/deep", target_is_directory=True)
    (tmp_path / "docs/next").symlink_to("../assets/deep", target_is_directory=True)
    target = tmp_path / expected
    target.touch()
    resolve = Path.resolve

    def normalize_then_resolve(path, strict=False):
        return resolve(Path(os.path.normpath(path)), strict=strict)

    monkeypatch.setattr(Path, "resolve", normalize_then_resolve)
    assert link_checker._resolve_candidate(tmp_path / candidate) == resolve(target)


@pytest.mark.parametrize("link", ["jump/../guide.md", "/jump/../guide.md"])
def test_parent_after_symlink_outside_repo(tmp_path, link):
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "deep").mkdir()
    (tmp_path / "guide.md").touch()
    (root / "jump").symlink_to("../deep", target_is_directory=True)
    (root / "guide.md").touch()

    source = Path("index.md")
    guide = Path("guide.md")
    info = LinkInfo(link, source, 1)
    markdowns = {
        source.as_posix(): MarkdownInfo(source, links=[info]),
        guide.as_posix(): MarkdownInfo(guide),
    }
    result = link_checker.check_path_links(markdowns, root, Config(), [source, guide, Path("jump")])
    assert result == [StatusInfo(info, Status.ERROR, "Path not found")]


def test_exclude_files():
    path = "tests/test_md_files/fail.md"
    root_dir = Path(__file__).parent.parent
    md_data = {path: process_md_file(Path(path), root_dir)}
    ret = check_all_links(md_data, Config(exclude_files=[path]), root_dir, [path], TEST_FILES)
    assert ret == []


@pytest.mark.parametrize(
    "exclude_links",
    (
        ["https://github.com/AlexanderDokuchaev/FAILED", "fail.md1", "/test/fail.md1"],
        ["https://github.com/AlexanderDokuchaev/*", "*.md1"],
    ),
    ids=["no_wildcard", "wildcard"],
)
def test_exclude_links(exclude_links):
    path = "tests/test_md_files/fail.md"
    root_dir = Path(__file__).parent.parent
    md_data = {path: process_md_file(Path(path), root_dir)}
    ret = check_all_links(
        md_data,
        Config(exclude_links=exclude_links),
        root_dir,
        list(md_data.keys()),
        TEST_FILES,
    )

    # Output message depends on proxy settings
    ret[0].status = None
    ret[0].msg = None
    ret[4].status = None
    ret[4].msg = None

    ref = [
        StatusInfo(
            link_info=LinkInfo(
                link="https://not_exist_github.githubcom/", location=Path("tests/test_md_files/fail.md"), line_num=4
            ),
            status=None,
            msg=None,
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="/tests/test_md_files/fail.md#fail",
                location=Path("tests/test_md_files/fail.md"),
                line_num=13,
            ),
            status=Status.ERROR,
            msg="Fragment not found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="not_exist_dir",
                location=Path("tests/test_md_files/fail.md"),
                line_num=15,
            ),
            status=Status.ERROR,
            msg="Path not found",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="error://urls/",
                location=Path("tests/test_md_files/fail.md"),
                line_num=17,
            ),
            status=Status.ERROR,
            msg="error://urls/",
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="https://example.com/(bracket)",
                location=Path("tests/test_md_files/fail.md"),
                line_num=19,
            ),
            status=None,
            msg=None,
        ),
        StatusInfo(
            link_info=LinkInfo(
                link="https://example.com]https://example.com",
                location=Path("tests/test_md_files/fail.md"),
                line_num=21,
            ),
            status=Status.ERROR,
            msg="Error parsing link",
        ),
    ]
    assert ret == ref


@pytest.mark.parametrize(
    "count, delay, budget, waits",
    [
        (0, 5, 100, []),
        (2, 5, 100, []),
        (3, 5, 100, [5]),
        (6, 5, 100, [5, 5]),
        (8, 5, 7, [5, 2]),
        (6, 0, 100, []),
        (6, 5, 0, []),
    ],
)
def test_batch_delays(count, delay, budget, waits, mocker):
    sleep = mocker.patch("asyncio.sleep")
    links = [f"https://example.com/{index}" for index in range(count)]
    config = Config(throttle_groups=2, throttle_delay=delay, throttle_max_delay=budget)
    results = asyncio.run(async_check_links(links, config))
    assert results == [LinkStatus(link, Status.OK) for link in links]
    assert sleep.await_args_list == [mocker.call(seconds) for seconds in waits]


def test_host_batches_wait_for_all_checks(mocker):
    links = [f"https://example.com/{index}" for index in range(6)]
    config = Config(throttle_groups=2, throttle_delay=5, throttle_max_delay=5)
    started = []
    finished = []
    sessions = set()
    sleep = mocker.patch("asyncio.sleep")
    partner_finished = [asyncio.Event() for _ in range(3)]

    async def check(link, session, config):
        sessions.add(session)
        assert session.connector.limit == 100
        assert session.connector.limit_per_host == 2
        batch, position = divmod(links.index(link), 2)
        assert len(finished) == batch * 2
        assert sleep.await_count == min(batch, 1)
        started.append(link)
        if position == 0:
            await partner_finished[batch].wait()
        else:
            partner_finished[batch].set()
        finished.append(link)
        return LinkStatus(link, Status.OK)

    mocker.patch.object(link_checker, "process_link", check)
    asyncio.run(asyncio.wait_for(async_check_links(links, config), timeout=2))
    [session] = sessions
    assert session.closed
    assert started == links
    sleep.assert_awaited_once_with(5)


def test_hosts_have_independent_waits(mocker):
    links = ["https://one.test/a", "https://two.test/a", "http://one.test:8080/b", "https://two.test/b"]
    config = Config(throttle_groups=1, throttle_delay=5, throttle_max_delay=3)
    waits = []

    async def run():
        both_waiting = asyncio.Event()

        async def pause(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                both_waiting.set()
            await both_waiting.wait()

        mocker.patch("asyncio.sleep", pause)
        async with asyncio.timeout(2):
            return await async_check_links(links, config)

    assert asyncio.run(run()) == [LinkStatus(link, Status.OK) for link in links]
    assert waits == [3, 3]


def test_retry_counts_as_one_link(session_mock, mocker):
    missing = ERROR_404[2]
    forced = "https://example.com/forced"
    config = Config(throttle_groups=1, throttle_delay=5, force_get_requests_for_links=[forced])
    sleep = mocker.patch("asyncio.sleep")
    path = "test.md"
    links = [LinkInfo(url, Path(path), line) for line, url in enumerate([missing, forced, missing])]
    results = check_web_links({path: MarkdownInfo(path, links=links)}, config, [path])
    assert [result.status for result in results] == [Status.ERROR, Status.OK, Status.ERROR]
    assert session_mock == [("HEAD", missing), ("GET", missing), ("GET", forced)]
    sleep.assert_awaited_once_with(5)


def test_timeout_completes_batch(mocker):
    slow = "https://example.com/slow"
    forced = "https://example.com/forced"
    config = Config(throttle_groups=1, force_get_requests_for_links=[forced])
    mocker.patch("aiohttp.ClientSession.head", side_effect=TimeoutError)
    sleep = mocker.patch("asyncio.sleep")
    results = asyncio.run(async_check_links([slow, forced], config))
    assert results == [LinkStatus(slow, Status.WARNING, link_checker.MSG_TIMEOUT), LinkStatus(forced, Status.OK)]
    sleep.assert_awaited_once_with(config.throttle_delay)
