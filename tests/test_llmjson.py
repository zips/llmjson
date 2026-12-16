import io
import json

import pytest

import llmjson
from llmjson import NoJSONError, loads, parse


def test_valid_json_passes_through_with_no_repairs():
    assert parse(' {"a": [1, 2.5, true, null], "b": "x"} ') == ({"a": [1, 2.5, True, None], "b": "x"}, [])


def test_takes_json_out_of_a_code_fence_and_ignores_the_chatter():
    reply = 'Sure! Here is the result:\n\n```json\n{"category": "billing", "priority": 2}\n```\n\nLet me know if you need anything else.'
    assert parse(reply) == ({"category": "billing", "priority": 2}, ["removed text around the JSON"])


def test_takes_json_out_of_plain_prose():
    assert loads('The answer is {"ok": true} as requested.') == {"ok": True}
    assert loads("Items: [1, 2, 3]. Done.") == [1, 2, 3]


def test_braces_in_prose_before_the_json_are_skipped():
    assert loads('Use the {name} placeholder. Result: {"name": "Dana"}') == {"name": "Dana"}


@pytest.mark.parametrize(
    "broken, expected, repair",
    [
        ('{"a": 1, "b": [1, 2,],}', {"a": 1, "b": [1, 2]}, "removed trailing commas"),
        ("{'a': 'it''s'}".replace("''", "\\'"), {"a": "it's"}, "converted single or curly quotes to double quotes"),
        ('{"a": True, "b": None, "c": False}', {"a": True, "b": None, "c": False}, "converted Python literals (True, False, None)"),
        ('{name: "Dana", user_id: 7}', {"name": "Dana", "user_id": 7}, "quoted bare keys"),
        ('{"a": 1 // the count\n, "b": 2 /* two */}', {"a": 1, "b": 2}, "removed comments"),
        ('{"a": 1 "b": 2}', {"a": 1, "b": 2}, "added missing commas"),
        ('[{"a": 1}\n{"a": 2}]', [{"a": 1}, {"a": 2}], "added missing commas"),
        ('{"text": "line one\nline two"}', {"text": "line one\nline two"}, "allowed line breaks inside a string"),
    ],
)
def test_common_mistakes_are_repaired_and_named(broken, expected, repair):
    value, repairs = parse(broken)
    assert value == expected
    assert repair in repairs


def test_curly_quotes_are_read_as_quotes():
    left, right = "\N{LEFT DOUBLE QUOTATION MARK}", "\N{RIGHT DOUBLE QUOTATION MARK}"
    assert loads("{" + left + "a" + right + ": " + left + "b" + right + "}") == {"a": "b"}


def test_escapes_inside_strings_are_kept():
    reply = r'Here: {"a": "tab\t quote\" slash\\ CODE \q"}'.replace("CODE", "\\" + "u0041")
    assert loads(reply) == {"a": 'tab\t quote" slash\\ A q'}


@pytest.mark.parametrize(
    "cut_off, expected",
    [
        ('{"items": [{"id": 1, "name": "Oak table"}, {"id": 2, "name": "Ash ch', {"items": [{"id": 1, "name": "Oak table"}, {"id": 2, "name": "Ash ch"}]}),
        ('{"a": 1, "b": ', {"a": 1}),
        ('{"a": 1, "b"', {"a": 1}),
        ('{"a": 1, "b": tr', {"a": 1}),
        ('{"a": 1, "total": 12', {"a": 1}),
        ('[1, 2, [3, 4', [1, 2, [3]]),
        ('```json\n{"a": {"b": [true, fal', {"a": {"b": [True]}}),
    ],
)
def test_output_that_was_cut_off_is_closed_without_inventing_values(cut_off, expected):
    assert loads(cut_off) == expected


def test_a_cut_off_reply_says_what_was_done():
    _, repairs = parse('{"a": "x", "b": [1, 2')
    assert "closed brackets that were left open" in repairs
    assert "dropped a value that was cut off" in repairs


@pytest.mark.parametrize("text", ["", "I could not find that order.", "Use the {name} placeholder.", "{ this is not json }", '{"a": hello}', "42", '"just a string"'])
def test_text_without_json_is_refused(text):
    with pytest.raises(NoJSONError):
        loads(text)


def test_the_first_json_value_wins_and_nesting_is_kept():
    assert loads('{"a": {"b": [1, {"c": []}]}} and later {"other": 1}') == {"a": {"b": [1, {"c": []}]}}
    assert loads("[] trailing") == []


def test_command_reads_stdin_and_explains(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("Result: {'ok': True,}"))
    assert llmjson.main(["--explain"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"ok": True}
    assert "repaired: removed trailing commas" in err and "repaired: removed text around the JSON" in err


def test_command_reads_a_file_and_reports_failures(tmp_path, capsys):
    good = tmp_path / "reply.txt"
    good.write_text('{"a": 1}', encoding="utf-8")
    assert llmjson.main([str(good), "--explain"]) == 0
    assert "already valid JSON" in capsys.readouterr().err
    bad = tmp_path / "bad.txt"
    bad.write_text("no json here", encoding="utf-8")
    assert llmjson.main([str(bad)]) == 1
    assert llmjson.main([str(tmp_path / "missing.txt")]) == 1
    assert llmjson.main(["--nope"]) == 2
    assert llmjson.main(["a", "b"]) == 2
