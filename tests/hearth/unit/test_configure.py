"""Unit tests for scripts/hearth_configure.py (no network: a fake opener stands in for urllib)."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import shutil
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CLONE = Path(os.environ.get("HEARTH_WEBUI_REPO", "/mnt/nvm/repos/open-webui"))

spec = importlib.util.spec_from_file_location(
    "hearth_configure", REPO / "scripts/hearth_configure.py"
)
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

ENV = {"HEARTH_API_KEY": "sk-secret-123", "WEBUI_ADMIN_PASSWORD": "pw-secret-456"}


def clone_fields(relative: str, class_name: str) -> set[str]:
    """Field names of a pydantic class in the Open WebUI clone (read from source, not guessed)."""
    path = CLONE / "backend/open_webui" / relative
    assert path.is_file(), (
        f"Open WebUI clone not found at {path}; set HEARTH_WEBUI_REPO"
    )
    tree = ast.parse(path.read_text())
    cls = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef) and n.name == class_name
    )
    return {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign)}


@pytest.fixture(autouse=True)
def _no_secret_files_of_this_machine(tmp_path, monkeypatch):
    """The default secret files are looked up beside ROOT; a test must never read the real ones."""
    monkeypatch.setattr(hc, "ROOT", tmp_path / "checkout")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)


def test_placeholder_is_replaced_everywhere():
    value = {
        "key": "${HEARTH_API_KEY}",
        "list": ["a-${HEARTH_API_KEY}", 3],
        "n": {"x": 1},
    }
    out = hc.substitute(value, ENV)
    assert out == {
        "key": "sk-secret-123",
        "list": ["a-sk-secret-123", 3],
        "n": {"x": 1},
    }


def test_unset_placeholder_is_an_error():
    with pytest.raises(hc.ConfigureError, match="HEARTH_API_KEY"):
        hc.substitute({"key": "${HEARTH_API_KEY}"}, {})


def test_merge_keeps_foreign_connections_and_replaces_ours():
    existing = [
        {"id": "my-comfy", "name": "mine"},
        {"id": "hearth-images", "name": "old"},
    ]
    ours = [{"id": "hearth-images", "name": "new"}]
    merged = hc.merge_connections(existing, ours)
    assert merged == [
        {"id": "my-comfy", "name": "mine"},
        {"id": "hearth-images", "name": "new"},
    ]


def test_merge_is_idempotent():
    ours = [{"id": "hearth-video", "name": "v"}]
    once = hc.merge_connections([{"id": "other"}], ours)
    assert hc.merge_connections(once, ours) == once


def test_mask_hides_secrets_and_key_fields():
    body = {
        "key": "sk-secret-123",
        "url": "http://x/?t=sk-secret-123",
        "n": [{"key": ""}],
    }
    shown = hc.mask(body, [ENV["HEARTH_API_KEY"]])
    assert shown["key"] == "***"
    assert "sk-secret-123" not in json.dumps(shown)
    assert shown["n"] == [{"key": ""}]
    assert hc.mask({"key": "not-in-the-list"}, [])["key"] == "***"


@pytest.mark.checkout
def test_images_and_videos_payload_fields_match_open_webui():
    images = hc.connections_payload(
        "images",
        {"ENABLE_IMAGE_GENERATION": False, "IMAGE_CONNECTIONS": []},
        {
            "ENABLE_IMAGE_GENERATION": True,
            "IMAGE_CONNECTIONS": [{"id": "hearth-images"}],
        },
    )
    videos = hc.connections_payload(
        "videos",
        {"ENABLE_VIDEO_GENERATION": False},
        {
            "ENABLE_VIDEO_GENERATION": True,
            "VIDEO_CONNECTIONS": [{"id": "hearth-video"}],
        },
    )
    assert set(images) <= clone_fields("routers/images.py", "ImagesConfig")
    assert set(videos) <= clone_fields("routers/videos.py", "VideosConfig")
    assert images["ENABLE_IMAGE_GENERATION"] is True
    assert videos["VIDEO_CONNECTIONS"] == [{"id": "hearth-video"}]


@pytest.mark.checkout
def test_permissions_switch_image_and_video_on_and_keep_the_rest():
    current = {
        "chat": {"file_upload": True},
        "features": {"image_generation": False, "notes": True},
    }
    out = hc.permissions_payload(current)
    assert out["features"]["image_generation"] is True
    assert out["features"]["video_generation"] is True
    assert out["features"]["notes"] is True
    assert out["chat"]["file_upload"] is True
    assert current["features"]["image_generation"] is False  # input untouched
    assert "system_prompt" not in current["chat"]
    allowed = clone_fields("routers/users.py", "FeaturesPermissions")
    assert {"image_generation", "video_generation"} <= allowed


@pytest.mark.checkout
def test_default_permissions_switch_off_the_ways_round_the_child_rules():
    """Group permissions only add rights, so what a child must not have is off by default."""
    out = hc.permissions_payload(
        {"chat": {"controls": True}, "features": {"web_search": True}}
    )
    assert out["chat"] == {"controls": False, "system_prompt": False, "params": False}
    for name in ("web_search", "code_interpreter", "tether", "memories"):
        assert out["features"][name] is False
    assert set(out["chat"]) <= clone_fields("routers/users.py", "ChatPermissions")
    assert set(out["features"]) <= clone_fields(
        "routers/users.py", "FeaturesPermissions"
    )


@pytest.mark.checkout
def test_speech_payload_sets_both_engines_from_the_rendered_sections():
    """The keys are the renderer's (`default_model`), not ones this script invents."""
    current = {
        "tts": {"ENGINE": "", "VOICE": "alloy", "SPLIT_ON": "punctuation"},
        "stt": {"ENGINE": "", "WHISPER_MODEL": "base"},
    }
    speech = {"url": "http://speakers:8080/v1/", "key": "k", "default_model": "tts-x"}
    heard = {"url": "http://speakers:8080/v1", "key": "k", "default_model": "stt-x"}

    out = hc.speech_payload(current, speech, heard)

    assert (out["tts"]["ENGINE"], out["tts"]["MODEL"]) == ("openai", "tts-x")
    assert out["tts"]["OPENAI_API_BASE_URL"] == "http://speakers:8080/v1"
    assert out["tts"]["VOICE"] == "alloy"
    assert (out["stt"]["ENGINE"], out["stt"]["MODEL"]) == ("openai", "stt-x")
    assert out["stt"]["OPENAI_API_BASE_URL"] == "http://speakers:8080/v1"
    assert out["stt"]["WHISPER_MODEL"] == "base"
    assert set(out["tts"]) - {"ENGINE", "VOICE", "SPLIT_ON"} <= clone_fields(
        "routers/audio/__init__.py", "TTSConfigForm"
    )
    assert set(out["stt"]) <= clone_fields("routers/audio/__init__.py", "STTConfigForm")


