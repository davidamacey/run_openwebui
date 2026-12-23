"""hearth_configure.py behind the home sign-in gate: the sign-in step, the e-mail report and the script's own sign-in."""

from __future__ import annotations

import json

import pytest
from conftest import ROOT
from test_configure import FakeWebUI, hc

USERS_PATH = "gate/data/authelia/users_database.yml"
SECRET_PATH = "gate/secrets/gate_secret/hearth"
ADMIN_CONFIG = "/api/v1/auths/admin/config"
SIGN_IN = "/api/v1/auths/signin"
PUBLIC = "https://hearth.home.example.test"


class GatedWebUI(FakeWebUI):
    def __init__(self):
        super().__init__()
        self.admin_config["WEBUI_URL"] = "http://old.example.test:8010"
        self.requests = []

    def opener(self, request, timeout):
        headers = {name.lower(): value for name, value in request.header_items()}
        self.requests.append((request.full_url, headers))
        return super().opener(request, timeout)

    def _auths(self, method, parts, query, body):
        key = "MFA_ALLOW_TRUSTED_HEADER_BYPASS"
        before = self.admin_config[key]
        result = super()._auths(method, parts, query, body)
        if parts == ["admin", "config"] and method == "POST":
            return {**result, "sessions_revoked": self.admin_config[key] != before}
        return result


