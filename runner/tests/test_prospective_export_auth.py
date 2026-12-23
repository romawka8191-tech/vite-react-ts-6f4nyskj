import importlib.util
import io
import json
import pathlib
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("qba_prospective_export", ROOT / "export_prospective_forecasts.py")
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class ProspectiveExportAuthTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict("os.environ", {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_oidc_token_is_requested_for_qba_audience(self):
        import os
        os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] = "https://actions.example/token?api-version=2.0"
        os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"] = "one-time-request-credential"
        response = io.BytesIO(json.dumps({"value": "short-lived-jwt"}).encode())
        captured = {}

        def fake_urlopen(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return response

        with mock.patch.object(MOD, "urlopen", side_effect=fake_urlopen):
            token = MOD.github_actions_oidc_token(timeout=7)

        self.assertEqual(token, "short-lived-jwt")
        request = captured["request"]
        self.assertEqual(request.get_header("Authorization"), "Bearer one-time-request-credential")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["audience"], ["qba-forecast-export"])
        self.assertEqual(captured["timeout"], 7)

    def test_oidc_is_preferred_and_legacy_secret_is_fallback(self):
        import os
        os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] = "https://actions.example/token"
        os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"] = "request-token"
        os.environ["QBA_FORECAST_EXPORT_TOKEN"] = "legacy-secret"
        with mock.patch.object(MOD, "github_actions_oidc_token", return_value="short-lived-jwt"):
            self.assertEqual(MOD.authorization_tokens(10), ["short-lived-jwt", "legacy-secret"])

    def test_legacy_secret_works_when_oidc_is_unavailable(self):
        import os
        os.environ["QBA_FORECAST_EXPORT_TOKEN"] = "legacy-secret"
        self.assertEqual(MOD.authorization_tokens(10), ["legacy-secret"])

    def test_unauthorized_oidc_falls_back_to_legacy_secret(self):
        import os
        os.environ["QBA_FORECAST_EXPORT_TOKEN"] = "legacy-secret"
        payload = {
            "ok": True, "schemaVersion": 1, "kind": "forecasts",
            "records": [], "hasMore": False, "cursor": None,
        }

        def tokens(_timeout):
            return ["short-lived-jwt", "legacy-secret"]

        def fake_urlopen(request, timeout):
            authorization = request.get_header("Authorization")
            if authorization == "Bearer short-lived-jwt":
                raise HTTPError(request.full_url, 401, "Unauthorized", {}, None)
            self.assertEqual(authorization, "Bearer legacy-secret")
            return io.BytesIO(json.dumps(payload).encode())

        with mock.patch.object(MOD, "authorization_tokens", side_effect=tokens), mock.patch.object(
            MOD, "urlopen", side_effect=fake_urlopen
        ):
            result = MOD.fetch_page("https://example.test/api/agents", "forecasts", None, 20, 5)

        self.assertEqual(result["kind"], "forecasts")
        self.assertEqual(result["records"], [])

    def test_missing_credentials_fail_closed(self):
        with self.assertRaises(RuntimeError):
            MOD.authorization_tokens(5)


if __name__ == "__main__":
    unittest.main()