def test_speech_payload_leaves_the_microphone_alone_without_transcription():
    current = {"tts": {}, "stt": {"ENGINE": ""}}
    speech = {"url": "http://speakers:8080/v1", "default_model": "tts-x"}
    assert hc.speech_payload(current, speech, None)["stt"] == {"ENGINE": ""}


GROUP_IDS = {"Family": "g-family", "Kids": "g-kids"}


def group_read(group_id):
    return {"principal_type": "group", "principal_id": group_id, "permission": "read"}


@pytest.mark.checkout
def test_tool_form_is_readable_by_family_only_and_has_toolform_fields():
    source = (
        '"""\ntitle: Make images\ndescription: Draw a picture\n"""\nclass Tools: ...\n'
    )
    form = hc.tool_form("generate_image", source, "g-family")
    assert form["name"] == "Make images"
    assert form["meta"]["description"] == "Draw a picture"
    assert form["access_grants"] == [group_read("g-family")]
    assert set(form) <= clone_fields("models/tools.py", "ToolForm")


def test_model_form_turns_group_names_into_ids():
    body = {"id": "m", "access_grants": [group_read("Family"), group_read("Kids")]}
    form = hc.model_form(body, GROUP_IDS)
    assert form["access_grants"] == [group_read("g-family"), group_read("g-kids")]
    assert body["access_grants"][0]["principal_id"] == "Family"  # input untouched


def test_model_form_without_grants_is_family_only_and_an_empty_list_stays_empty():
    assert hc.model_form({"id": "m"}, GROUP_IDS)["access_grants"] == [
        group_read("g-family")
    ]
    assert (
        hc.model_form({"id": "m", "access_grants": []}, GROUP_IDS)["access_grants"]
        == []
    )


def test_an_unknown_group_name_in_a_preset_is_an_error():
    with pytest.raises(hc.ConfigureError, match="Grown-ups"):
        hc.model_form(
            {"id": "m", "access_grants": [group_read("Grown-ups")]}, GROUP_IDS
        )


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_client(routes):
    calls = []

    def opener(request, timeout):
        assert timeout == hc.TIMEOUT_S
        key = (request.get_method(), request.full_url.removeprefix("http://webui"))
        calls.append((*key, json.loads(request.data) if request.data else None))
        result = routes[key]
        if isinstance(result, int):
            raise urllib.error.HTTPError(
                request.full_url, result, "x", {}, io.BytesIO(b'{"detail": "nope"}')
            )
        return FakeResponse(json.dumps(result).encode())

    return hc.Client("http://webui", opener), calls


