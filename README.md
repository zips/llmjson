# llmjson

[![CI](https://github.com/zips/llmjson/actions/workflows/ci.yml/badge.svg)](https://github.com/zips/llmjson/actions/workflows/ci.yml)

Get valid JSON out of an LLM reply.

You ask a model for JSON and `json.loads` fails, because the reply starts with "Sure! Here is the result:", sits in a code fence, has a trailing comma, uses `True` instead of `true`, or stops halfway because it hit the token limit. llmjson finds the JSON in the reply, repairs those mistakes and tells you what it repaired. Python, standard library only, one file.

````python
import llmjson

reply = """Sure! Here is the result:

```json
{'category': 'billing', 'urgent': True, 'tags': ['refund', 'invoice',],}
```
"""

llmjson.loads(reply)
# {'category': 'billing', 'urgent': True, 'tags': ['refund', 'invoice']}
````

## Install

```bash
pip install git+https://github.com/zips/llmjson
```

Or copy `src/llmjson.py` into your project. It has no dependencies.

## Use

```python
import llmjson

data = llmjson.loads(reply)              # like json.loads, for text a model wrote
data, repairs = llmjson.parse(reply)     # also returns what had to be fixed

if repairs:
    log.warning("model returned sloppy JSON: %s", repairs)
```

`repairs` is an empty list when the reply was already valid JSON, so you can measure how often a prompt or model gets it wrong.

When there is no JSON object or array in the text, both functions raise `llmjson.NoJSONError` (a `ValueError`).

From a shell:

```console
$ echo "Result: {'ok': True,}" | llmjson --explain
{
  "ok": true
}
repaired: converted Python literals (True, False, None)
repaired: converted single or curly quotes to double quotes
repaired: removed text around the JSON
repaired: removed trailing commas
```

## What it repairs

| Problem | Example | Result |
| --- | --- | --- |
| Chatter and code fences around the JSON | `Here you go: {"a": 1} Hope that helps!` | `{"a": 1}` |
| Trailing commas | `{"a": [1, 2,],}` | `{"a": [1, 2]}` |
| Single or curly quotes | `{'a': 'b'}` | `{"a": "b"}` |
| Python literals | `{"a": True, "b": None}` | `{"a": true, "b": null}` |
| Bare keys | `{name: "Dana"}` | `{"name": "Dana"}` |
| Comments | `{"a": 1 // count` ... `}` | `{"a": 1}` |
| Missing commas | `{"a": 1 "b": 2}` | `{"a": 1, "b": 2}` |
| Line breaks inside a string | a raw new line in `"text"` | kept as `\n` |
| Output cut off by a token limit | `{"items": [{"id": 1}, {"id": 2, "name": "Ash ch` | `{"items": [{"id": 1}, {"id": 2, "name": "Ash ch"}]}` |

## What it will not do

It repairs punctuation, never content, and refuses when a repair would be a guess:

- A value that was cut off before it could be read is dropped, not guessed. `{"a": 1, "total": 12` gives `{"a": 1}`, because `12` may be the start of `1250`.
- A string that was cut off is kept as far as it went. Check `repairs` for `closed a string that was cut off` if a half-finished string matters to you.
- Unquoted text values such as `{"a": hello}` are refused.
- Only objects and arrays count. A reply that is a bare number or a bare string is refused.
- When a reply holds several JSON values, you get the first one.
- It does not check the result against a schema. Validate the fields you need.

## Develop

```bash
pip install -e ".[dev]"
pytest
```

The parser was also run against thousands of randomly generated documents, whole and cut off at random points.

MIT licensed.
