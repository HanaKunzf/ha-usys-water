#!/usr/bin/env python3
"""Create a redacted copy of a browser HAR file. Local only, standard library only.

    python tools/sanitize_har.py captures/portal.har

Personal values come from captures/redact.txt (one per line). The output goes to
captures/sanitized/. Only selected HAR fields are copied; everything else is dropped.
Nothing is written if a known personal value is still present in the result.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
import zlib
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlsplit

REDACTED = "REDACTED"
SAFE_HEADERS = {
    "accept", "accept-language", "cache-control", "content-disposition",
    "content-encoding", "content-length", "content-type", "date", "expires",
    "location", "origin", "referer", "server", "x-microsoftajax",
    "x-requested-with", "x-powered-by", "x-aspnet-version", "retry-after",
}
SENSITIVE = re.compile(
    r"pass|pwd|heslo|mail|user_?name|^user$|^login$|token|captcha|^crs$|viewstate"
    r"|eventvalidation|previouspage|secret|session|^sid$|^sig|signature|auth|ticket"
    r"|jwt|api_?key|^key$|^code$",
    re.I,
)
PERSONAL = re.compile(
    r"address|street|city|phone|mobile|first_?name|last_?name|surname|full_?name"
    r"|customer|owner|partner|identification|birth|adresa|ulice|jmeno|prijmeni|telefon",
    re.I,
)
TEXT_MIME = re.compile(r"text/|json|javascript|xml|csv|x-www-form-urlencoded", re.I)
SKIP_MIME = re.compile(r"text/css|image/|font|audio/|video/", re.I)

INPUT_TAG = re.compile(r"<input\b[^>]*>", re.I)
ATTR = r"\b{}\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)"
DELTA_FIELD = re.compile(r"(\|hiddenField\|[^|]*\|)[^|]*(?=\|)")
QUERY = re.compile(r"((?:[?&]|&amp;|\\u0026)([\w$.%\[\]-]+)=)([^&\"'\s<>#\\]+)")
JSON_STRING = re.compile(r"(\\*\"([\w$.-]+)\\*\"\s*:\s*)(\\*\")(.*?)(?<!\\)(\3)")
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+(?:@|%40|&#64;|\\u0040)[\w-]+(?:\.[\w-]+)+", re.I)
PHONE = re.compile(r"(?<![\d.,])(?:(?:\+|00)420[ \u00a0]?)?\d{3}[ \u00a0]\d{3}[ \u00a0]\d{3}(?![\d.,])")
UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
GPS = re.compile(r"(?<![\d.])(?:4[89]|5[01]|1[2-8])\.\d{4,}(?!\d)")
LONG_NUMBER = re.compile(r"(?<!\d)(?<!\d\.)\d{7,}(?!\d)")
LONG_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
# Identifiers made of words (ASP.NET element ids, URL paths) are not tokens.
WORDY = re.compile(
    # Possessive quantifiers: without them long strings take exponential time.
    r"(?:(?:[A-Z]{0,4}+[a-z]{2,}+\d{0,2}+|[A-Z]{2,6}+\d{0,3}+|\d{1,4}+)*+(?:[_/-]|$))+"
)


def embedded_json(token: str) -> str | None:
    """Decode base64 (optionally compressed) JSON, such as chart data."""
    if len(token) < 64:
        return None
    try:
        data = base64.b64decode(token + "=" * (-len(token) % 4), validate=True)
    except ValueError:
        return None
    for wbits in (None, 47, -15):  # plain, zlib/gzip, raw deflate
        try:
            text = (data if wbits is None else zlib.decompress(data, wbits)).decode("utf-8-sig")
            # DevExpress charts embed JavaScript dates, which are not valid JSON.
            if isinstance(json.loads(re.sub(r"new Date\([^)]*\)", "0", text)), (dict, list)):
                return text
        except (ValueError, zlib.error):
            continue
    return None


def is_time(number: str) -> bool:
    """True for epoch and compact calendar timestamps, which must survive."""
    if len(number) in (10, 13):
        seconds = int(number[:10])
        if 1262304000 <= seconds <= 2051222400:  # 2010-2035
            return True
    formats = {8: "%Y%m%d", 12: "%Y%m%d%H%M", 14: "%Y%m%d%H%M%S"}
    if len(number) in formats:
        try:
            return 2010 <= datetime.strptime(number, formats[len(number)]).year <= 2035
        except ValueError:
            pass
    return False


def any_case(text: str) -> str:
    """Escaped text whose ASCII letters match in either case."""
    return "".join(f"[{c.lower()}{c.upper()}]" if c.isascii() and c.isalpha() else re.escape(c)
                   for c in text)


def secret_pattern(value: str) -> str:
    """Match a value in plain, URL, HTML-entity and JSON-escaped form.

    Case is spelled out rather than using re.I, which disables a large speed-up.
    """
    space = r"(?:\s|\+|%20|%2520|%[cC]2%[aA]0|&nbsp;|&#160;|\\+u00[aA]0)"
    if "-" in value.strip("- "):  # "12 - 34" and "12-34" are the same value
        dash = f"{space}*(?:-|%2[dD]|\u2013){space}*"
        return dash.join(secret_pattern(p) for p in value.split("-") if p.strip())
    parts = []
    for word in value.split():
        chars = []
        for char in word:
            forms = {re.escape(char)}
            for c in {char, char.lower(), char.upper()}:
                if len(c) != 1:
                    continue
                n = ord(c)
                encoded = "".join(f"%{b:02x}" for b in c.encode())
                forms |= {
                    re.escape(c), any_case(encoded), any_case(encoded.replace("%", "%25")),
                    re.escape(quote(c, safe="")), re.escape(html.escape(c)),
                    rf"&#0*{n};", rf"&#[xX]0*{any_case(f'{n:x}')};",
                    rf"\\+u{any_case(f'{n:04x}')}",
                }
            chars.append("(?:" + "|".join(sorted(forms, key=len, reverse=True)) + ")")
        parts.append("".join(chars))
    return f"{space}+".join(parts)


class Sanitizer:
    def __init__(self, secrets: list[str]) -> None:
        self.counts: Counter[str] = Counter()
        self.aliases: dict[str, str] = {}
        self.done: dict[str, str] = {}
        unique = {" ".join(s.split()).casefold(): " ".join(s.split()) for s in secrets}
        self.secrets = sorted(unique.values(), key=len, reverse=True)
        self.patterns = []
        for secret in self.secrets:
            # Short values only match as whole words, or they would shred the file.
            body = secret_pattern(secret)
            if len(secret) < 5:
                body = rf"(?<![^\W_]){body}(?![^\W_])"
            self.patterns.append(re.compile(body))

    def hide(self, kind: str) -> str:
        self.counts[kind] += 1
        return REDACTED

    def number(self, match: re.Match[str]) -> str:
        """Same number -> same fake number of equal length, so links stay visible."""
        value = match.group()
        if is_time(value):
            return value
        self.counts["long number"] += 1
        if value not in self.aliases:
            serial = str(len(self.aliases) + 1)
            self.aliases[value] = "9" + serial.zfill(len(value) - 1)
        return self.aliases[value]

    def token(self, match: re.Match[str]) -> str:
        value = match.group()
        if value.isdigit() or value.startswith("ctl00_") or WORDY.fullmatch(value):
            return value
        decoded = embedded_json(value)
        if decoded is not None:
            self.counts["decoded base64 JSON"] += 1
            return f"BASE64<{self.text(decoded)}>"
        return self.hide("token")

    def input_tag(self, match: re.Match[str]) -> str:
        tag = match.group()

        def attr(name: str) -> str:
            found = re.search(ATTR.format(name), tag, re.I)
            return found.group(1).strip("\"'") if found else ""

        value, kind = attr("value"), (attr("type") or "text").lower()
        if not value:
            return tag
        name = re.split(r"[$:]", attr("name") or attr("id"))[-1]
        personal = kind in ("text", "email", "tel", "password") and not re.fullmatch(
            r"[\d.:/ -]{6,16}", value
        )
        if personal or SENSITIVE.search(name) or PERSONAL.search(name):
            self.counts["form value"] += 1
            return re.sub(ATTR.format("value"), f'value="{REDACTED}"', tag, flags=re.I)
        return tag

    def text(self, value: str) -> str:
        """Redact a string. Repeated strings (scripts, pages) are processed once."""
        if value not in self.done:
            self.done[value] = self.redact(value)
        return self.done[value]

    def redact(self, value: str) -> str:
        for pattern in self.patterns:
            value = pattern.sub(lambda _: self.hide("listed value"), value)
        value = INPUT_TAG.sub(self.input_tag, value)
        value = DELTA_FIELD.sub(lambda m: m.group(1) + self.hide("form value"), value)

        def query(m: re.Match[str]) -> str:
            name = re.split(r"[$.]", unquote(m.group(2)))[-1]
            if SENSITIVE.search(name) or len(m.group(3)) >= 32:
                return m.group(1) + self.hide("query value")
            return m.group()

        def json_string(m: re.Match[str]) -> str:
            if m.group(4) and (SENSITIVE.search(m.group(2)) or PERSONAL.search(m.group(2))):
                return m.group(1) + m.group(3) + self.hide("JSON value") + m.group(5)
            return m.group()

        value = QUERY.sub(query, value)
        value = JSON_STRING.sub(json_string, value)
        value = EMAIL.sub(lambda _: self.hide("e-mail"), value)
        value = PHONE.sub(lambda _: self.hide("phone"), value)
        value = UUID.sub(lambda _: self.hide("UUID"), value)
        value = LONG_TOKEN.sub(self.token, value)
        value = GPS.sub(lambda _: "0.0", value)
        return LONG_NUMBER.sub(self.number, value)

    def headers(self, headers: list[dict]) -> list[dict]:
        result = []
        for header in headers:
            name, value = header.get("name", ""), header.get("value", "")
            if name.lower() == "set-cookie":
                # The cookie name and its lifetime matter; the value never does.
                cookie, _, rest = value.partition(";")
                value = self.text(cookie.split("=", 1)[0]) + f"={REDACTED};" + self.text(rest)
            elif name.lower() in SAFE_HEADERS:
                value = self.text(value)
            else:
                value = self.hide("header")
            result.append({"name": self.text(name), "value": value})
        return result

    def post_data(self, post: dict) -> dict:
        mime, body = post.get("mimeType", ""), post.get("text") or ""
        if "x-www-form-urlencoded" in mime:
            pairs = [(p.get("name", ""), p.get("value", "")) for p in form_pairs(post)]
            params = []
            for name, value in pairs:
                last = re.split(r"[$:]", name)[-1]
                hidden = value and (SENSITIVE.search(last) or PERSONAL.search(last))
                clean = self.hide("form value") if hidden else self.text(value)
                params.append({"name": self.text(name), "value": clean})
            return {"mimeType": self.text(mime), "params": params}
        if "json" in mime or "text/plain" in mime:
            return {"mimeType": self.text(mime), "text": self.text(body)}
        return {"mimeType": self.text(mime.split(";")[0]), "text": "[body dropped]"}

    def content(self, content: dict) -> dict:
        mime, body = content.get("mimeType", ""), content.get("text")
        result = {"mimeType": self.text(mime), "size": content.get("size", 0)}
        if not body:
            return result
        if SKIP_MIME.search(mime) or not TEXT_MIME.search(mime):
            result["comment"] = "body dropped (not text)"
            return result
        if content.get("encoding") == "base64":
            body = base64.b64decode(body).decode("utf-8", errors="replace")
        result["text"] = self.text(body)
        return result

    def har(self, har: dict) -> dict:
        entries = []
        total = len(har["log"]["entries"])
        for index, entry in enumerate(har["log"]["entries"], 1):
            if index % 25 == 0:
                print(f"  {index}/{total} requests", file=sys.stderr, flush=True)
            request, response = entry["request"], entry["response"]
            clean = {
                "startedDateTime": entry.get("startedDateTime"),
                "request": {
                    "method": request["method"],
                    "url": self.text(request["url"]),
                    "headers": self.headers(request.get("headers", [])),
                },
                "response": {
                    "status": response["status"],
                    "redirectURL": self.text(response.get("redirectURL") or ""),
                    "headers": self.headers(response.get("headers", [])),
                    "content": self.content(response.get("content", {})),
                },
            }
            if request.get("postData"):
                clean["request"]["postData"] = self.post_data(request["postData"])
            entries.append(clean)
        return {"log": {"version": "1.2", "creator": {"name": "sanitize_har", "version": "1"},
                        "entries": entries}}

    def leaks(self, clean: dict) -> int:
        """Number of listed values still present anywhere in the result."""
        strings: list[str] = []

        def walk(node: object) -> None:
            if isinstance(node, dict):
                for item in node.values():
                    walk(item)
            elif isinstance(node, list):
                for item in node:
                    walk(item)
            elif isinstance(node, str):
                strings.append(node)

        walk(clean)
        blob = "\n".join(dict.fromkeys(strings))
        return sum(bool(p.search(blob)) for p in self.patterns)


def form_pairs(post: dict) -> list[dict]:
    if post.get("text"):
        return [{"name": n, "value": v}
                for n, v in parse_qsl(post["text"], keep_blank_values=True)]
    return [{"name": unquote(p.get("name", "")), "value": unquote(p.get("value") or "")}
            for p in post.get("params", [])]


def login_values(har: dict) -> list[str]:
    """User names and passwords typed into forms."""
    found = []
    for entry in har["log"]["entries"]:
        post = entry["request"].get("postData") or {}
        if "x-www-form-urlencoded" not in post.get("mimeType", ""):
            continue
        for pair in form_pairs(post):
            last = re.split(r"[$:]", pair["name"])[-1]
            if re.search(r"pass|pwd|heslo|mail|user_?name", last, re.I) and len(pair["value"]) >= 3:
                found.append(pair["value"])
    return found


def read_list(path: Path) -> list[str]:
    if not path.exists():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a redacted copy of a HAR file.")
    parser.add_argument("har", type=Path)
    parser.add_argument("--redact", type=Path, default=Path("captures/redact.txt"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    listed = read_list(args.redact)
    if not listed:
        print(f"STOP: add your personal values to {args.redact} first.", file=sys.stderr)
        return 2
    if any(len(value) < 3 for value in listed):
        print("STOP: every listed value needs at least 3 characters.", file=sys.stderr)
        return 2
    output = args.output or Path("captures/sanitized") / args.har.name
    if output.resolve() == args.har.resolve():
        print("STOP: the output would overwrite the original.", file=sys.stderr)
        return 2

    har = json.loads(args.har.read_text(encoding="utf-8-sig"))
    if not har["log"]["entries"]:
        print("STOP: this HAR contains no requests. Record and export it again.", file=sys.stderr)
        return 2
    sanitizer = Sanitizer(listed + login_values(har))
    clean = sanitizer.har(har)
    leaks = sanitizer.leaks(clean)
    if leaks:
        print(f"STOP: {leaks} listed value(s) survived. Nothing was written.", file=sys.stderr)
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")

    entries = clean["log"]["entries"]
    hosts = Counter(urlsplit(e["request"]["url"]).hostname for e in entries)
    print(f"Wrote {output} ({len(entries)} requests)")
    print("Hosts: " + ", ".join(f"{h} ({n})" for h, n in hosts.most_common()))
    print("Redacted: " + ", ".join(f"{k}: {n}" for k, n in sorted(sanitizer.counts.items())))
    print("Names or addresses missing from the list are NOT detected. Search the output for them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