def test_server_detail_is_reported_on_failure():
    client, _ = make_client({("POST", "/api/v1/auths/signin"): 401})
    with pytest.raises(hc.ConfigureError, match="401 nope"):
        client.sign_in("a@example.org", "pw")


def test_dry_run_prints_masked_changes_and_writes_nothing(tmp_path, caplog):
    gen = tmp_path / "hearth/generated"
    gen.mkdir(parents=True)
    (gen / "webui-connections.json").write_text(
        json.dumps(
            {
                "images": {
                    "IMAGE_CONNECTIONS": [
                        {"id": "hearth-images", "key": "${HEARTH_API_KEY}"}
                    ]
                }
            }
        )
    )
    client, calls = make_client(
        {("GET", "/api/v1/images/config"): {"IMAGE_CONNECTIONS": []}}
    )
    applier = hc.Applier(client, tmp_path, ENV, dry_run=True)
    with caplog.at_level("INFO", logger="hearth_configure"):
        applier.connections("images")
    assert [c[0] for c in calls] == ["GET"]
    assert "***" in caplog.text
    assert "sk-secret-123" not in caplog.text


def test_missing_input_files_are_skipped(tmp_path, caplog):
    client, calls = make_client({})
    applier = hc.Applier(client, tmp_path, ENV, dry_run=False)
    applier.connections("images")
    applier.speech()
    applier.tools()
    applier.models()
    assert calls == []
    assert "skipped" in caplog.text


def test_tool_is_created_then_updated_with_valves(tmp_path):
    folder = tmp_path / "hearth/webui/tools"
    folder.mkdir(parents=True)
    (folder / "t1.py").write_text("title: T\n")
    (folder / "t1.valves.json").write_text('{"api_key": "${HEARTH_API_KEY}"}')
    routes = {
        ("GET", "/api/v1/tools/id/t1"): 404,
        ("POST", "/api/v1/tools/create"): {},
        ("POST", "/api/v1/tools/id/t1/access/update"): {},
        ("POST", "/api/v1/tools/id/t1/valves/update"): {},
    }
    client, calls = make_client(routes)
    applier = hc.Applier(client, tmp_path, ENV, dry_run=False)
    applier._group_ids = dict(GROUP_IDS)
    applier.tools()
    assert [c[:2] for c in calls] == [
        ("GET", "/api/v1/tools/id/t1"),
        ("POST", "/api/v1/tools/create"),
        ("POST", "/api/v1/tools/id/t1/access/update"),
        ("POST", "/api/v1/tools/id/t1/valves/update"),
    ]
    assert calls[3][2] == {"api_key": "sk-secret-123"}


