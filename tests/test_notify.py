"""Emails about requests: what goes out, through Resend or the log, and the signed answer links."""

import io
import json
import unittest
from unittest import mock

from whoknows.notify import Links, LogMailer, Resend, mailer_from_env, request_email


class LinkTests(unittest.TestCase):
    def test_a_link_names_its_request_and_owner_and_runs_out(self):
        links = Links(b"k" * 32)
        token = links.make("r_1", "u_maya", now=1000)
        self.assertEqual({k: v for k, v in links.read(token, now=2000).items() if k != "exp"}, {"r": "r_1", "u": "u_maya"})
        self.assertIsNone(links.read(token, now=1000 + 8 * 86400))
        self.assertIsNone(links.read(token.replace(".", ".x"), now=2000))
        self.assertIsNone(links.read("", now=2000))


class EmailTests(unittest.TestCase):
    LINKS = {"always": "https://w.test/a", "once": "https://w.test/o", "deny": "https://w.test/d"}

    def test_the_email_shows_the_words_and_the_three_choices_in_order(self):
        subject, text, html = request_email("Sam", "Shop", "who knows <retries>?", "notes/commits.md", "Retry & back off",
                                            self.LINKS)
        self.assertIn("Sam", subject)
        self.assertIn("your commit messages", text)
        self.assertLess(html.index("Always allow"), html.index("Allow once"))
        self.assertLess(html.index("Allow once"), html.index(">Deny<"))
        self.assertIn("&lt;retries&gt;", html)  # their words are escaped, never markup
        self.assertIn("your notes", request_email("Sam", "Shop", "q", "notes/mine.md", "x", self.LINKS)[1])

    def test_without_a_key_emails_go_to_the_log(self):
        self.assertIsInstance(mailer_from_env({}), LogMailer)
        self.assertIsInstance(mailer_from_env({"RESEND_API_KEY": "re_x"}), Resend)

    def test_resend_gets_the_key_in_a_header_and_failures_go_to_the_log(self):
        calls = []
        ok = Resend("re_secret", "WhoKnows <w@example.com>", fetch=lambda url, headers, data: calls.append((url, headers, data)) or 200)
        ok.send("maya@example.com", "Hi", "text", "<p>html</p>")
        url, headers, data = calls[0]
        self.assertEqual(headers["Authorization"], "Bearer re_secret")
        self.assertNotIn("re_secret", url + data.decode())
        self.assertEqual(json.loads(data)["to"], ["maya@example.com"])
        with mock.patch("sys.stderr", new_callable=io.StringIO) as log:
            Resend("re_secret", "w@example.com", fetch=lambda *a: 422).send("maya@example.com", "Hi", "t", "h")
        self.assertIn("422", log.getvalue())
        self.assertNotIn("re_secret", log.getvalue())
