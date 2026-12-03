import os
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_editor import cuda_setup
from manga_editor.runtime_paths import runtime_layout


class PortableRuntimeTests(unittest.TestCase):
    def test_home_override_moves_models_and_fonts_out_of_the_app_folder(self):
        with patch.dict(os.environ, {"MANGA_EDITOR_HOME": r"C:\Users\x\AppData\Local\MangaEditor"}):
            layout = runtime_layout()
        self.assertEqual(Path(layout["project_root"]), Path(r"C:\Users\x\AppData\Local\MangaEditor"))
        self.assertEqual(
            Path(layout["models_dir"]), Path(r"C:\Users\x\AppData\Local\MangaEditor\resources\models"),
        )

    def test_release_flag_never_swaps_the_installed_pytorch_at_startup(self):
        with patch.dict(os.environ, {"MANGA_SKIP_CUDA_SETUP": "1"}), patch.object(
            cuda_setup.CudaSetupManager, "install_pytorch",
        ) as install, patch.object(cuda_setup.CudaSetupManager, "detect_cuda_version", return_value="12.1"):
            self.assertIsInstance(cuda_setup.setup_cuda_on_startup(), bool)
        install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