class FakeWebUI:
    """The routes the script uses, with state. As in v0.14.3 the model and tool *update* routes ignore
    access_grants; only the access/update routes change who may read."""

    def __init__(self):
        self.groups = []
        self.users = [
            {
                "id": "admin",
                "name": "Admin",
                "email": "a@example.org",
                "role": "admin",
            }
        ]
        self.models = {}
        self.tools = {}
        self.openai = {
            "ENABLE_OPENAI_API": True,
            "OPENAI_API_BASE_URLS": ["http://vllm-glimmer-gptq:8000/v1"],
            "OPENAI_API_KEYS": ["EMPTY"],
            "OPENAI_API_CONFIGS": {},
        }
        self.permissions = {"chat": {"file_upload": True}, "features": {"notes": True}}
        self.admin_config = {
            "ENABLE_SIGNUP": True,
            "DEFAULT_USER_ROLE": "pending",
            "DEFAULT_GROUP_ID": "",
            "ENABLE_MFA": False,
            "MFA_ALLOW_OAUTH_BYPASS": False,
            "MFA_ALLOW_TRUSTED_HEADER_BYPASS": False,
            "ENABLE_REAUTHENTICATION": False,
            "REAUTHENTICATION_MAX_AGE": "1h",
        }
        self.posts = []

    def add_user(self, name, role="user", email=None, **extra):
        user = {
            "id": f"u-{len(self.users)}",
            "name": name,
            "email": email or f"{name.lower()}@example.org",
            "role": role,
            **extra,
        }
        self.users.append(user)
        return user

    def members(self, group_name):
        group = next(g for g in self.groups if g["name"] == group_name)
        return {u["name"] for u in self.users if u["id"] in group["user_ids"]}

    def readers(self, resource):
        names = {g["id"]: g["name"] for g in self.groups}
        return sorted(
            names.get(g["principal_id"], g["principal_id"])
            for g in resource["access_grants"]
        )

    def opener(self, request, timeout):
        url = urllib.parse.urlsplit(request.full_url)
        body = json.loads(request.data) if request.data else None
        method = request.get_method()
        if method == "POST":
            self.posts.append((url.path, body))
        result = self.route(
            method, url.path, dict(urllib.parse.parse_qsl(url.query)), body
        )
        if result is None:
            raise urllib.error.HTTPError(
                request.full_url, 404, "x", {}, io.BytesIO(b'{"detail": "nope"}')
            )
        return FakeResponse(json.dumps(result).encode())

    def route(self, method, path, query, body):
        if path.startswith("/openai/"):
            if method == "POST":
                assert path == "/openai/config/update"
                self.openai = body
            else:
                assert path == "/openai/config"
            return self.openai
        parts = path.removeprefix("/api/v1/").split("/")
        handler = getattr(self, f"_{parts[0]}")
        return handler(method, parts[1:], query, body)

    def _auths(self, method, parts, query, body):
        if parts == ["signin"]:
            return {"token": "t"}
        if parts == ["admin", "config"]:
            if method == "POST":
                self.admin_config.update(body)
            return self.admin_config
        assert parts == ["add"]
        user = self.add_user(body["name"], body["role"], body["email"])
        for group in self.groups:
            if group["id"] == self.admin_config["DEFAULT_GROUP_ID"]:
                group["user_ids"].add(user["id"])
        return user

    def _groups(self, method, parts, query, body):
        def public(group):
            return {k: v for k, v in group.items() if k != "user_ids"}

        if parts == [""]:
            return [public(g) for g in self.groups]
        if parts == ["create"]:
            group = {"id": f"g-{body['name'].lower()}", "user_ids": set(), **body}
            self.groups.append(group)
            return public(group)
        group = next(g for g in self.groups if g["id"] == parts[1])
        if parts[2:] == ["update"]:
            group.update(body)
        elif parts[2:] == ["users", "add"]:
            group["user_ids"].update(body["user_ids"])
        else:
            assert parts[2:] == ["users", "remove"]
            group["user_ids"].difference_update(body["user_ids"])
        return public(group)

    def _users(self, method, parts, query, body):
        if parts == ["all"]:
            listed = [
                {
                    **user,
                    "groups": [
                        {"id": g["id"], "name": g["name"]}
                        for g in self.groups
                        if user["id"] in g["user_ids"]
                    ],
                }
                for user in self.users
            ]
            return {"users": listed, "total": len(listed)}
        assert parts == ["default", "permissions"]
        if method == "POST":
            self.permissions = body
        return self.permissions

    def _models(self, method, parts, query, body):
        if parts == ["model"]:
            return self.models.get(query["id"])
        if parts == ["create"]:
            self.models[body["id"]] = dict(body)
        elif parts == ["model", "update"]:
            grants = self.models[body["id"]]["access_grants"]
            self.models[body["id"]] = {**body, "access_grants": grants}
        else:
            assert parts == ["model", "access", "update"]
            self.models[body["id"]]["access_grants"] = body["access_grants"]
        return self.models[body["id"]]

    def _retrieval(self, method, parts, query, body):
        assert method == "POST" and parts == ["config", "update"]
        self.web = body["web"]
        return {"status": True}

    def _tools(self, method, parts, query, body):
        if parts == ["create"]:
            self.tools[body["id"]] = dict(body)
            return body
        tool = self.tools.get(parts[1])
        if parts[2:] == ["update"]:
            self.tools[parts[1]] = {**body, "access_grants": tool["access_grants"]}
        elif parts[2:] == ["access", "update"]:
            tool["access_grants"] = body["access_grants"]
        elif parts[2:] == ["valves", "update"]:
            return body
        return tool


def applier_for(fake, root=REPO, dry_run=False):
    return hc.Applier(hc.Client("http://webui", fake.opener), root, ENV, dry_run)


