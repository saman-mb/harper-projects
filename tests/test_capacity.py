"""A refusal before admission can be retried without changing the agreed route."""

import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import transport


class Capacity(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(patch("transport.http.client.HTTPConnection"))
        self.enterContext(patch("transport.threading.Timer"))
        self.sleep = self.enterContext(patch("transport.time.sleep"))
        self.route = Mock(host="host", port=54210, alias="alias", backend="engine")
        self.local = transport.Local(self.route, lambda: "test", probe=lambda: {})
        self.permit = Mock(side_effect=nullcontext)
        self.reply = (
            self.http.return_value.getresponse.return_value.__enter__.return_value
        )
        self.reply.status = 503
        self.reply.read.return_value = b'{"error":{"type":"pool_unavailable"}}'

    def call(self):
        self.local({}, 60, instruction="test", permit=self.permit)

    def test_capacity_rechecks_route_and_approval_then_stops(self):
        with self.assertRaises(transport.Blocked):
            self.call()
        self.assertEqual(7, self.permit.call_count)
        self.assertEqual(7, self.route.check.call_count)
        self.assertEqual(6, self.sleep.call_count)

    def test_pause_during_wait_denies_next_dispatch(self):
        self.permit.side_effect = [nullcontext(), transport.Blocked("paused")]
        with self.assertRaisesRegex(transport.Blocked, "paused"):
            self.call()
        self.assertEqual(1, self.http.return_value.request.call_count)

    def test_no_retry_for_unknown_error_or_unconfirmed_placement(self):
        self.reply.read.return_value = b'{"error":{"type":"unknown"}}'
        for status in [503, 200, 403]:
            self.reply.status = status
            with self.assertRaises(transport.Blocked):
                self.call()
        self.sleep.assert_not_called()
