"""一键安装抠图依赖：进度解析与命令拼装（不联网、不真跑 pip）。"""

import sys
import unittest

from plastic_memory.services import deps


class ParseProgressTest(unittest.TestCase):
    def test_download_line_gives_a_fraction(self):
        pct, text = deps.parse_progress("   ━━━ 45.6/45.6 MB 3.2 MB/s eta 0:00:00", 5)
        self.assertGreaterEqual(pct, 70)
        self.assertIn("46/46 MB", text)

    def test_carriage_return_frames_take_the_last_one(self):
        line = "10.0/45.6 MB\r  40.0/45.6 MB\r  45.6/45.6 MB"
        pct, text = deps.parse_progress(line, 5)
        self.assertGreaterEqual(pct, 70)
        self.assertIn("46/46 MB", text)

    def test_half_downloaded_is_roughly_middle(self):
        pct, text = deps.parse_progress("22.8/45.6 MB", 5)
        self.assertTrue(35 <= pct <= 45, pct)
        self.assertIn("正在下载", text)

    def test_installing_stage_jumps_ahead(self):
        pct, text = deps.parse_progress(
            "Installing collected packages: rembg, onnxruntime, numpy", 70)
        self.assertGreaterEqual(pct, 78)
        self.assertIn("3 个组件", text)

    def test_success_reaches_full(self):
        pct, text = deps.parse_progress("Successfully installed rembg-2.0.86", 90)
        self.assertEqual(pct, 100)
        self.assertIn("完成", text)

    def test_progress_never_goes_backwards(self):
        pct, _text = deps.parse_progress("Collecting rembg", 60)
        self.assertGreaterEqual(pct, 60)

    def test_noise_lines_keep_the_percentage(self):
        pct, text = deps.parse_progress("  some unrelated output", 42)
        self.assertEqual((pct, text), (42, ""))

    def test_empty_line_is_a_noop(self):
        self.assertEqual(deps.parse_progress("   ", 42), (42, ""))


class CommandTest(unittest.TestCase):
    def test_installs_into_the_running_interpreter(self):
        cmd = deps.install_command()
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(cmd[1:4], ["-u", "-m", "pip"])
        self.assertIn("rembg[cpu]", cmd)
        self.assertNotIn("-i", cmd)

    def test_mirror_switches_the_index(self):
        cmd = deps.install_command(mirror=True)
        self.assertIn("-i", cmd)
        self.assertEqual(cmd[cmd.index("-i") + 1], deps.MIRROR)

    def test_unbuffered_flag_keeps_progress_streaming(self):
        # 没有 -u，pip 在管道里按块缓冲，进度条会一直卡在 2%
        self.assertIn("-u", deps.install_command())

    def test_interpreter_name_is_not_empty(self):
        self.assertTrue(deps.interpreter_name())


class AlreadyInstalledTest(unittest.TestCase):
    def test_starting_when_present_reports_success_without_a_process(self):
        original = deps.rembg_installed
        deps.rembg_installed = lambda: True
        try:
            installer = deps.DependencyInstaller()
            events = []
            installer.done.connect(lambda ok, msg: events.append((ok, msg)))
            installer.start()
        finally:
            deps.rembg_installed = original
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0][0])
        self.assertIn("已经装好", events[0][1])
        self.assertFalse(installer.running())


if __name__ == "__main__":
    unittest.main()