@pytest.fixture
def configured(tmp_path, monkeypatch):
    """main() over a copy of the real presets and tools, against a server that already has the old
    public-read rows and two family accounts."""
    shutil.copytree(REPO / "hearth/webui", tmp_path / "hearth/webui")
    fake = FakeWebUI()
    everyone = [{"principal_type": "user", "principal_id": "*", "permission": "read"}]
    fake.models = {
        name: {"id": name, "access_grants": list(everyone)}
        for name in ("hearth", "muse-glimmer-gptq")
    }
    fake.tools = {
        "hearth_switchboard": {
            "id": "hearth_switchboard",
            "access_grants": list(everyone),
        }
    }
    fake.add_user("Grandma")
    fake.add_user("Newcomer", role="pending")
    fake.add_user("Gone", archived_at=1)
    monkeypatch.setattr(hc.urllib.request, "urlopen", fake.opener)
    for name, value in {
        "HEARTH_PUBLIC_URL": "http://webui",
        "WEBUI_ADMIN_EMAIL": "a@example.org",
        "WEBUI_ADMIN_PASSWORD": "pw-secret-456",
        "HEARTH_API_KEY": "sk-secret-123",
    }.items():
        monkeypatch.setenv(name, value)
    argv = [
        "--root",
        str(tmp_path),
        "--test-user",
        str(tmp_path / "test_user.env"),
        "--kid-test-user",
        str(tmp_path / "kid_user.env"),
    ]
    return fake, argv, tmp_path


def test_configure_grants_models_and_tools_to_the_groups(configured):
    fake, argv, _ = configured
    assert hc.main(argv) == 0
    assert {g["name"] for g in fake.groups} == {"Family", "Kids"}
    readers = {name: fake.readers(model) for name, model in fake.models.items()}
    assert readers == {
        "hearth": ["Family"],
        "hearth-code": ["Family"],
        "hearth-kids": ["Family", "Kids"],
        "muse-glimmer-gptq": ["Family", "Kids"],
        "claude-haiku-5-5": ["Family", "Kids"],
    }
    assert set(fake.tools) == {
        "hearth_conversation",
        "hearth_photos",
        "hearth_recordings",
        "hearth_sounds",
        "hearth_switchboard",
        "hearth_transcripts",
        "hearth_camera",
        "hearth_opensuite",
        "hearth_documents",
    }
    for tool in fake.tools.values():
        assert fake.readers(tool) == ["Family"]


def test_a_second_run_creates_no_group_account_or_setting_again(configured):
    fake, argv, _ = configured
    assert hc.main(argv) == 0
    users, groups = len(fake.users), len(fake.groups)
    fake.posts.clear()
    assert hc.main(argv) == 0
    assert (len(fake.users), len(fake.groups)) == (users, groups)
    paths = [path for path, _ in fake.posts]
    assert "/api/v1/groups/create" not in paths
    assert "/api/v1/auths/admin/config" not in paths
    assert not [
        p for p in paths if p.startswith("/api/v1/groups/id/") and p.endswith("/update")
    ]


@pytest.mark.checkout
def test_new_accounts_are_put_in_kids_without_touching_the_sign_in_policy(configured):
    fake, argv, _ = configured
    assert hc.main(argv) == 0
    assert fake.admin_config["DEFAULT_GROUP_ID"] == "g-kids"
    sent = next(b for p, b in fake.posts if p == "/api/v1/auths/admin/config")
    assert sent["ENABLE_SIGNUP"] is True and sent["DEFAULT_USER_ROLE"] == "pending"
    for name in clone_fields("utils/mfa.py", "MfaConfigForm") | {
        "ENABLE_REAUTHENTICATION",
        "REAUTHENTICATION_MAX_AGE",
    }:
        assert name not in sent
    assert "DEFAULT_GROUP_ID" in clone_fields("routers/auths.py", "AdminConfig")


def test_family_keeps_the_rights_that_are_off_by_default(configured):
    fake, argv, _ = configured
    assert hc.main(argv) == 0
    family, kids = (
        next(g for g in fake.groups if g["name"] == name)["permissions"]
        for name in ("Family", "Kids")
    )
    for section, names in (
        ("chat", ("controls", "system_prompt", "params")),
        ("features", ("web_search", "code_interpreter", "tether", "memories")),
    ):
        for name in names:
            assert fake.permissions[section][name] is False
            assert family[section][name] is True
            assert kids[section][name] is False


@pytest.mark.checkout
def test_an_existing_group_keeps_the_admins_other_settings():
    fake = FakeWebUI()
    fake.groups = [
        {
            "id": "abc",
            "name": "Family",
            "description": "ours",
            "permissions": {"workspace": {"models": True}},
            "user_ids": set(),
        }
    ]
    applier = applier_for(fake)
    assert applier.group_ids() == {"Family": "abc", "Kids": "g-kids"}
    family = fake.groups[0]
    assert family["description"] == "ours"
    assert family["permissions"]["workspace"] == {"models": True}
    assert family["permissions"]["chat"]["system_prompt"] is True
    fields = clone_fields("models/groups.py", "GroupForm")
    for path, body in fake.posts:
        assert set(body) <= fields, path


