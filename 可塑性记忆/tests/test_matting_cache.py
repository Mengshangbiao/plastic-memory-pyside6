"""Optional matting cache setup must not prevent the standalone player starting."""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

from plastic_memory.services.matting import _prepare_numba_cache


class MattingCacheTests(unittest.TestCase):
    def test_local_cache_does_not_probe_an_unavailable_temp_directory(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "D:/user-cache"}, clear=True), \
                patch.object(Path, "mkdir"), \
                patch("plastic_memory.services.matting.tempfile.gettempdir",
                      side_effect=FileNotFoundError("No usable temporary directory")) as temp:
            _prepare_numba_cache()
            temp.assert_not_called()
            self.assertEqual(Path(os.environ["NUMBA_CACHE_DIR"]),
                             Path("D:/user-cache/PlasticMemory/cache/numba"))

    def test_unavailable_cache_and_temp_directory_do_not_block_startup(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "D:/user-cache"}, clear=True), \
                patch.object(Path, "mkdir", side_effect=PermissionError("read only")), \
                patch("plastic_memory.services.matting.tempfile.gettempdir",
                      side_effect=FileNotFoundError("No usable temporary directory")):
            _prepare_numba_cache()
            self.assertNotIn("NUMBA_CACHE_DIR", os.environ)

    def test_temp_fallback_still_sets_up_cache_when_local_cache_is_read_only(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "D:/user-cache"}, clear=True), \
                patch.object(Path, "mkdir", side_effect=[PermissionError("read only"), None]), \
                patch("plastic_memory.services.matting.tempfile.gettempdir", return_value="D:/temp"):
            _prepare_numba_cache()
            self.assertEqual(Path(os.environ["NUMBA_CACHE_DIR"]),
                             Path("D:/temp/PlasticMemory/cache/numba"))
