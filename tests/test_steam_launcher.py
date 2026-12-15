"""Exercise the image Steam launcher without starting a client."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SteamLauncherTests(unittest.TestCase):
    def test_va_search_order_and_overrides(self):
        install = (ROOT / "system/kinoite/install-packages.sh").read_text()
        wrapper = install.split("cat > /usr/bin/steam <<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            bootstrap = Path(tmp) / "bin_steam.sh"
            bootstrap.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "print(json.dumps([os.environ['LIBVA_DRIVERS_PATH'], sys.argv[1:]]))\n"
                "sys.exit(42)\n"
            )
            bootstrap.chmod(0o755)
            launcher = Path(tmp) / "steam"
            launcher.write_text(wrapper.replace("/usr/lib/steam/bin_steam.sh", str(bootstrap)))
            args = ["-silent", "steam://open/games", "two words", "*"]
            default = ":".join(
                f"/usr/{lib}/{directory}"
                for directory in ("dri-nonfree", "dri-freeworld", "dri")
                for lib in ("lib64", "lib")
            )
            for override in (None, "", "/custom/va"):
                with self.subTest(override=override):
                    env = {"PATH": os.environ["PATH"]}
                    if override is not None:
                        env["LIBVA_DRIVERS_PATH"] = override
                    result = subprocess.run(["sh", launcher, *args], env=env,
                                            text=True, capture_output=True)
                    self.assertEqual(result.returncode, 42, result.stderr)
                    self.assertEqual(json.loads(result.stdout),
                                     [default if override is None else override, args])
