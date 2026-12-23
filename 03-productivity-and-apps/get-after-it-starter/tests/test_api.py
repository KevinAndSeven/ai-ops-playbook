from __future__ import annotations

import unittest

import app


class HeaderRuleTests(unittest.TestCase):
    def test_write_header_and_content_type_are_required(self) -> None:
        origins = {"http://127.0.0.1:8787"}
        self.assertFalse(app.write_request_allowed({"Content-Type": "application/json"}, origins))
        self.assertFalse(app.write_request_allowed({"X-GAIL": "1"}, origins))
        self.assertFalse(
            app.write_request_allowed(
                {
                    "X-GAIL": "1",
                    "Content-Type": "application/json",
                    "Origin": "http://example.com",
                },
                origins,
            )
        )
        self.assertTrue(
            app.write_request_allowed(
                {"X-GAIL": "1", "Content-Type": "application/json; charset=utf-8"},
                origins,
            )
        )

    def test_cross_site_fetch_metadata_is_rejected(self) -> None:
        headers = {
            "X-GAIL": "1",
            "Content-Type": "application/json",
            "Sec-Fetch-Site": "cross-site",
        }
        self.assertFalse(app.write_request_allowed(headers))

    def test_nonlocal_configured_host_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            app._verify_host({"host": "0.0.0.0"})


if __name__ == "__main__":
    unittest.main()
