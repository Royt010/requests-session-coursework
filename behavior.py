"""Run the same Session contract checks against one installed Requests release."""

import argparse
import json
import os
import platform
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

import requests


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/set-cookie":
            status, headers, body = 200, {"Set-Cookie": "course=session; Path=/"}, "set"
        elif self.path == "/echo-cookie":
            status, headers, body = 200, {}, self.headers.get("Cookie", "")
        elif self.path == "/redirect":
            status, headers, body = 302, {"Location": "/target"}, ""
        elif self.path == "/target":
            status, headers, body = 200, {}, "target"
        else:
            status, headers, body = 404, {}, ""
        content = body.encode("ascii")
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format, *args):
        pass


class SessionBehaviorTests(unittest.TestCase):
    observations = {}
    expected_verify = None

    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), DemoHandler)
        cls.addClassCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        cls.addClassCleanup(worker.join, 3)
        cls.addClassCleanup(server.shutdown)
        cls.base_url = f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        self.session = requests.Session()
        self.addCleanup(self.session.close)
        self.session.trust_env = False

    def get(self, path, **options):
        return self.session.get(self.base_url + path, timeout=3, **options)

    def test_cookie_is_kept_in_the_same_session(self):
        first_response = self.get("/set-cookie")
        same_session = self.get("/echo-cookie")
        with requests.Session() as separate_session:
            separate_session.trust_env = False
            other_session = separate_session.get(self.base_url + "/echo-cookie", timeout=3)
        actual = {
            "set_status": first_response.status_code,
            "same_status": same_session.status_code,
            "other_status": other_session.status_code,
            "same_session": same_session.text,
            "new_session": other_session.text,
        }
        self.observations["cookie"] = actual
        self.assertEqual(
            actual, {"set_status": 200, "same_status": 200, "other_status": 200,
                     "same_session": "course=session", "new_session": ""},
        )

    def test_redirect_can_be_disabled(self):
        direct = self.get("/redirect", allow_redirects=False)
        followed = self.get("/redirect")
        actual = {
            "disabled_status": direct.status_code,
            "disabled_location": direct.headers.get("Location"),
            "disabled_history": [response.status_code for response in direct.history],
            "default_status": followed.status_code,
            "default_history": [response.status_code for response in followed.history],
            "default_body": followed.text,
        }
        self.observations["redirect"] = actual
        self.assertEqual(actual, {
            "disabled_status": 302, "disabled_location": "/target", "disabled_history": [],
            "default_status": 200, "default_history": [302], "default_body": "target",
        })

    def test_explicit_ca_setting_on_empty_environment(self):
        self.session.trust_env = True
        self.session.verify = "/course-fixtures/session-ca.pem"
        # Settings are inspected before transport, so no certificate file is opened.
        with patch.dict(os.environ, {}, clear=True), patch(
            "requests.sessions.get_environ_proxies", return_value={}
        ):
            settings = self.session.merge_environment_settings(
                self.base_url, proxies={}, stream=None, verify=True, cert=None
            )
            with_bundle = {"REQUESTS_CA_BUNDLE": "/course-fixtures/env-ca.pem"}
            with patch.dict(os.environ, with_bundle):
                bundled = self.session.merge_environment_settings(
                    self.base_url, proxies={}, stream=None, verify=True, cert=None
                )
        actual = {"empty_environment": settings["verify"],
                  "with_bundle": bundled["verify"]}
        self.observations["ca_setting"] = actual
        self.assertEqual(actual, {
            "empty_environment": self.expected_verify,
            "with_bundle": "/course-fixtures/env-ca.pem",
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-version", choices=("2.25.1", "2.32.5"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.expect_version != requests.__version__:
        parser.error(f"expected Requests {args.expect_version}, found {requests.__version__}")

    SessionBehaviorTests.expected_verify = (
        "/course-fixtures/session-ca.pem" if args.expect_version == "2.25.1" else True
    )
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SessionBehaviorTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    record = {
        "requests": requests.__version__,
        "python": platform.python_version(),
        "dependencies": {
            name: version(name) for name in (
                "urllib3", "certifi", "idna",
                "chardet" if args.expect_version == "2.25.1" else "charset-normalizer",
            )
        },
        "tests_run": result.testsRun,
        "successful": result.wasSuccessful(),
        "observations": SessionBehaviorTests.observations,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
