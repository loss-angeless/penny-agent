import io
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from penny.__main__ import main


ROOT = Path(__file__).resolve().parents[1]


class EntrypointTests(unittest.TestCase):
    def test_simulation_dispatch(self):
        path = str(ROOT / "config/simulation_profile_A.yml")
        with patch("simulation.runtime.runner.run") as run, patch("dotenv.load_dotenv") as load_dotenv, patch.dict("os.environ", {}, clear=True):
            self.assertEqual(main(["--config", path]), 0)
            run.assert_called_once_with(path)
            load_dotenv.assert_not_called()

    def test_normal_dispatch_without_starting_telegram(self):
        path = str(ROOT / "config/normal.yml")
        fake = types.ModuleType("penny.telegram_bot.bot")
        calls = []
        fake.run = calls.append
        with patch.dict(sys.modules, {"penny.telegram_bot.bot": fake}):
            self.assertEqual(main(["--config", path]), 0)
        self.assertEqual(calls, [path])

    def test_invalid_configuration(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as missing:
                main([])
            self.assertNotEqual(missing.exception.code, 0)
            self.assertEqual(main(["--config", "not-a-config.yml"]), 1)
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "bad.yml"
                path.write_text("mode: wrong\n", encoding="utf-8")
                self.assertEqual(main(["--config", str(path)]), 1)
                path.write_text("mode: [\n", encoding="utf-8")
                self.assertEqual(main(["--config", str(path)]), 1)


if __name__ == "__main__":
    unittest.main()
