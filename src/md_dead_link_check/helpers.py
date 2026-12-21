import sys
from collections import Counter
from pathlib import Path

from md_dead_link_check.link_checker import MSG_UNKNOWN_ERROR
from md_dead_link_check.link_checker import Status
from md_dead_link_check.link_checker import StatusInfo


class SpecSymbols:
    __slots__ = ["blue", "green", "yellow", "red", "clean", "ok", "fail", "split", "cat_ok", "cat_fail"]

    def __init__(self) -> None:
        self.enable()

    def enable(self) -> None:
        self.blue = "\033[1;94m"
        self.green = "\033[1;92m"
        self.yellow = "\033[1;93m"
        self.red = "\033[1;91m"
        self.clean = "\033[0m"

        if sys.platform.startswith("win"):
            self.split = "-"
            self.ok = ""
            self.fail = ""
            self.cat_fail = ""
            self.cat_ok = ""
        else:
            self.split = "•"
            self.ok = "✅ "
            self.fail = "❌ "
            self.cat_fail = " 🙀"
            self.cat_ok = " 😸"

    def disable_colors(self) -> None:
        for key in self.__slots__:
            if key not in ["split"]:
                setattr(self, key, "")


def print_debug_summary(results: list[StatusInfo]) -> None:
    counts = Counter(result.status for result in results)
    print(
        f"Links checked: {len(results)} occurrences "
        f"(OK: {counts[Status.OK]}, warnings: {counts[Status.WARNING]}, errors: {counts[Status.ERROR]})",
        file=sys.stderr,
    )
    for status, label in ((Status.ERROR, "Errors"), (Status.WARNING, "Warnings")):
        if counts[status]:
            messages = Counter(result.msg or MSG_UNKNOWN_ERROR for result in results if result.status == status)
            print(f"{label} by message:", file=sys.stderr)
            for message, count in messages.most_common():
                print(f"  {count} x {message}", file=sys.stderr)


def summary(status: list[StatusInfo], print_warn: bool, print_all: bool, no_color: bool, *, debug: bool = False) -> int:
    """Print summary.
    Returns 0 if not found any error, otherwise 1.
    """
    specs = SpecSymbols()
    if no_color:
        specs.disable_colors()
    err_nums = 0
    count_429 = 0

    for x in status:
        link_msg = (
            f"{specs.blue}File:{specs.clean} {x.link_info.get_location()}"
            f" {specs.split} {specs.blue}Link:{specs.clean} {x.link_info.link}"
        )
        if x.msg is not None and "429: too many request" in x.msg.lower():
            count_429 += 1

        if x.status == Status.ERROR:
            print(f"{link_msg} {specs.split} {specs.red}Error{specs.clean}: {x.msg}")
            err_nums += 1
        elif x.status == Status.WARNING and (print_warn or print_all):
            print(f"{link_msg} {specs.split} {specs.yellow}Warn{specs.clean}: {x.msg}")
        elif print_all:
            print(f"{link_msg} {specs.split} {specs.green}OK{specs.clean}")

    if count_429:
        print(
            f"\n{specs.yellow}WARNING:{specs.clean} "
            f'{count_429} link{"s" if count_429 > 1 else ""} returned "429: Too Many Request" respond code. '
            f"This indicates that one of the servers is being accessed too frequently.\n"
            f"To more information visit "
            "https://github.com/AlexanderDokuchaev/md-dead-link-check/#rate-limiting-and-request-throttling"
        )

    if debug:
        sys.stdout.flush()
        print_debug_summary(status)
        sys.stderr.flush()

    if err_nums:
        cat_repeat = 0 if no_color else max(min(err_nums // 10, 5), 1)
        print(f"{specs.fail}Found {err_nums} dead link{'s' if err_nums > 1 else ''}" + specs.cat_fail * cat_repeat)
        return 1
    print(f"{specs.ok}Not found dead links{specs.cat_ok}")
    return 0


def normalize_files(files: list[str], repo_dir: Path) -> list[str]:
    """Return Git-relative paths without dereferencing file symlinks."""
    return [
        (Path(filename).parent.resolve() / Path(filename).name).relative_to(repo_dir).as_posix() for filename in files
    ]
