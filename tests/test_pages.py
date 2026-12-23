"""The queue, history and settings pages: that their buttons and forms do
what they say."""

import unittest
from unittest.mock import patch

from tests.support import Harness
from ytdlparr import jobs

ACCOUNT = {"username": "me", "new-password": "p", "confirm-password": "p"}
FORM = {
    "max_concurrent": "3", "rate_limit": "5m", "retries": "2", "retry_backoff": "0",
    "min_free_incomplete": "20G", "min_free_complete": "50G", "on_low_space": "pause",
    "keep_jobs": "10",
    "move-0-day": ["mon", "tue"], "move-0-from": "22:00", "move-0-to": "06:00",
    # The second row was removed.
    "move-2-day": ["sat"], "move-2-from": "11:00", "move-2-to": "00:00",
}


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.harness = Harness()
        self.addCleanup(self.harness.close)
        self.client = self.harness.client
        self.client.post("/register", data=ACCOUNT)
        # No thread may take the jobs.
        patcher = patch.object(self.harness.worker, "start_thread")
        self.start_thread = patcher.start()
        self.addCleanup(patcher.stop)

    def job(self, **changes):
        job_id = self.harness.addfile()["nzo_ids"][0]

        return self.harness.store.update(job_id, **changes)

    def test_retry_queues_the_job_again_under_a_new_id(self):
        failed = self.job(state=jobs.FAILED, finished=1, attempts=5, dismissed=True)
        self.assertIn(failed.name, self.client.get("/history").text)
        self.client.post(f"/history/{failed.id}/retry")
        [queued] = self.harness.store.active()

        self.assertNotEqual(queued.id, failed.id)
        self.assertEqual((queued.spec, queued.attempts), (failed.spec, 0))

    def test_cancel_removes_a_waiting_job_and_leaves_one_being_moved(self):
        waiting, moving = self.job(), self.job(state=jobs.MOVING)

        for job in (waiting, moving):
            self.client.post(f"/queue/{job.id}/cancel")

        self.assertEqual(self.harness.store.active(), [moving])

    def test_every_state_can_be_shown(self):
        for state in jobs.ACTIVE:
            self.job(state=state, bytes_done=5, bytes_total=10, attempts=1)

        self.assertEqual(self.client.get("/queue").status_code, 200)

    def test_settings_are_used_at_once(self):
        self.client.post("/settings", data=FORM)
        config = self.harness.config

        self.assertEqual(config["limits"]["rate_limit"], "5M")
        self.assertFalse(config["limits"]["pause_downloads_during_postprocess"])
        self.assertEqual(config["schedule"]["download"], [])
        self.assertEqual(config["schedule"]["move"], [
            {"days": ["mon", "tue"], "from": "22:00", "to": "06:00"},
            {"days": ["sat"], "from": "11:00", "to": "24:00"},
        ])
        self.assertEqual(self.start_thread.call_count, 3)

    def test_a_mistake_saves_nothing(self):
        for mistake in (
            {"retries": "0"}, {"rate_limit": "fast"}, {"move-0-day": []},
            {"move-0-to": "22:00"}, {"move-0-from": ""},
        ):
            with self.subTest(mistake=mistake):
                page = self.client.post("/settings", data={**FORM, **mistake})

                self.assertIn('role="alert"', page.text)
                self.assertFalse("settings" in self.harness.settings.stored
                                 and self.harness.settings.stored["settings"])


if __name__ == "__main__":
    unittest.main()
