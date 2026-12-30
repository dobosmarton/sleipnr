"""Offline tests of the questions about the files a project shares."""

import shlex
from pathlib import Path

import pytest
from fakes import FakeScreen, Repository
from lib.server_config import Source
from lib.sources import folder_name
from steps import choose_files
from steps.choose_files import choose_shared_files

ADDRESS = "https://example.com/me/app.git"


@pytest.fixture
def app(tmp_path: Path) -> Repository:
    app = Repository.create(tmp_path.resolve() / "app")
    app.write(".env", "12345")
    app.write("data/table", "")
    app.write("data/deep/part", "")
    return app


@pytest.fixture
def screen() -> FakeScreen:
    return FakeScreen()


@pytest.fixture
def source(app: Repository) -> Source:
    return Source(place=str(app.folder))


def shared(source: Source) -> tuple[list[str], list[str]]:
    return source.private_files, source.shared_files


class TestChoosing:
    @pytest.mark.parametrize(
        ("answer", "keys", "others"),
        [
            ("marked", [".env"], ["data"]),
            ("none", [], []),
            ("all", [".env"], ["data"]),
            (".env", [".env"], []),
            ("data/ , .env", [".env"], ["data"]),
            ("data/deep", [], ["data/deep"]),
        ],
    )
    def test_the_answer_decides(
        self,
        screen: FakeScreen,
        source: Source,
        answer: str,
        keys: list[str],
        others: list[str],
    ) -> None:
        screen.answers = [answer]
        assert shared(choose_shared_files(screen, source, None)) == (keys, others)

    def test_the_table_says_what_would_happen(
        self, screen: FakeScreen, source: Source
    ) -> None:
        choose_shared_files(screen, source, None)
        assert "✓    5 bytes  .env  only to the server" in screen.shown[0]
        assert "✓    0 bytes  data/  both ways" in screen.shown[0]

    def test_a_limited_key_is_shown_in_the_table(
        self, screen: FakeScreen, app: Repository, source: Source
    ) -> None:
        app.write(".env.sleipnr", "limited")
        choose_shared_files(screen, source, None)
        assert "which gets .env.sleipnr instead" in screen.shown[0]

    @pytest.mark.parametrize("wrong", ["xenv", "kept.txt", "../app/.env", "data/no"])
    def test_a_name_that_is_not_ignored_is_asked_for_again(
        self, screen: FakeScreen, source: Source, wrong: str
    ) -> None:
        screen.answers = [wrong, ".env"]
        assert shared(choose_shared_files(screen, source, None)) == ([".env"], [])
        assert screen.shown[-1] == f"{wrong} isn't one of these files."

    def test_the_next_time_your_choice_is_marked(
        self, screen: FakeScreen, source: Source
    ) -> None:
        screen.answers = ["data/deep"]
        chosen = choose_shared_files(screen, source, None)
        assert choose_shared_files(screen, chosen, None) == chosen
        table = screen.shown[-2]
        assert "✓    0 bytes  data/deep/  both ways" in table
        assert "    5 bytes  .env\n" in table

    def test_what_git_no_longer_ignores_is_no_longer_shared(
        self, screen: FakeScreen, source: Source
    ) -> None:
        before = source.model_copy(update={"private_files": ["kept.txt", ".env"]})
        assert shared(choose_shared_files(screen, before, None)) == ([".env"], [])

    def test_without_ignored_files_there_is_no_question(
        self, screen: FakeScreen, tmp_path: Path
    ) -> None:
        empty = Repository.create(tmp_path / "empty")
        choose_shared_files(screen, Source(place=str(empty.folder)), None)
        assert screen.questions == []


