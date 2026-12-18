from __future__ import annotations

import os
import unittest
from datetime import date, datetime
from unittest.mock import patch

from src.clients.band_browser import BrowserAutomationClient
from src.config import get_config_warnings, load_config


class TestCollectUntilConfig(unittest.TestCase):
    def _minimal_env(self) -> dict[str, str]:
        return {
            "BAND_ID": "1",
            "START_DATE": "2026-01-01",
            "END_DATE": "2026-01-31",
        }

    @patch("src.config.load_dotenv", lambda *a, **k: None)
    def test_load_config_collect_until_range(self) -> None:
        env = {
            **self._minimal_env(),
            "COLLECT_UNTIL_RANGE": "true",
            "FEED_COLLECT_MAX_URLS": "12000",
            "AUTO_LIMITS": "false",
        }
        with patch.dict(os.environ, {}, clear=True):
            c = load_config(overrides=env)
        self.assertTrue(c.collect_until_range)
        self.assertEqual(c.feed_collect_max_urls, 12000)
        self.assertEqual(c.feed_collect_max_rounds, 500)
        self.assertEqual(c.feed_collect_time_budget_seconds, 3600.0)

    @patch("src.config.load_dotenv", lambda *a, **k: None)
    def test_get_config_warnings_low_cap(self) -> None:
        env = {
            **self._minimal_env(),
            "COLLECT_UNTIL_RANGE": "true",
            "FEED_COLLECT_MAX_URLS": "100",
            "AUTO_LIMITS": "false",
        }
        with patch.dict(os.environ, {}, clear=True):
            c = load_config(overrides=env)
        w = get_config_warnings(c)
        self.assertTrue(any("FEED_COLLECT_MAX_URLS" in x for x in w))

    def test_created_before_range_start(self) -> None:
        client = BrowserAutomationClient(
            email="",
            password="",
            login_url="https://auth.band.us",
            base_url="https://band.us",
            collect_until_range=True,
            range_start_date=date(2026, 4, 1),
            timezone_str="Asia/Seoul",
        )
        self.assertTrue(client._created_before_range_start(datetime(2026, 3, 31, 12, 0, 0)))
        self.assertFalse(client._created_before_range_start(datetime(2026, 4, 1, 0, 0, 0)))
        self.assertFalse(client._created_before_range_start(datetime(2026, 4, 15, 10, 0, 0)))

    def test_parse_absolute_datetime_or_none(self) -> None:
        client = BrowserAutomationClient(
            email="",
            password="",
            login_url="https://auth.band.us",
            base_url="https://band.us",
        )
        self.assertIsNone(client._parse_absolute_datetime_or_none("3분 전"))
        self.assertIsNotNone(client._parse_absolute_datetime_or_none("2026-04-01T10:00:00"))
        korean = "2026년 3월 31일 오전 9:00"
        dt = client._parse_absolute_datetime_or_none(korean)
        self.assertIsNotNone(dt)
        assert dt is not None
        self.assertEqual(dt.month, 3)
        self.assertEqual(dt.day, 31)


if __name__ == "__main__":
    unittest.main()
