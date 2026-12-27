"""Wave test: audio a chat tool makes plays for a signed-in person, in the chat and in Library > Media.

Starts its own throwaway stack (audio_stack/compose.yaml): our Open WebUI image with the repo's speech tools and a
stand-in for the model and the voice services. It never talks to the running Hearth. Needs Docker, ffmpeg and
Playwright's browsers. HEARTH_WEBUI_IMAGE picks the image, H1_AUDIO_PORT the loopback port (18093),
H1_AUDIO_SHOTS a folder for screenshots.
"""

import json
import os
import subprocess
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

pytestmark = pytest.mark.wave

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = Path(__file__).with_name("audio_stack") / "compose.yaml"
BASE = f"http://127.0.0.1:{os.environ.get('H1_AUDIO_PORT', '18093')}"
PERSON = {"name": "Test", "email": "test@example.com", "password": "throwaway-pass-1"}
TOOLS = ("hearth_switchboard", "hearth_conversation")
VALVES = {
    "gateway_url": "http://fake:9000",
    "speech_url": "http://fake:9000",
    "api_key": "test-key",
}
DURATION = "a => a.duration"
LENGTH = pytest.approx(2.13, abs=0.2)  # seconds of the tone the stand-in serves
# Play through the element's own loader, so it passes only when the browser really got and decoded the file.
PLAY = "async a => { a.muted = false; a.currentTime = 0; await a.play(); }"
PLAYED = "a => a.currentTime > 0.5"


def call(method, path, body=None, token=""):
    request = urllib.request.Request(  # the test's own loopback stack
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"}
        | ({"Authorization": f"Bearer {token}"} if token else {}),
    )
    with urllib.request.urlopen(request, timeout=60) as resp:  # same loopback stack
        return json.loads(resp.read() or b"null")


def compose(env, *args):
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), *args],
        env=env,
        check=True,
        timeout=600,
    )


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    fixtures = tmp_path_factory.mktemp("audio")
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2.133",
            str(fixtures / "tone.mp3"),
        ],
        check=True,
        timeout=60,
    )
    fixtures.chmod(0o755)
    env = os.environ | {"H1_AUDIO_FIXTURES": str(fixtures)}
    compose(env, "down", "-v", "--remove-orphans")
    try:
        compose(env, "up", "-d", "--wait", "--wait-timeout", "400")
        _set_up()
        yield BASE
    finally:
        compose(env, "down", "-v", "--remove-orphans")


def _set_up():
    """One admin, the repo's tools pointed at the stand-in, and a chat model that has them."""
    token = call("POST", "/api/v1/auths/signup", PERSON)["token"]
    for tool_id in TOOLS:
        source = (ROOT / "hearth/webui/tools" / f"{tool_id}.py").read_text()
        form = {
            "id": tool_id,
            "name": tool_id,
            "content": source,
            "meta": {"description": tool_id},
        }
        call("POST", "/api/v1/tools/create", form, token)
        call("POST", f"/api/v1/tools/id/{tool_id}/valves/update", VALVES, token)
    model = {
        "id": "fake-chat",
        "name": "Fake chat",
        "base_model_id": None,
        "meta": {"toolIds": list(TOOLS)},
        "params": {},
        "access_grants": [],
    }
    call("POST", "/api/v1/models/create", model, token)
    version = call("GET", "/api/version", token=token)["version"]
    settings = {"ui": {"version": version, "showChangelog": False}}
    call("POST", "/api/v1/users/user/settings/update", settings, token)


class Person:
    """A browser signed in through the sign-in page; remembers the status of every file request."""

    def __init__(self, browser):
        self.page = browser.new_page(viewport={"width": 1280, "height": 900})
        self.files = []
        self.page.on("response", self._seen)
        self.page.goto(f"{BASE}/auth")
        self.page.locator("input[autocomplete='email']").fill(PERSON["email"])
        self.page.locator("input[type='password']").fill(PERSON["password"])
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#chat-input")).to_be_visible(timeout=60_000)

    def _seen(self, response):
        if "/api/v1/files/" in response.url and "/content" in response.url:
            self.files.append(response.status)

    def ask(self, words):
        self.page.goto(f"{BASE}/?models=fake-chat")
        # Typing before the model is picked, or before the page has settled, sends nothing.
        self.page.wait_for_load_state("networkidle")
        chosen = self.page.get_by_role("button", name="Selected model: Fake chat")
        expect(chosen).to_be_visible(timeout=60_000)
        self.page.locator("#chat-input").click()
        self.page.keyboard.type(words)
        self.page.get_by_role("button", name="Send message").click()
        expect(self.page.get_by_text("Done.", exact=True)).to_be_visible(timeout=60_000)

    def plays(self, audio):
        """Plays it, checks that no file request was refused, and returns the length the browser read."""
        audio.evaluate(PLAY)
        self.page.wait_for_function(PLAYED, arg=audio.element_handle(), timeout=20_000)
        assert self.files and set(self.files) <= {200, 206}, self.files
        return audio.evaluate(DURATION)

    def snap(self, name):
        folder = os.environ.get("H1_AUDIO_SHOTS")
        if folder:
            self.page.screenshot(path=f"{folder}/{name}.png")


@pytest.fixture(scope="module", params=["chromium", "firefox"])
def person(stack, request):
    with sync_playwright() as pw:
        browser = getattr(pw, request.param).launch()
        try:
            yield Person(browser)
        finally:
            browser.close()


def test_speech_plays_in_the_chat_and_still_does_after_a_reload(person):
    person.ask("speak")
    audio = person.page.locator("audio[controls]")
    expect(audio).to_have_count(1)
    assert person.plays(audio) == LENGTH
    person.snap("chat-speech")
    person.page.reload()
    expect(audio).to_have_count(1, timeout=60_000)
    assert person.plays(audio) == LENGTH


def test_two_tools_in_one_reply_give_two_players_at_once(person):
    person.ask("both")
    players = person.page.locator("audio[controls]")
    expect(players).to_have_count(2)
    assert [person.plays(players.nth(index)) for index in range(2)] == [LENGTH] * 2
    person.snap("chat-two")


def test_the_gallery_shows_the_length_filters_by_model_and_plays(person):
    person.page.goto(f"{BASE}/library/media?kind=audio")
    expect(person.page.get_by_text("2.1 s").first).to_be_visible(timeout=60_000)
    person.page.locator("select").select_option("kokoro")
    card = person.page.locator("audio[controls]").first
    assert person.plays(card) == LENGTH
    person.snap("gallery")
    person.page.get_by_role("button", name="audio:").first.click()
    dialog = person.page.get_by_role("dialog")
    expect(dialog.get_by_text("2.1 s")).to_be_visible()
    assert person.plays(dialog.locator("audio")) == LENGTH
    person.snap("gallery-detail")
