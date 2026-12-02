"""Read and write the small subset of Lua that WoW SavedVariables use.

The in-game addon saves its data as Lua assignments (`WoWGoldFinderDB = { ... }`). This parser
only understands literals (tables, strings, numbers, booleans, nil) and never runs anything,
so a damaged or tampered file can't execute code; anything else is a ParseError.
"""
import math
import re

MAX_DEPTH = 64


class ParseError(ValueError):
    pass


_NUM = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "\n": "\n"}


class _P:
    def __init__(self, text):
        self.s, self.i = text, 0

    def err(self, msg):
        line = self.s.count("\n", 0, self.i) + 1
        raise ParseError(f"{msg} (line {line})")

    def ws(self):
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\n;":
                self.i += 1
            elif s.startswith("--", self.i):
                m = re.match(r"--\[(=*)\[", s[self.i:])
                if m:
                    end = s.find("]" + m.group(1) + "]", self.i)
                    self.i = len(s) if end < 0 else end + len(m.group(1)) + 2
                else:
                    nl = s.find("\n", self.i)
                    self.i = len(s) if nl < 0 else nl + 1
            else:
                break

    def peek(self):
        self.ws()
        return self.s[self.i] if self.i < len(self.s) else ""

    def expect(self, c):
        if self.peek() != c:
            self.err(f"expected {c!r}")
        self.i += 1

    def value(self, depth=0):
        if depth > MAX_DEPTH:
            self.err("nested too deeply")
        c = self.peek()
        if c == "{":
            return self.table(depth + 1)
        if c in "\"'":
            return self.string()
        if c == "[" and re.match(r"\[=*\[", self.s[self.i:]):
            return self.long_string()
        m = _NAME.match(self.s, self.i)
        if m:
            word = m.group(0)
            if word in ("true", "false", "nil"):
                self.i = m.end()
                return {"true": True, "false": False, "nil": None}[word]
            self.err(f"unexpected name {word!r}")
        m = _NUM.match(self.s, self.i)
        if m:
            self.i = m.end()
            t = m.group(0)
            if "x" in t.lower():
                return int(t, 16)
            v = float(t)
            return int(v) if v.is_integer() and not any(ch in t for ch in ".eE") else v
        if self.s.startswith(("inf", "-inf", "nan"), self.i):
            self.err("non-finite number")
        self.err("unexpected character")

    def string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        s = self.s
        while True:
            if self.i >= len(s):
                self.err("unterminated string")
            c = s[self.i]
            if c == q:
                self.i += 1
                return "".join(out)
            if c == "\n":
                self.err("newline in string")
            if c == "\\":
                self.i += 1
                e = s[self.i:self.i + 1]
                if e in _ESC:
                    out.append(_ESC[e])
                    self.i += 1
                elif e.isdigit():
                    m = re.match(r"\d{1,3}", s[self.i:])
                    out.append(chr(int(m.group(0)) & 0xFF))
                    self.i += len(m.group(0))
                else:
                    self.err("bad escape")
            else:
                out.append(c)
                self.i += 1

    def long_string(self):
        m = re.match(r"\[(=*)\[", self.s[self.i:])
        close = "]" + m.group(1) + "]"
        start = self.i + len(m.group(0))
        end = self.s.find(close, start)
        if end < 0:
            self.err("unterminated long string")
        self.i = end + len(close)
        text = self.s[start:end]
        return text[1:] if text.startswith("\n") else text

    def table(self, depth):
        self.expect("{")
        arr, obj = [], {}
        n = 1
        while True:
            c = self.peek()
            if c == "}":
                self.i += 1
                break
            if c == "[" and not re.match(r"\[=*\[", self.s[self.i:]):
                self.i += 1
                key = self.value(depth)
                if not isinstance(key, (str, int, float, bool)):
                    self.err("unsupported table key")
                self.expect("]")
                self.expect("=")
                val = self.value(depth)
                if val is not None:  # `k = nil` means no entry, as in Lua
                    obj[key] = val
            else:
                m = _NAME.match(self.s, self.i)
                after = self.s[m.end():].lstrip(" \t\r\n") if m else ""
                if m and m.group(0) not in ("true", "false", "nil") and after.startswith("=") and not after.startswith("=="):
                    self.i = m.end()
                    self.expect("=")
                    val = self.value(depth)
                    if val is not None:
                        obj[m.group(0)] = val
                else:
                    obj[n] = self.value(depth)
                    n += 1
            c = self.peek()
            if c in ",;":
                self.i += 1
            elif c != "}":
                self.err("expected ',' or '}'")
        # a table with only 1..n keys is a list
        if obj and all(isinstance(k, int) for k in obj) and set(obj) == set(range(1, len(obj) + 1)):
            arr = [obj[k] for k in range(1, len(obj) + 1)]
            return arr
        return obj


def loads(text):
    """Parse a SavedVariables file: {"VarName": value, ...}."""
    p = _P(text)
    out = {}
    while True:
        p.ws()
        if p.i >= len(p.s):
            return out
        m = _NAME.match(p.s, p.i)
        if not m:
            p.err("expected a variable name")
        p.i = m.end()
        p.expect("=")
        out[m.group(0)] = p.value()


# ---- writing ---------------------------------------------------------------------------

def _str(s):
    out = ['"']
    for ch in str(s):
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif o < 32 or o == 127:
            out.append(f"\\{o:03d}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def dumps(v, indent=0, compact_depth=2):
    """Lua literal for v (dict, list, str, int, float, bool, None)."""
    if v is None:
        return "nil"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return "nil"
        return str(int(v)) if v.is_integer() else repr(round(v, 4))
    if isinstance(v, str):
        return _str(v)
    pad = "" if indent >= compact_depth else "\n" + "  " * (indent + 1)
    end = "" if indent >= compact_depth else "\n" + "  " * indent
    sep = "," if indent >= compact_depth else ","
    if isinstance(v, (list, tuple)):
        if not v:
            return "{}"
        return "{" + sep.join(pad + dumps(x, indent + 1, compact_depth) for x in v) + end + "}"
    if isinstance(v, dict):
        if not v:
            return "{}"
        parts = []
        for k, x in v.items():
            if isinstance(k, str) and _NAME.fullmatch(k) and k not in LUA_KEYWORDS:
                key = k
            elif isinstance(k, bool) or not isinstance(k, (int, str)):
                raise TypeError(f"unsupported key {k!r}")
            else:
                key = f"[{dumps(k)}]"
            parts.append(f"{pad}{key}={dumps(x, indent + 1, compact_depth)}")
        return "{" + sep.join(parts) + end + "}"
    raise TypeError(f"can't write {type(v).__name__} as Lua")


LUA_KEYWORDS = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function", "if", "in",
                "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while", "goto"}
