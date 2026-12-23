"""The sandbox's project helpers (hearth/build/bin) and the project template they copy."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BIN = ROOT / "hearth/build/bin"
TEMPLATE = ROOT / "hearth/build/template"
KIT = Path(os.environ.get("HEARTH_KIT_REPO", "/mnt/nvm/repos/claude-setup"))

FAKE_BOOTSTRAP = """import sys
from pathlib import Path
target = Path(sys.argv[sys.argv.index("--target") + 1])
(target / ".pre-commit-config.yaml").write_text("repos: []\\n")
(target / ".bootstrap-args").write_text(" ".join(sys.argv[1:]))
print("Not applied or needs a person: something")
sys.exit(1)
"""


def executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


@pytest.fixture
def box(tmp_path: Path):
    """An isolated sandbox: HOME, a projects folder, a fake kit and a fake pre-commit on PATH."""
    executable(tmp_path / "std/scripts/bootstrap_repo.py", FAKE_BOOTSTRAP)
    executable(
        tmp_path / "bin/pre-commit", '#!/bin/sh\necho "$@" >> "$HOME/pre-commit.log"\n'
    )
    (tmp_path / "home").mkdir()
    (tmp_path / "projects").mkdir()
    env = {
        "PATH": f"{tmp_path}/bin:{BIN}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Box",
        "GIT_AUTHOR_EMAIL": "box@example.org",
        "GIT_COMMITTER_NAME": "Box",
        "GIT_COMMITTER_EMAIL": "box@example.org",
        "HEARTH_PROJECTS_DIR": str(tmp_path / "projects"),
        "HEARTH_TEMPLATE_DIR": str(TEMPLATE),
        "HEARTH_STD": str(tmp_path / "std"),
    }

    def run(*args: str, cwd: Path | None = None, **extra: str):
        return subprocess.run(
            list(args),
            check=False,
            cwd=cwd or tmp_path,
            env={**env, **extra},
            capture_output=True,
            text=True,
            timeout=300,
        )

    run.root = tmp_path
    run.projects = tmp_path / "projects"
    return run


def git(project: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(project), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


IDEA = 'A chore tracker & "star chart" for the kids / $(touch pwned) `id` \\1'


def test_new_project_is_a_committed_repo_with_the_hand_off_files(box):
    result = box("hearth-new-project", "chores", IDEA)

    project = box.projects / "chores"
    assert result.returncode == 0, result.stderr
    agents = (project / "AGENTS.md").read_text()
    assert f"> {IDEA}" in agents
    assert "chores" in agents
    assert "__" not in agents
    assert os.readlink(project / "CLAUDE.md") == "AGENTS.md"
    for name in ("docs/PLAN.md", "docs/PROGRESS.md", ".gitignore"):
        assert (project / name).is_file()
    for name in ("setup", "check", "run"):
        assert os.access(project / f"scripts/{name}.sh", os.X_OK)
    assert git(project, "branch", "--show-current") == "main"
    assert git(project, "status", "--porcelain") == ""
    assert git(project, "tag") == "base"
    assert git(project, "log", "--format=%s") == "chore: start chores"
    assert "--target" in (project / ".bootstrap-args").read_text()
    assert not list(box.root.rglob("pwned"))


@pytest.mark.parametrize("slug", ["", "Chores", "../up", "a/b", "-x", "x" * 60])
def test_a_bad_name_is_refused(box, slug):
    result = box("hearth-new-project", slug, "an idea")
    assert result.returncode != 0
    assert list(box.projects.iterdir()) == []


def test_an_idea_is_required_and_an_existing_project_is_not_overwritten(box):
    assert box("hearth-new-project", "chores").returncode != 0
    (box.projects / "chores").mkdir()
    (box.projects / "chores/keep").write_text("mine")
    result = box("hearth-new-project", "chores", "an idea")
    assert result.returncode != 0
    assert "exists" in result.stderr
    assert [p.name for p in (box.projects / "chores").iterdir()] == ["keep"]


def test_without_hooks_config_the_project_is_not_reported_ready(box):
    executable(box.root / "std/scripts/bootstrap_repo.py", "import sys\nsys.exit(2)\n")
    result = box("hearth-new-project", "chores", "an idea")
    assert result.returncode != 0
    assert "bootstrap" in result.stderr


@pytest.mark.checkout
def test_the_real_kit_bootstraps_the_template_and_it_passes_its_check(box):
    assert (KIT / "scripts/bootstrap_repo.py").is_file(), "set HEARTH_KIT_REPO"
    made = box(
        "hearth-new-project",
        "chores",
        "a chore tracker",
        HEARTH_STD=str(KIT),
        HEARTH_BOOTSTRAP_FLAGS="--no-run --no-install",
    )
    project = box.projects / "chores"
    assert made.returncode == 0, made.stdout + made.stderr
    assert "gitleaks" in (project / ".pre-commit-config.yaml").read_text()
    assert (project / "scripts/guards/check_parity_ledger.py").is_file()

    checked = box("hearth-check", str(project))

    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "run --all-files" in (box.root / "home/pre-commit.log").read_text()


def test_projects_lists_name_last_commit_and_status(box):
    box("hearth-new-project", "chores", "an idea")
    progress = box.projects / "chores/docs/PROGRESS.md"
    progress.write_text("# Progress\n\nStatus: API works, no UI yet\n")
    (box.projects / "not-a-repo").mkdir()

    result = box("hearth-projects")

    assert result.returncode == 0, result.stderr
    assert "chores" in result.stdout
    assert "chore: start chores" in result.stdout
    assert "API works, no UI yet" in result.stdout
    assert "not-a-repo" not in result.stdout


def test_projects_says_when_there_are_none(box):
    result = box("hearth-projects")
    assert result.returncode == 0
    assert "no projects" in result.stdout


def make_repo(box, check: str) -> Path:
    repo = box.projects / "demo"
    executable(repo / "scripts/check.sh", f"#!/bin/bash\n{check}\n")
    box("git", "init", "-q", "-b", "main", str(repo))
    box("git", "-C", str(repo), "add", "-A")
    box("git", "-C", str(repo), "commit", "-q", "-m", "chore: x")
    return repo


def test_check_runs_on_a_fresh_clone_of_the_commit(box):
    repo = make_repo(box, 'pwd > "$HOME/ran-in"; test ! -e untracked')
    executable(repo / "scripts/setup.sh", "#!/bin/bash\nexit 1\n")
    assert box("hearth-check", str(repo)).returncode != 0  # uncommitted work
    (repo / "scripts/setup.sh").unlink()

    result = box("hearth-check", cwd=repo)

    assert result.returncode == 0, result.stderr
    ran_in = Path((box.root / "home/ran-in").read_text().strip())
    assert repo not in (ran_in, *ran_in.parents)
    assert not ran_in.exists()  # the clone is removed afterwards


def test_check_fails_when_the_check_or_setup_fails_or_is_missing(box):
    repo = make_repo(box, "exit 3")
    assert box("hearth-check", str(repo)).returncode == 3
    git(repo, "rm", "-q", "scripts/check.sh")
    box("git", "-C", str(repo), "commit", "-q", "-m", "chore: drop")
    gone = box("hearth-check", str(repo))
    assert gone.returncode != 0
    assert "scripts/check.sh" in gone.stderr


def template_project(box, files: dict[str, str]) -> Path:
    box("hearth-new-project", "demo", "an idea")
    project = box.projects / "demo"
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text)
    box("git", "-C", str(project), "add", "-A")
    return project


def test_template_check_fails_on_a_failing_nested_test(box):
    project = template_project(
        box, {"app/tests/test_a.py": "def test_a():\n    assert 0\n"}
    )
    executable(
        box.root / "bin/python3", '#!/bin/sh\necho "$@" >> "$HOME/python.log"\nexit 1\n'
    )
    result = box("bash", "scripts/check.sh", cwd=project)
    assert result.returncode != 0
    assert "-m pytest" in (box.root / "home/python.log").read_text()


def test_template_check_runs_the_npm_checks_of_every_package(box):
    project = template_project(box, {"frontend/package.json": "{}\n"})
    executable(box.root / "bin/npm", '#!/bin/sh\necho "$PWD $*" >> "$HOME/npm.log"\n')
    assert box("bash", "scripts/check.sh", cwd=project).returncode == 0
    ran = (box.root / "home/npm.log").read_text()
    for script in ("run check", "run build"):
        assert f"{project}/frontend {script} --if-present" in ran


def test_template_check_refuses_to_pass_without_pre_commit(box):
    project = template_project(box, {})
    (box.root / "bin/pre-commit").unlink()
    result = box("bash", "scripts/check.sh", cwd=project, PATH="/usr/bin:/bin")
    assert result.returncode != 0
    assert "pre-commit" in result.stderr


def test_template_run_fails_until_the_project_writes_it(box):
    project = template_project(box, {})
    assert box("bash", "scripts/run.sh", cwd=project).returncode != 0


def test_a_guard_that_needs_an_earlier_commit_does_not_block_the_first_one(box):
    """The kit's parity-ledger guard runs `git diff HEAD`, which fails in a repository with no commit yet."""
    script = (box.root / "std/scripts/bootstrap_repo.py").read_text()
    script = script.replace(
        "sys.exit(1)",
        'hook = target / ".git/hooks/pre-commit"\n'
        'hook.write_text("#!/bin/sh\\ngit rev-parse --verify -q HEAD >/dev/null\\n")\n'
        "hook.chmod(0o755)\n"
        "sys.exit(1)",
    )
    (box.root / "std/scripts/bootstrap_repo.py").write_text(script)

    result = box("hearth-new-project", "chores", "an idea")

    assert result.returncode == 0, result.stderr
    project = box.root / "projects/chores"
    assert box("git", "status", "--porcelain", cwd=project).stdout == ""
    assert box(
        "git", "show", "--stat", "--format=%s", "base", cwd=project
    ).stdout.startswith("chore: start chores")
