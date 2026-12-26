"""All personal data here is invented."""
import base64
import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
import sanitize_har as sh  # noqa: E402

LOGIN = "ctl00$ctl00$lvLoginForm$LoginDialog1$"
TOKEN = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dF3gH5jK7"


def entry(body="", mime="text/html", url="https://portal.example/Userdata/Data.aspx",
          post=None, headers=(), encoding=None):
    content = {"mimeType": mime, "size": len(body), "text": body}
    if encoding:
        content["encoding"] = encoding
    request = {"method": "POST" if post else "GET", "url": url, "headers": list(headers),
               "cookies": [{"name": "s", "value": "COOKIEVALUE"}]}
    if post:
        request["postData"] = {"mimeType": "application/x-www-form-urlencoded",
                               "text": urlencode(post)}
    return {"startedDateTime": "2026-12-26T14:00:00Z", "request": request,
            "response": {"status": 200, "headers": [
                {"name": "Set-Cookie", "value": "ASP.NET_SessionId=COOKIEVALUE; path=/"}],
                "content": content}}


def clean(*entries, secrets=("Žofie Příkladová", "Dlouhá 12")):
    har = {"log": {"entries": list(entries)}}
    s = sh.Sanitizer(list(secrets) + sh.login_values(har))
    result = s.har(har)
    return s, result, json.dumps(result, ensure_ascii=False)


def body(text, **kwargs):
    return clean(entry(text, **kwargs))[1]["log"]["entries"][0]["response"]["content"].get("text")


class Removes(unittest.TestCase):
    def test_login_and_cookies(self):
        post = {LOGIN + "edEmail": "zofie@example.com", LOGIN + "edPassword": "S3cr&t heslo",
                "__VIEWSTATE": "abc", LOGIN + "btnLogin": "Vstoupit"}
        s, result, out = clean(entry("Echo S3cr&amp;t heslo", post=post, headers=[
            {"name": "Cookie", "value": "s=COOKIEVALUE"}, {"name": "X-Odd", "value": "ODDVALUE"}]))
        for bad in ("zofie", "S3cr", "COOKIEVALUE", "ODDVALUE", "abc"):
            self.assertNotIn(bad, out)
        self.assertIn("ASP.NET_SessionId=REDACTED", out)
        self.assertIn("edPassword", out)
        self.assertIn("Vstoupit", out)
        self.assertEqual(s.leaks(result), 0)

    def test_listed_value_in_every_encoding(self):
        name = "Žofie Příkladová"
        entities = "".join(f"&#{ord(c)};" if ord(c) > 127 else c for c in name)
        for form in (name, name.upper(), name.replace(" ", "\u00a0"), entities,
                     json.dumps(name)[1:-1], json.dumps(json.dumps(name))[1:-1],
                     urlencode({"n": name}), name.replace(" ", "&nbsp;")):
            with self.subTest(form=form):
                out = body(f"<b>{form}</b>")
                self.assertIn("REDACTED", out)
                self.assertNotIn("kladov", out.lower())

    def test_spacing_around_dash_does_not_matter(self):
        for listed in ("4321 - 98", "4321-98"):
            with self.subTest(listed=listed):
                _, _, out = clean(entry("[4321 - 98] [4321-98] [4321-98-V1]"), secrets=[listed])
                self.assertNotIn("4321", out)
                self.assertIn("-V1", out)

    def test_embedded_base64_json_is_decoded_and_cleaned(self):
        data = json.dumps([{"who": "Dlouhá 12", "at": "2026-12-26T08:00:00", "v": 1.234}] * 5)
        data = data.replace('"2026-12-26T08:00:00"', "new Date(2026,11,26,8,0,0)")
        for raw in (data.encode(), zlib.compress(data.encode())):
            out = body("{'storeData':'" + base64.b64encode(raw).decode() + "'}")
            self.assertIn("1.234", out)
            self.assertIn("REDACTED", out)
            self.assertNotIn("Dlouh", out)

    def test_birth_date_and_title(self):
        name = "ctl00$UserDataContentPlaceHolder$EdPartnerIdentification1"
        page = f'<input name="{name}" type="text" value="01/02/1903" />'
        _, _, out = clean(entry(page, post={name: "01/02/1903", "x$edPartnerTitle": "Ing."}))
        self.assertNotIn("1903", out)
        self.assertNotIn("Ing.", out)

    def test_state_fields(self):
        out = body('<input type="hidden" name="__VIEWSTATE" id="v" value="/wEPshort" />'
                   '<input name="a$edName" type="text" value="Karel" />'
                   "1|#||4|9|hiddenField|__EVENTVALIDATION|/wEWother|0|")
        for bad in ("wEPshort", "Karel", "wEWother"):
            self.assertNotIn(bad, out)

    def test_tokens_and_patterns(self):
        out = body(f'<a href="https://data.example/x?token=short1&amp;page=2">{TOKEN}</a> '
                   'x@example.com +420 601 234 567 49.963512 '
                   '{"customerName": "Karel", "accessToken":"q1"} ')
        for bad in ("short1", TOKEN, "x@example", "601 234", "49.96", "Karel", "q1"):
            self.assertNotIn(bad, out)
        self.assertIn("page=2", out)

    def test_base64_body_and_binary(self):
        raw = base64.b64encode("Dlouhá 12".encode()).decode()
        self.assertEqual(body(raw, encoding="base64"), "REDACTED")
        self.assertIsNone(body(raw, mime="application/pdf", encoding="base64"))

    def test_same_number_gets_same_alias(self):
        out = body("12345678 87654321 12345678").split()
        self.assertEqual(out[0], out[2])
        self.assertNotEqual(out[0], out[1])
        self.assertNotIn("12345678", out)


