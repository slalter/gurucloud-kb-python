"""gurucloud_kb.client_text as a client repository uses it: the installed package, its extra, and the command line."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from gurucloud_kb.client_text import (
    Budget,
    lint_text,
    note_faults,
    note_html,
    plain_layout,
    render_email_html,
    short_subject,
    structure_hits,
)
from gurucloud_kb.client_text.__main__ import main

CLEAN = "The report is ready.\n\n- Two orders ship Monday.\n- One waits for a part.\n"
FAULTY = "The report is ready; see PR #12.\n"


def test_the_structure_rules_and_their_inclusive_limits() -> None:
    def body(words: int) -> str:
        return " ".join(["word"] * words) + "."

    assert structure_hits(body(25)) == []
    assert [(h.rule, h.measured, h.limit) for h in structure_hits(body(26))] == [("long_sentence", 26, 25)]
    bullets = "\n".join(f"- Fact {n}." for n in range(7))
    assert [h.rule for h in structure_hits(bullets)] == ["long_list"]
    assert structure_hits(bullets, Budget(list_bullets=7)) == []


def test_an_application_email_from_a_long_model_written_title_and_note() -> None:
    title = "Pails back-ordered to 11/30 - two large resin loads are being held (PO 1001, 1002) and an extra skid is on its way this week"
    tag = "[T-10073] "
    subject = tag + short_subject(title, Budget().subject_chars - len(tag))
    assert subject == "[T-10073] Pails back-ordered to 11/30"
    note = "**Pails** are short. Two loads are held. The skid ships Friday."
    assert [fault.split(" ")[0] for fault in note_faults(note)] == ["markup", "paragraph"]
    text, html = plain_layout(note), note_html(note)
    assert text == "Pails are short.\n  - Two loads are held.\n  - The skid ships Friday."
    assert html.count("<li>") == 2 and "*" not in html
    assert note_faults(text) == [] and lint_text(text, subject=subject).ok


def test_markdown_renders_as_real_lists() -> None:
    assert "<li>one</li>" in render_email_html("Lead.\n\n- one\n- two")


@pytest.mark.parametrize(("body", "code"), [(CLEAN, 0), (FAULTY, 3)])
def test_command_line_exit_codes(tmp_path: Path, body: str, code: int, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "body.md"
    path.write_text(body)
    assert main([str(path)]) == code
    out = capsys.readouterr().out
    assert out.startswith("clean: " if code == 0 else "2 to reword")


def test_command_line_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "missing.md")]) == 2
    assert "cannot read" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin", io.StringIO(FAULTY))
    assert main(["-", "--json", "--structure-only", "--subject", "x" * 71]) == 3
    assert [hit["rule"] for hit in json.loads(capsys.readouterr().out)["hits"]] == ["long_subject", "semicolon"]
