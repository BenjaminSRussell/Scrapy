"""Writes the Python results for the handoff contracts (the parity goldens).

Run from Scraping_project/:  python scripts/handoff_contracts_golden.py
Writes handoff_contracts/tests/fixtures/handoff_cases.txt. Each line is
``<request JSON>\t<response JSON>`` with the Python result: ``{"ok", "value", "error"}``.
Both JSON texts are ``json.dumps(..., sort_keys=True, separators=(",", ":"))`` (ASCII escaped),
which is what the Rust side prints.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1 import js_queue  # noqa: E402
from src.stage3.chunk_handoff import (  # noqa: E402
    ChunkHandoffError,
    serialize_handoff,
    validate_handoff,
)
from src.stage4.chunk_handoff import deserialize_handoff  # noqa: E402

URL = "https://a.edu/p"
HASH = "abc123"


def chunk(i, text, start=None, **over):
    base = {
        "schema_version": 1,
        "chunk_id": f"{HASH}:{i}",
        "chunk_index": i,
        "source_url": URL,
        "source_url_hash": HASH,
        "text": text,
        "start": 0 if start is None else start,
        "end": (0 if start is None else start) + (len(text) if isinstance(text, str) else 0),
    }
    base.update(over)
    return base


def envelope(chunks, **over):
    base = {"schema_version": 1, "source_url": URL, "source_url_hash": HASH, "chunks": chunks}
    base.update(over)
    return base


def without(d, key):
    return {k: v for k, v in d.items() if k != key}


def valid2():
    return envelope([chunk(0, "hello"), chunk(1, "world", start=5)])


cases = []


def validate(name, payload):
    cases.append(("validate", {"payload": payload}))


def ser(name, chunks):
    cases.append(("serialize", {"source_url": URL, "source_url_hash": HASH, "chunks": chunks}))


def deser(payload):
    cases.append(("deserialize", {"payload": payload}))


# validate: valid shapes
validate("empty", envelope([]))
validate("two", valid2())
validate("empty text", envelope([chunk(0, "", start=3)]))
validate("unicode text", envelope([chunk(0, "café ✓")]))
validate("exactly max", envelope([chunk(0, "x" * 5000)]))
# validate: envelope errors
validate("not object", [1])
validate("version 2", envelope([], schema_version=2))
validate("version str", envelope([], schema_version="1"))
validate("version bool", envelope([], schema_version=True))
validate("version float", envelope([], schema_version=1.0))
validate("version missing", without(envelope([]), "schema_version"))
validate("envelope missing", without(envelope([]), "source_url_hash"))
validate("envelope extra", envelope([], extra="x"))
validate("source empty", envelope([], source_url=""))
validate("source padded", envelope([], source_url=" https://a.edu "))
validate("hash number", envelope([], source_url_hash=7))
validate("chunks not list", envelope("nope"))
# validate: chunk errors
validate("chunk not object", envelope([5]))
validate("chunk version", envelope([chunk(0, "a", schema_version=9)]))
validate("chunk missing text", envelope([without(chunk(0, "a"), "text")]))
validate("chunk extra", envelope([chunk(0, "a", more=1)]))
validate("chunk index str", envelope([chunk(0, "a", chunk_index="0")]))
validate("chunk index order", envelope([chunk(0, "a"), chunk(1, "b", chunk_index=0)]))
validate("chunk index bool", envelope([chunk(0, "a", chunk_index=True)]))
validate("text not str", envelope([chunk(0, 12)]))
validate("text too long", envelope([chunk(0, "x" * 5001)]))
validate("start bool", envelope([chunk(0, "a", start=True)]))
validate("start negative", envelope([chunk(0, "ab", start=-1, end=1)]))
validate("end short", envelope([chunk(0, "abc", end=2)]))
validate("end before start", envelope([chunk(0, "", start=4, end=3)]))
validate("chunk source", envelope([chunk(0, "a", source_url="https://other.edu")]))
validate("chunk hash", envelope([chunk(0, "a", source_url_hash="zzz")]))
validate("chunk id empty", envelope([chunk(0, "a", chunk_id="")]))
validate("duplicate id", envelope([chunk(0, "a", chunk_id="same"), chunk(1, "b", chunk_id="same")]))
validate("duplicate quote", envelope([chunk(0, "a", chunk_id="it's"), chunk(1, "b", chunk_id="it's")]))
# serialize
ser("two", valid2()["chunks"])
ser("empty", [])
ser("unicode", [chunk(0, "café ✓ é")])
ser("bad", [chunk(0, "a", chunk_index=3)])
# deserialize
deser(json.dumps(valid2()))
deser(valid2())
deser("{not json")
deser([1, 2])
deser(json.dumps(envelope([chunk(0, "a", schema_version=2)])))

# js_queue: js_spider_enabled(config=cfg, enabled=...) with the env var set per case
JS = []


def js(enabled, env, cfg):
    JS.append((enabled, env, cfg))


js(True, None, {})
js("no", None, {})
js("On", None, {})
js(0, None, {})
js([], None, {})
js([1], None, {})
js(None, "off", {})
js(None, "   ", {"stage1.enable_js_spider": False})
js(None, "TRUE", {})
js(None, "yes", {"stage1.enable_js_spider": False})
js(None, None, {"stage1.enable_js_spider": False})
js(None, None, {"stages.stage1.enable_js_spider": "0"})
js(None, None, {"stage1.enable_js_spider": None, "stages.stage1.enable_js_spider": False})
js(None, None, {"stage1.enable_js_spider": True, "stages.stage1.enable_js_spider": False})
js(None, None, {})
js(None, None, {"stage1.enable_js_spider": "maybe"})
js(None, None, {"stage1.enable_js_spider": 1})
js(None, None, {"stage1.enable_js_spider": 0})
js(None, None, {"stage1.enable_js_spider": ""})

ROWS = [
    [{"status": "pending"}, {"status": "done"}, {"x": 1}, {"status": None}, {"status": "Pending"}],
    None,
    [],
    [{"status": "pending"}, {"status": "pending"}],
]


def write(path):
    lines = []
    for op, args in cases:
        resp = run_py(op, args)
        lines.append(canon(args, op) + "\t" + canon(resp))
    for enabled, env, cfg in JS:
        args = {"enabled": enabled, "env": env, "config": cfg}
        os.environ.pop("ENABLE_JS_SPIDER", None)
        if env is not None:
            os.environ["ENABLE_JS_SPIDER"] = env
        value = js_queue.js_spider_enabled(config=cfg, enabled=enabled)
        lines.append(canon(args, "js_spider_enabled") + "\t" + canon({"ok": True, "value": value, "error": None}))
    os.environ.pop("ENABLE_JS_SPIDER", None)
    for rows in ROWS:
        value = js_queue.count_pending(rows)
        lines.append(canon({"rows": rows}, "count_pending") + "\t" + canon({"ok": True, "value": value, "error": None}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines)


def canon(obj, op=None):
    if op is not None and isinstance(obj, dict) and "ok" not in obj:
        return json.dumps({"op": op, "args": obj}, sort_keys=True, separators=(",", ":"))
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def run_py(op, args):
    try:
        if op == "validate":
            value = validate_handoff(args["payload"])
        elif op == "serialize":
            value = serialize_handoff(args["source_url"], args["source_url_hash"], args["chunks"])
        elif op == "deserialize":
            value = deserialize_handoff(args["payload"])
        else:
            raise AssertionError(op)
        return {"ok": True, "value": value, "error": None}
    except ChunkHandoffError as exc:
        return {"ok": False, "value": None, "error": str(exc)}


if __name__ == "__main__":
    out = ROOT / "handoff_contracts" / "tests" / "fixtures" / "handoff_cases.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    print(write(out), "cases")