class TestAddress:
    @pytest.mark.parametrize(
        "origin",
        [
            "git@example.com:me/app",
            "https://token@example.com/Me/App.git",
            "ssh://git@alias:22/me/app.git",
        ],
    )
    def test_a_copy_on_this_mac_has_the_files(
        self, screen: FakeScreen, app: Repository, origin: str
    ) -> None:
        app.git("remote", "add", "origin", origin)
        screen.answers = [str(app.folder), ".env"]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen.folder == str(app.folder)
        assert shared(chosen) == ([".env"], [])

    def test_the_folder_on_this_mac_can_have_another_name(
        self, screen: FakeScreen, tmp_path: Path
    ) -> None:
        mine = Repository.create(tmp_path.resolve() / "my own name")
        mine.write(".env", "")
        mine.git("remote", "add", "origin", ADDRESS)
        screen.answers = [f"'{mine.folder}'", ".env"]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen.folder == str(mine.folder)
        assert folder_name(chosen) == "app"

    @pytest.mark.parametrize(
        "origin", ["https://example.com/me/other", "https://example.com/you/app.git"]
    )
    def test_the_keys_of_another_project_are_not_shared(
        self, screen: FakeScreen, app: Repository, origin: str
    ) -> None:
        app.git("remote", "add", "origin", origin)
        screen.answers = [str(app.folder), "/not/there", "none"]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen == Source(place=ADDRESS)
        assert f"isn't a copy of {ADDRESS}" in screen.shown[1]
        assert "There is no /not/there" in screen.shown[2]

    def test_only_you_can_say_what_a_copy_without_an_address_is(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        screen.answers = [str(app.folder), ".env"]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert "doesn't say where it comes from" in screen.questions[1]
        assert chosen.folder == str(app.folder)
        screen.says_yes = False
        screen.answers = [str(app.folder), "none"]
        assert choose_shared_files(screen, Source(place=ADDRESS), None).folder is None


class TestOnlyAFile:
    """Dragged in by itself, for a project that has only a Git address."""

    @pytest.fixture(autouse=True)
    def tracked(self, monkeypatch: pytest.MonkeyPatch) -> set[str]:
        names = {"kept.txt"}
        monkeypatch.setattr(choose_files, "tracked_at", lambda *_all: names)
        return names

    @pytest.fixture
    def loose(self, tmp_path: Path) -> Path:
        folder = tmp_path.resolve() / "my keys"
        folder.mkdir()
        (folder / ".env").write_text("12345")
        (folder / "start.sh").write_text("")
        return folder

    @pytest.mark.parametrize("written", ["{}", "'{}'"])
    def test_it_goes_to_the_project_without_any_repository(
        self, screen: FakeScreen, loose: Path, written: str
    ) -> None:
        screen.answers = [written.format(loose / ".env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen.folder == str(loose)
        assert shared(chosen) == ([".env"], [])
        assert "arrives as ~/work/app/.env, only to the server" in screen.shown[1]
        assert screen.questions[-1] == "Share this with app?"

    def test_enter_keeps_it_the_next_time(
        self, screen: FakeScreen, loose: Path
    ) -> None:
        screen.answers = [str(loose / ".env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert choose_shared_files(screen, chosen, None) == chosen

    def test_no_file_that_comes_this_way_ever_comes_back(
        self, screen: FakeScreen, loose: Path
    ) -> None:
        """An agent could change a program that you start on this Mac."""
        screen.answers = [f"'{loose}/.env' '{loose}/start.sh'"]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert shared(chosen) == ([".env", "start.sh"], [])
        assert not chosen.shared.may_come_back("start.sh")

    def test_a_no_shares_nothing(self, screen: FakeScreen, loose: Path) -> None:
        screen.says_yes = False
        screen.answers = [str(loose / ".env"), "none"]
        assert choose_shared_files(screen, Source(place=ADDRESS), None).folder is None

    def test_a_file_that_git_keeps_there_is_refused(
        self, screen: FakeScreen, loose: Path, tracked: set[str]
    ) -> None:
        """An agent could publish the key together with the code."""
        tracked.add(".env")
        screen.answers = [str(loose / ".env"), "none"]
        assert choose_shared_files(screen, Source(place=ADDRESS), None).folder is None
        assert "could be published" in screen.shown[-1]

    def test_its_place_in_a_copy_is_kept(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        app.write("web/.env", "")
        screen.answers = [str(app.folder / "web/.env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen.folder == str(app.folder)
        assert shared(chosen) == (["web/.env"], [])

    def test_one_of_another_project_goes_to_the_top_with_a_warning(
        self, screen: FakeScreen, app: Repository
    ) -> None:
        app.git("remote", "add", "origin", "https://example.com/me/other")
        app.write("web/.env", "")
        screen.answers = [str(app.folder / "web/.env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert chosen.folder == str(app.folder / "web")
        assert shared(chosen) == ([".env"], [])
        assert "belongs to another project" in screen.shown[-1]

    def test_the_server_gets_a_limited_key_that_is_next_to_it(
        self, screen: FakeScreen, loose: Path
    ) -> None:
        (loose / ".env.sleipnr").write_text("limited")
        screen.answers = [str(loose / ".env.sleipnr"), str(loose / ".env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert "Drag in .env instead" in screen.shown[1]
        assert "which gets .env.sleipnr instead" in screen.shown[2]
        assert shared(chosen) == ([".env"], [])

    def test_links_and_files_of_two_folders_are_refused(
        self, screen: FakeScreen, loose: Path, tmp_path: Path
    ) -> None:
        (loose / "link").symlink_to(loose / ".env")
        other = tmp_path / "other"
        other.write_text("")
        screen.answers = [
            str(loose / "link"),
            shlex.join([str(loose / ".env"), str(other)]),
            "none",
        ]
        assert choose_shared_files(screen, Source(place=ADDRESS), None).folder is None
        assert "can't be shared: a link" in screen.shown[1]
        assert "in different places" in screen.shown[2]

    def test_a_folder_that_git_does_not_know_needs_the_file_itself(
        self, screen: FakeScreen, loose: Path
    ) -> None:
        screen.answers = [str(loose), str(loose / ".env")]
        chosen = choose_shared_files(screen, Source(place=ADDRESS), None)
        assert "Drag in the file itself" in screen.shown[1]
        assert shared(chosen) == ([".env"], [])