def test_family_is_granted_before_the_defaults_are_taken_away():
    fake = FakeWebUI()
    applier_for(fake).permissions()
    paths = [path for path, _ in fake.posts]
    assert paths.index("/api/v1/groups/create") < paths.index(
        "/api/v1/users/default/permissions"
    )


def test_accounts_in_neither_group_are_listed_and_left_alone(configured, caplog):
    fake, argv, _ = configured
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert hc.main(argv) == 0
    listed = [r.getMessage() for r in caplog.records if "in neither" in r.getMessage()]
    assert sorted(line.rsplit(": ", 1)[1] for line in listed) == [
        "Grandma (user)",
        "Newcomer (pending)",
    ]
    assert fake.members("Family") == {"Family test"}
    assert fake.members("Kids") == {"Kid test"}


def test_dry_run_with_groups_reads_only(configured, caplog):
    fake, argv, root = configured
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert hc.main([*argv, "--dry-run"]) == 0
    assert [path for path, _ in fake.posts] == ["/api/v1/auths/signin"]
    assert "would POST /api/v1/groups/create" in caplog.text
    assert not (root / "kid_user.env").exists()


def test_test_accounts_are_plain_users_with_a_private_login_file(configured):
    fake, argv, root = configured
    assert hc.main(argv) == 0
    for file_name, account in (
        ("test_user.env", "Family test"),
        ("kid_user.env", "Kid test"),
    ):
        target = root / file_name
        saved = dict(line.split("=", 1) for line in target.read_text().splitlines())
        user = next(u for u in fake.users if u["name"] == account)
        assert user["role"] == "user"
        assert saved["HEARTH_TEST_EMAIL"] == user["email"]
        sent = next(
            b
            for p, b in fake.posts
            if p == "/api/v1/auths/add" and b["name"] == account
        )
        assert saved["HEARTH_TEST_PASSWORD"] == sent["password"]
        assert oct(target.stat().st_mode & 0o777) == "0o600"


def test_a_test_account_from_an_earlier_run_is_moved_into_family(tmp_path):
    fake = FakeWebUI()
    old = fake.add_user("Family test", email=hc.FAMILY_TEST_EMAIL)
    target = tmp_path / "test_user.env"
    target.write_text(f"HEARTH_TEST_EMAIL={old['email']}\nHEARTH_TEST_PASSWORD=x\n")
    client = hc.Client("http://webui", fake.opener)
    ids = applier_for(fake).group_ids()

    hc.ensure_test_user(client, target, ids, "Family")

    assert fake.members("Family") == {"Family test"}
    assert "/api/v1/auths/add" not in [path for path, _ in fake.posts]


def test_a_login_file_for_a_deleted_account_is_an_error(tmp_path):
    fake = FakeWebUI()
    target = tmp_path / "test_user.env"
    target.write_text("HEARTH_TEST_EMAIL=gone@example.org\n")
    client = hc.Client("http://webui", fake.opener)

    with pytest.raises(hc.ConfigureError, match="delete"):
        hc.ensure_test_user(client, target, GROUP_IDS, "Family")


@pytest.mark.parametrize(
    "router,route",
    [
        ("models.py", "@router.post('/model/access/update'"),
        ("tools.py", "@router.post('/id/{id}/access/update'"),
        ("groups.py", "@router.post('/create'"),
        ("groups.py", "@router.post('/id/{id}/users/add'"),
        ("groups.py", "@router.post('/id/{id}/users/remove'"),
        ("users.py", "@router.get('/all'"),
        ("auths.py", "@router.post('/admin/config')"),
        ("retrieval.py", "@router.post('/config/update')"),
    ],
)
@pytest.mark.checkout
def test_the_routes_exist_in_open_webui(router, route):
    assert route in (CLONE / "backend/open_webui/routers" / router).read_text()


def test_app_links_use_hearths_own_host_with_each_apps_port():
    env = hc.with_app_links({"HEARTH_PUBLIC_URL": "http://hearth.example.test:8010"})
    assert env["HEARTH_TRANSCRIPTS_WEB_URL"] == "http://hearth.example.test:5173"
    assert env["HEARTH_PHOTOS_WEB_URL"] == "https://hearth.example.test:5184"


