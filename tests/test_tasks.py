import time
from threading import Event, get_ident
import unittest
from tasks import TaskRunner


class TaskRunnerTests(unittest.TestCase):
    def finish(self, runner):
        events = []
        deadline = time.monotonic() + 3
        while runner.busy and time.monotonic() < deadline:
            events.extend(runner.poll())
            time.sleep(0.005)
        self.assertFalse(runner.busy, "背景任務未完成")
        return events

    def test_failure_message_survives_worker_exit(self):
        runner = TaskRunner()

        def fail(report):
            raise ValueError("無法開啟輸入檔")

        runner.start(fail)
        events = self.finish(runner)
        self.assertEqual([(e.kind, e.message) for e in events],
                         [("error", "無法開啟輸入檔")])



    def test_close_waits_for_running_job_and_rejects_new_jobs(self):
        runner = TaskRunner()
        release = Event()

        def work(report):
            release.wait(3)
            return "已完成", "result.pdf"

        runner.start(work)
        try:
            runner.request_close()
            self.assertFalse(runner.ready_to_close)
            with self.assertRaises(RuntimeError):
                runner.start(work)
        finally:
            release.set()
            self.finish(runner)
        self.assertTrue(runner.ready_to_close)


    def test_can_retry_after_failure_and_report_progress_before_success(self):
        runner = TaskRunner()

        def fail(report):
            raise OSError("bad PDF")

        runner.start(fail)
        self.finish(runner)
        main_thread = get_ident()
        workers = []

        def succeed(report):
            workers.append(get_ident())
            report("第一頁", 50)
            report("第二頁", 100)
            return "已完成", "result.pdf"

        runner.start(succeed)
        events = self.finish(runner)
        self.assertEqual(
            [(e.kind, e.message, e.progress, e.output_path) for e in events],
            [("progress", "第一頁", 50, None),
             ("progress", "第二頁", 100, None),
             ("success", "已完成", 0, "result.pdf")])
        self.assertNotEqual(workers[0], main_thread)
        self.assertEqual(runner.poll(), [])

    def test_only_one_job_can_run_at_a_time(self):
        runner = TaskRunner()
        release = Event()

        def work(report):
            release.wait(3)
            return "已完成", None

        runner.start(work)
        try:
            with self.assertRaises(RuntimeError):
                runner.start(work)
        finally:
            release.set()
            self.finish(runner)

    def test_close_when_idle_is_immediate(self):
        runner = TaskRunner()
        runner.request_close()
        self.assertTrue(runner.ready_to_close)

    def test_close_after_failed_job_is_also_ready(self):
        runner = TaskRunner()

        def fail(report):
            raise ValueError("bad PDF")

        runner.start(fail)
        runner.request_close()
        self.assertEqual(self.finish(runner)[0].kind, "error")
        self.assertTrue(runner.ready_to_close)


if __name__ == "__main__":
    unittest.main()