@pytest.fixture
def gated(tmp_path, monkeypatch):
    for name in ("HEARTH_SSO", "HEARTH_PORT", "ANTHROPIC_API_KEY", "HEARTH_BUILD_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(hc, "ROOT", tmp_path / "checkout")
    for name, value in {
        "HEARTH_PUBLIC_URL": PUBLIC,
        "WEBUI_ADMIN_EMAIL": "a@example.org",
        "WEBUI_ADMIN_PASSWORD": "pw-secret-456",
        "HEARTH_API_KEY": "sk-secret-123",
    }.items():
        monkeypatch.setenv(name, value)
    fake = GatedWebUI()
    monkeypatch.setattr(hc.urllib.request, "urlopen", fake.opener)

    def run(*args):
        return hc.main(["--root", str(tmp_path), *args])

    run.fake = fake
    run.root = tmp_path
    return run


def write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def switch_on(gated, monkeypatch, secret="g" * 64):
    monkeypatch.setenv("HEARTH_SSO", "1")
    write(gated.root, SECRET_PATH, secret + "\n")


def paths(fake):
    return [path for path, _ in fake.posts]


def test_dry_run_of_the_sign_in_step_shows_the_change_and_writes_nothing(gated, caplog):
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in", "--dry-run") == 0
    assert paths(gated.fake) == [SIGN_IN]
    assert '"DEFAULT_USER_ROLE": "user"' in caplog.text
    assert '"ENABLE_SIGNUP": false' in caplog.text


def test_sign_in_step_makes_gate_people_users_and_closes_sign_up(gated):
    assert gated("--only", "sign-in") == 0
    assert paths(gated.fake) == [SIGN_IN, ADMIN_CONFIG, SIGN_IN]
    sent = gated.fake.posts[1][1]
    assert sent["DEFAULT_USER_ROLE"] == "user" and sent["ENABLE_SIGNUP"] is False
    assert sent["MFA_ALLOW_TRUSTED_HEADER_BYPASS"] is True
    # The other second-step settings are not this script's business.
    assert not set(sent) & (
        set(hc.SIGN_IN_POLICY_FIELDS) - {"MFA_ALLOW_TRUSTED_HEADER_BYPASS"}
    )
    # The gate is not switched on yet, so the saved address stays.
    assert sent["WEBUI_URL"] == "http://old.example.test:8010"


def test_a_second_sign_in_step_changes_nothing(gated):
    assert gated("--only", "sign-in") == 0
    gated.fake.posts.clear()
    assert gated("--only", "sign-in") == 0
    assert paths(gated.fake) == [SIGN_IN]


def test_a_full_run_leaves_sign_up_alone_without_the_gate(gated):
    assert gated() == 0
    assert gated.fake.admin_config["DEFAULT_USER_ROLE"] == "pending"
    assert gated.fake.admin_config["ENABLE_SIGNUP"] is True


def test_a_full_run_behind_the_gate_does_the_sign_in_step(gated, monkeypatch):
    switch_on(gated, monkeypatch)
    assert gated() == 0
    assert gated.fake.admin_config["DEFAULT_USER_ROLE"] == "user"
    assert gated.fake.admin_config["WEBUI_URL"] == PUBLIC
    assert gated.fake.admin_config["DEFAULT_GROUP_ID"] == "g-kids"


def test_behind_the_gate_the_script_signs_in_on_loopback_with_the_gate_headers(
    gated, monkeypatch, caplog
):
    switch_on(gated, monkeypatch)
    monkeypatch.setenv("HEARTH_PORT", "8123")
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in") == 0
    assert all(
        url.startswith("http://127.0.0.1:8123/") for url, _ in gated.fake.requests
    )
    url, headers = gated.fake.requests[0]
    assert url.endswith(SIGN_IN)
    assert headers["remote-email"] == "a@example.org"
    assert headers["x-gate-secret"] == "g" * 64
    assert all(
        "x-gate-secret" not in h for u, h in gated.fake.requests if "signin" not in u
    )
    assert "g" * 64 not in caplog.text


def test_without_the_gate_the_script_signs_in_at_the_public_address(gated):
    assert gated("--only", "sign-in") == 0
    url, headers = gated.fake.requests[0]
    assert url == PUBLIC + SIGN_IN
    assert "x-gate-secret" not in headers and "remote-email" not in headers


def test_the_gate_switched_on_without_its_secret_file_stops_before_any_request(
    gated, monkeypatch, caplog
):
    monkeypatch.setenv("HEARTH_SSO", "1")
    assert gated("--only", "sign-in") == 1
    assert gated.fake.requests == []
    assert SECRET_PATH in caplog.text


@pytest.mark.parametrize(
    "users",
    [
        'users:\n  mum:\n    displayname: "Mum"\n    email: Mum@Example.org\n    groups:\n      - Family\n',
        'users:\n  mum:\n    email: "mum@example.org"  # hers\n',
        json.dumps({"users": {"mum": {"email": "mum@example.org", "groups": []}}}),
    ],
    ids=["yaml", "quoted", "json"],
)
def test_report_names_the_accounts_no_gate_user_has_the_email_of(gated, caplog, users):
    gated.fake.add_user("Mum")
    gated.fake.add_user("Grandma")
    gated.fake.add_user("Gone", archived_at=1)
    write(gated.root, USERS_PATH, users)
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in", "--dry-run") == 0
    listed = [
        r.getMessage() for r in caplog.records if "no gate user" in r.getMessage()
    ]
    assert sorted(line.rsplit(": ", 1)[1] for line in listed) == [
        "Admin (admin)",
        "Grandma (user)",
    ]
    assert not [line for line in listed if "@" in line]


def test_report_says_so_when_the_gate_has_no_users_file(gated, caplog):
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in", "--dry-run") == 0
    assert "e-mail report skipped" in caplog.text
    assert "no gate user" not in caplog.text


def test_behind_the_gate_an_unset_app_link_is_pointed_out(gated, monkeypatch, caplog):
    switch_on(gated, monkeypatch)
    monkeypatch.setenv("HEARTH_PHOTOS_WEB_URL", "https://photos.home.example.test")
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in", "--dry-run") == 0
    assert "HEARTH_TRANSCRIPTS_WEB_URL" in caplog.text
    assert "HEARTH_PUBLIC_HOST" in caplog.text
    assert "HEARTH_PHOTOS_WEB_URL" not in caplog.text


def test_the_report_reads_the_users_file_the_gate_writes():
    """The gate keeps its people in Authelia's data folder (scripts/gate.sh, USERS_FILE)."""
    assert hc.hearth_sign_in.USERS_FILE == USERS_PATH
    gate_script = ROOT / "scripts/gate.sh"
    if gate_script.is_file():  # the gate's own name for it, once both are in one tree
        assert f"\nUSERS_FILE={USERS_PATH}\n" in gate_script.read_text()


def test_report_names_the_hearth_groups_the_gate_would_empty(gated, caplog):
    gated.fake.groups = [
        {"id": f"g{number}", "name": name, "permissions": {}, "user_ids": set()}
        for number, name in enumerate(("Family", "Kids", "Admins", "Book club"))
    ]
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert gated("--only", "sign-in", "--dry-run") == 0
    listed = [
        r.getMessage() for r in caplog.records if "no gate group" in r.getMessage()
    ]
    assert [line.rsplit(": ", 1)[1] for line in listed] == ["Book club"]