def test_an_app_link_set_in_the_environment_wins():
    env = hc.with_app_links(
        {
            "HEARTH_PUBLIC_URL": "http://hearth.example.test:8010",
            "HEARTH_TRANSCRIPTS_WEB_URL": "https://apps.example.test/transcribe",
        }
    )
    assert env["HEARTH_TRANSCRIPTS_WEB_URL"] == "https://apps.example.test/transcribe"
    assert env["HEARTH_PHOTOS_WEB_URL"] == "https://hearth.example.test:5184"


def test_the_link_tools_get_the_app_links_from_their_valves():
    tools = REPO / "hearth/webui/tools"
    env = hc.with_app_links({"HEARTH_PUBLIC_URL": "http://hearth.example.test:8010"})
    transcripts = hc.substitute(
        json.loads((tools / "hearth_transcripts.valves.json").read_text()), env
    )
    photos = hc.substitute(
        json.loads((tools / "hearth_photos.valves.json").read_text()), env
    )
    sounds = hc.substitute(
        json.loads((tools / "hearth_sounds.valves.json").read_text()),
        {**env, "HEARTH_API_KEY": "k"},
    )
    assert transcripts["web_url"] == "http://hearth.example.test:5173"
    assert photos["cropwright_url"] == "https://hearth.example.test:5184"
    assert sounds["web_url"] == "http://hearth.example.test:5773"


def test_the_openspeakers_token_is_optional_and_becomes_empty():
    assert hc.substitute({"key": "${OPENSPEAKERS_API_TOKEN}"}, {}) == {"key": ""}
    with pytest.raises(hc.ConfigureError, match="HEARTH_API_KEY"):
        hc.substitute({"key": "${HEARTH_API_KEY}"}, {})


@pytest.mark.checkout
def test_search_settings_are_open_webui_fields_and_point_at_hearths_searxng():
    assert set(hc.SEARCH_SETTINGS) <= clone_fields("routers/retrieval.py", "WebConfig")
    assert hc.SEARCH_SETTINGS["WEB_SEARCH_ENGINE"] == "searxng"
    assert "  searxng:\n" in (REPO / "compose/hearth.yaml").read_text()
    assert hc.SEARCH_SETTINGS["SEARXNG_QUERY_URL"] == "http://searxng:8080/search"


def test_configure_turns_on_web_search_and_sends_only_the_search_fields(configured):
    fake, argv, _ = configured
    assert hc.main(argv) == 0
    assert fake.web == hc.SEARCH_SETTINGS
    (post,) = [b for path, b in fake.posts if path == "/api/v1/retrieval/config/update"]
    assert set(post) == {"web"}


def test_the_opensuite_tool_gets_hearths_host_name_for_its_links():
    env = hc.with_app_links({"HEARTH_PUBLIC_URL": "http://hearth.example.test:8010"})
    assert env["HEARTH_PUBLIC_HOST"] == "hearth.example.test"


def test_hearth_configures_without_an_opensuite_token():
    # OpenSuite is optional: an unset token leaves the tool answering that it has no access.
    assert (
        "OPENSUITE_TOOL_TOKEN" in hc.OPTIONAL_ENV
        and "OPENSUITE_TOOL_TOKEN" in hc.SECRET_ENV
    )


def test_the_opensuite_tool_settings_fill_in_without_a_public_url():
    # No HEARTH_PUBLIC_URL: the tool gets an empty host (no links) instead of stopping configure.
    valves = json.loads(
        (REPO / "hearth/webui/tools/hearth_opensuite.valves.json").read_text()
    )
    env = hc.with_app_links({name: "" for name in hc.OPTIONAL_ENV})
    assert hc.substitute(valves, env)["public_host"] == ""


def test_a_secret_comes_from_its_file_when_the_value_is_not_set(tmp_path):
    token = tmp_path / "tool_token"
    token.write_text("from-the-file\n")
    env = hc.with_secret_files({"OPENSUITE_TOOL_TOKEN_FILE": str(token)})
    assert env["OPENSUITE_TOOL_TOKEN"] == "from-the-file"


def test_a_set_value_wins_over_its_file(tmp_path):
    token = tmp_path / "tool_token"
    token.write_text("from-the-file")
    env = hc.with_secret_files(
        {"OPENSUITE_TOOL_TOKEN": "set", "OPENSUITE_TOOL_TOKEN_FILE": str(token)}
    )
    assert env["OPENSUITE_TOOL_TOKEN"] == "set"


