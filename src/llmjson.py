"""llmjson: get valid JSON out of an LLM reply.

Models asked for JSON often wrap it in prose or a code fence, add a trailing
comma, use single quotes, or stop halfway because they hit a token limit.
This finds the JSON in the reply and repairs those mistakes. It never
invents values: when a repair would be a guess, it raises instead.

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

__version__ = "0.1.0"

_MISSING = object()  # a value that was cut off before it started
_FENCE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n(.*?)(?:```|\Z)", re.S)
_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_BARE_KEY = re.compile(r"[A-Za-z_$][A-Za-z0-9_$-]*")
_LITERALS = {"true": True, "false": False, "null": None, "True": True, "False": False, "None": None}
_ESCAPES = {'"': '"', "'": "'", "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_LEFT, _RIGHT = "\N{LEFT DOUBLE QUOTATION MARK}", "\N{RIGHT DOUBLE QUOTATION MARK}"
_CLOSERS = {'"': '"', "'": "'", _LEFT: _LEFT + _RIGHT, _RIGHT: _LEFT + _RIGHT}


class NoJSONError(ValueError):
    """The text holds nothing that can be read as a JSON object or array."""


class _Reject(Exception):
    """This starting point is not JSON; try the next one."""


class _Parser:
    def __init__(self, text: str, start: int) -> None:
        self.text = text
        self.i = start
        self.repairs: set[str] = set()

    def note(self, repair: str) -> None:
        self.repairs.add(repair)

    def peek(self) -> str:
        return self.text[self.i] if self.i < len(self.text) else ""

    def skip(self) -> None:
        """Move past spaces and comments."""
        text = self.text
        while self.i < len(text):
            if text[self.i].isspace():
                self.i += 1
            elif text.startswith("//", self.i):
                end = text.find("\n", self.i)
                self.i = len(text) if end < 0 else end
                self.note("removed comments")
            elif text.startswith("/*", self.i):
                end = text.find("*" + "/", self.i + 2)
                self.i = len(text) if end < 0 else end + 2
                self.note("removed comments")
            else:
                return

    def value(self) -> Any:
        self.skip()
        ch = self.peek()
        if ch == "":
            return _MISSING
        if ch == "{":
            return self.object()
        if ch == "[":
            return self.array()
        if ch in _CLOSERS:
            return self.string()
        number = _NUMBER.match(self.text, self.i)
        if number:
            self.i = number.end()
            if self.i == len(self.text):
                # "12" may be the start of "1250": a number at the very end cannot be trusted.
                self.note("dropped a value that was cut off")
                return _MISSING
            text = number.group()
            return float(text) if any(c in text for c in ".eE") else int(text)
        word = re.compile(r"[A-Za-z]+").match(self.text, self.i)
        if word:
            self.i = word.end()
            if word.group() in _LITERALS:
                if word.group()[0].isupper() or word.group() == "None":
                    self.note("converted Python literals (True, False, None)")
                return _LITERALS[word.group()]
            if self.i == len(self.text) and any(name.startswith(word.group()) for name in _LITERALS):
                self.note("dropped a value that was cut off")
                return _MISSING
        raise _Reject(f"unexpected text at position {self.i}")

    def string(self) -> str:
        closers = _CLOSERS[self.peek()]
        if self.peek() != '"':
            self.note("converted single or curly quotes to double quotes")
        self.i += 1
        out: list[str] = []
        text = self.text
        while self.i < len(text):
            ch = text[self.i]
            if ch in closers:
                self.i += 1
                return "".join(out)
            if ch == "\\" and self.i + 1 < len(text):
                nxt = text[self.i + 1]
                if nxt == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", text[self.i + 2 : self.i + 6]):
                    out.append(chr(int(text[self.i + 2 : self.i + 6], 16)))
                    self.i += 6
                    continue
                out.append(_ESCAPES.get(nxt, nxt))
                self.i += 2
                continue
            if ch == "\n":
                self.note("allowed line breaks inside a string")
            out.append(ch)
            self.i += 1
        self.note("closed a string that was cut off")
        return "".join(out)

    def key(self) -> str:
        if self.peek() in _CLOSERS:
            return self.string()
        bare = _BARE_KEY.match(self.text, self.i)
        if not bare:
            raise _Reject(f"expected a key at position {self.i}")
        self.i = bare.end()
        self.note("quoted bare keys")
        return bare.group()

    def object(self) -> dict[str, Any]:
        self.i += 1
        out: dict[str, Any] = {}
        while True:
            self.skip()
            ch = self.peek()
            if ch == "}":
                self.i += 1
                return out
            if ch == "":
                self.note("closed brackets that were left open")
                return out
            key = self.key()
            self.skip()
            if self.peek() == "":
                self.note("dropped a value that was cut off")
                return out
            if self.peek() != ":":
                raise _Reject(f"expected ':' at position {self.i}")
            self.i += 1
            value = self.value()
            if value is _MISSING:
                self.note("dropped a value that was cut off")
                return out
            out[key] = value
            self.separator("}")

    def array(self) -> list[Any]:
        self.i += 1
        out: list[Any] = []
        while True:
            self.skip()
            ch = self.peek()
            if ch == "]":
                self.i += 1
                return out
            if ch == "":
                self.note("closed brackets that were left open")
                return out
            value = self.value()
            if value is _MISSING:
                return out
            out.append(value)
            self.separator("]")

    def separator(self, closer: str) -> None:
        """Between two items: a comma, the closing bracket, the end of the text, or a forgotten comma."""
        self.skip()
        ch = self.peek()
        if ch == ",":
            self.i += 1
            self.skip()
            if self.peek() == closer:
                self.note("removed trailing commas")
        elif ch not in (closer, ""):
            if ch in _CLOSERS or ch in "{[" or _BARE_KEY.match(ch) or _NUMBER.match(ch):
                self.note("added missing commas")
            else:
                raise _Reject(f"expected ',' or '{closer}' at position {self.i}")


def _starts(text: str) -> list[int]:
    """Places where JSON may begin: inside code fences first, then every { or [ in the text."""
    fenced = [m.start(1) + offset for m in _FENCE.finditer(text) for offset in [len(m.group(1)) - len(m.group(1).lstrip())]]
    fenced = [i for i in fenced if text[i : i + 1] in ("{", "[")]
    return fenced + [m.start() for m in re.finditer(r"[{\[]", text) if m.start() not in fenced]


def parse(text: str) -> tuple[Any, list[str]]:
    """Return the JSON value found in ``text`` and the list of repairs that were needed.

    An empty list means the reply was already valid JSON. Raises NoJSONError
    when the text holds no JSON object or array.
    """
    stripped = text.strip()
    try:
        value = json.loads(stripped)
        if isinstance(value, (dict, list)):
            return value, []
    except ValueError:
        pass
    for start in _starts(text):
        parser = _Parser(text, start)
        try:
            value = parser.value()
        except _Reject:
            continue
        if value in ({}, []) and text[start : parser.i].strip() not in ("{}", "[]"):
            continue  # nothing usable was read, for example "{" followed by prose
        if text[:start].strip() or text[parser.i :].strip():
            parser.note("removed text around the JSON")
        return value, sorted(parser.repairs)
    raise NoJSONError("no JSON object or array found in the text")


def loads(text: str) -> Any:
    """Like json.loads, for text written by a model. Raises NoJSONError if there is no JSON."""
    return parse(text)[0]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    explain = "--explain" in args
    files = [a for a in args if not a.startswith("--")]
    if "--help" in args or len(files) > 1 or any(a.startswith("--") and a != "--explain" for a in args):
        print("usage: llmjson [file] [--explain]   (reads standard input when no file is given)", file=sys.stderr)
        return 2
    try:
        text = open(files[0], encoding="utf-8").read() if files else sys.stdin.read()
        value, repairs = parse(text)
    except (OSError, NoJSONError) as error:
        print(f"llmjson: {error}", file=sys.stderr)
        return 1
    print(json.dumps(value, indent=2, ensure_ascii=False))
    if explain:
        for repair in repairs or ["nothing: the input was already valid JSON"]:
            print(f"repaired: {repair}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