class Speed(unittest.TestCase):
    def test_long_strings_do_not_hang(self):
        start = time.perf_counter()
        for text in ("a" * 60 + "+", "abcDefGhi" * 20 + "+x", "a1" * 100_000, "w" * 200_000):
            body(text)
        self.assertLess(time.perf_counter() - start, 10)


class Keeps(unittest.TestCase):
    def test_readings_times_and_ids(self):
        text = ('[[1798268400000,123.456],[1798272000000,123.4570000001]] 20261226 '
                '26.12.2026 8:00 123456 '
                'ctl00_ctl00_ctl00_ContentPlaceHolder1Common_ContentPlaceHolder1_'
                'UserDataContentPlaceHolder_GraphFilter1_edGraphLength '
                'ctl00_ctl00_MainMenu1_menuCpSelect '
                '<input type="text" name="edDateFrom" value="01.12.2026" />')
        self.assertEqual(body(text), text)

    def test_json_stays_valid(self):
        out = body('{"meter": 12345678, "email": "a@example.com", "v": [1.5]}',
                   mime="application/json")
        self.assertEqual(json.loads(out)["v"], [1.5])


class CommandLine(unittest.TestCase):
    def run_main(self, listed, entries=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entries = [entry("Dlouhá 12")] if entries is None else entries
            (root / "in.har").write_text(json.dumps({"log": {"entries": entries}}))
            (root / "list.txt").write_text(listed, encoding="utf-8")
            out = root / "out.har"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = sh.main([str(root / "in.har"), "--redact", str(root / "list.txt"),
                                "--output", str(out)])
            return code, out.exists()

    def test_needs_a_list(self):
        self.assertEqual(self.run_main("# nothing\n"), (2, False))

    def test_empty_capture_is_refused(self):
        self.assertEqual(self.run_main("Dlouhá 12\n", entries=[]), (2, False))

    def test_writes(self):
        self.assertEqual(self.run_main("Dlouhá 12\n"), (0, True))

    def test_leak_blocks_output(self):
        original = sh.Sanitizer.text
        sh.Sanitizer.text = lambda self, value: value
        try:
            self.assertEqual(self.run_main("Dlouhá 12\n"), (1, False))
        finally:
            sh.Sanitizer.text = original


if __name__ == "__main__":
    unittest.main()
