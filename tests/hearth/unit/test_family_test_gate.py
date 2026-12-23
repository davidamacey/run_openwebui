"""scripts/hearth_family_test.py --gate: one sign-in at the home gate, then Hearth with no form of its own."""

from __future__ import annotations

import importlib.util

from conftest import ROOT

spec = importlib.util.spec_from_file_location(
    "hearth_family_test", ROOT / "scripts/hearth_family_test.py"
)
family = importlib.util.module_from_spec(spec)
spec.loader.exec_module(family)

BASE = "https://hearth.home.example.test"


class FakePage:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, *args))


def test_the_gate_sign_in_fills_only_the_gates_form_and_remembers_the_device():
    page = FakePage()
    family.gate_sign_in(page, BASE, "t-family", "pw")
    assert page.calls == [
        ("goto", BASE),
        ("fill", "#username-textfield", "t-family"),
        ("fill", "#password-textfield", "pw"),
        ("check", "#remember-checkbox"),
        ("click", "#sign-in-button"),
        ("wait_for_selector", "#chat-input"),
    ]


def test_through_the_gate_the_test_asks_for_the_gate_account(
    monkeypatch, caplog, tmp_path
):
    monkeypatch.delenv("HEARTH_TEST_USER", raising=False)
    monkeypatch.setenv("HEARTH_TEST_EMAIL", "a@example.org")
    monkeypatch.setenv("HEARTH_TEST_PASSWORD", "pw")
    monkeypatch.setattr(
        family.sys, "argv", ["x", "--gate", BASE, str(tmp_path / "out")]
    )
    with caplog.at_level("ERROR", logger="hearth_family_test"):
        assert family.main() == 2
    assert "HEARTH_TEST_USER" in caplog.text
    assert not (tmp_path / "out").exists()
