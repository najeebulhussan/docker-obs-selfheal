import unittest

from selfheal.status import format_report


def sample(name, value, **labels):
    return {"metric": {"__name__": name, **labels}, "value": [100, str(value)]}


class StatusTests(unittest.TestCase):
    def test_missing_scrape_is_not_healthy(self):
        data = [sample("up", 0, job="demo"), sample("demo_healthy", 1)]
        self.assertIn("no fresh health data", format_report(data))
        self.assertIn("demo DOWN", format_report(data))

    def test_report(self):
        data = [
            sample("up", 1, job="listener"), sample("up", 1, job="demo"),
            sample("demo_healthy", 0), sample("demo_process_start_time_seconds", 10),
            sample("demo_key_age_seconds", 12), sample("demo_archive_eligible_bytes", 33),
            sample("selfheal_active", 0),
            sample("ALERTS", 1, alertname="DemoUnhealthy", alertstate="pending"),
            sample("selfheal_decisions_total", 1, action="prune", result="applied"),
        ]
        result = format_report(data)
        for text in ("observe", "DEGRADED", "90s", "pending", "prune applied"):
            self.assertIn(text, result)