def test_the_opensuite_token_is_read_from_the_sibling_checkout_by_default(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(hc, "ROOT", tmp_path / "run_openwebui")
    token = tmp_path / "OpenSuite" / "secrets-hearth" / "tool_token"
    token.parent.mkdir(parents=True)
    token.write_text("made-by-make_secrets")
    assert hc.with_secret_files({})["OPENSUITE_TOOL_TOKEN"] == "made-by-make_secrets"
    token.unlink()
    assert "OPENSUITE_TOOL_TOKEN" not in hc.with_secret_files({})


# --- the Claude connection ----------------------------------------------------------------


CLAUDE_URL = "https://api.anthropic.com/v1"


def test_the_claude_connection_is_added_beside_the_local_one(configured, monkeypatch):
    fake, argv, _ = configured
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-claude-key")
    assert hc.main(argv) == 0
    assert fake.openai["ENABLE_OPENAI_API"] is True
    assert fake.openai["OPENAI_API_BASE_URLS"] == [
        "http://vllm-glimmer-gptq:8000/v1",
        CLAUDE_URL,
    ]
    assert fake.openai["OPENAI_API_KEYS"] == ["EMPTY", "test-claude-key"]
    assert fake.openai["OPENAI_API_CONFIGS"] == {
        "1": {"enable": True, "model_ids": ["claude-haiku-5-5"]}
    }
    # the connection is in place before the presets that sit on its model
    paths = [path for path, _ in fake.posts]
    assert paths.index("/openai/config/update") < paths.index("/api/v1/models/create")


def test_a_second_run_updates_the_claude_connection_in_place(configured, monkeypatch):
    fake, argv, _ = configured
    monkeypatch.setenv("ANTHROPIC_API_KEY", "old-key")
    assert hc.main(argv) == 0
    fake.openai["OPENAI_API_CONFIGS"]["1"]["tags"] = ["cloud"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "new-key")
    assert hc.main(argv) == 0
    assert fake.openai["OPENAI_API_BASE_URLS"].count(CLAUDE_URL) == 1
    assert fake.openai["OPENAI_API_KEYS"] == ["EMPTY", "new-key"]
    assert fake.openai["OPENAI_API_CONFIGS"]["1"]["tags"] == ["cloud"]


def test_without_a_key_the_claude_connection_is_left_out(configured, caplog):
    fake, argv, _ = configured
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert hc.main(argv) == 0
    assert "/openai/config/update" not in [path for path, _ in fake.posts]
    assert fake.openai["OPENAI_API_BASE_URLS"] == ["http://vllm-glimmer-gptq:8000/v1"]
    assert "ANTHROPIC_API_KEY is not set" in caplog.text


def test_a_dry_run_shows_no_connection_key(configured, monkeypatch, caplog):
    fake, argv, _ = configured
    fake.openai["OPENAI_API_KEYS"] = ["someone-elses-key"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-claude-key")
    with caplog.at_level("INFO", logger="hearth_configure"):
        assert hc.main([*argv, "--dry-run", "--only", "claude"]) == 0
    assert "would POST /openai/config/update" in caplog.text
    assert "test-claude-key" not in caplog.text
    assert "someone-elses-key" not in caplog.text


def test_the_claude_key_is_a_secret_hearth_can_do_without():
    assert "ANTHROPIC_API_KEY" in hc.SECRET_ENV
    assert "ANTHROPIC_API_KEY" in hc.OPTIONAL_ENV


def test_the_claude_key_is_read_from_opensuites_key_file_by_default(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(hc, "ROOT", tmp_path / "run_openwebui")
    assert "ANTHROPIC_API_KEY" not in hc.with_secret_files({})
    key = tmp_path / "OpenSuite" / "secrets" / "llm_api_key"
    key.parent.mkdir(parents=True)
    key.write_text("key-from-the-file\n")
    assert hc.with_secret_files({})["ANTHROPIC_API_KEY"] == "key-from-the-file"


@pytest.mark.checkout
def test_the_claude_connection_uses_open_webuis_routes_and_fields():
    source = (CLONE / "backend/open_webui/routers/openai.py").read_text()
    assert "@router.get('/config')" in source
    assert "@router.post('/config/update')" in source
    body = hc.claude_payload({}, "k")
    assert set(body) == clone_fields("routers/openai.py", "OpenAIConfigForm")
    main = (CLONE / "backend/open_webui/main.py").read_text()
    assert "openai.router, prefix='/openai'" in main


def test_the_connection_offers_the_model_the_presets_sit_on():
    presets = (REPO / "hearth/webui/models").glob("hearth*.json")
    assert {json.loads(p.read_text())["base_model_id"] for p in presets} == {
        hc.CLAUDE_MODEL
    }
