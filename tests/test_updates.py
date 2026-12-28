"""Offline tests for update discovery, opt-out, and the approved installation path."""

import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linkedin-agent/scripts"))
import updates


class UpdateTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updates.installed_version(ROOT / "linkedin-agent"), (ROOT / "VERSION").read_text().strip())
        releases = [{"tag_name": "v1.2.7"}, {"tag_name": "v1.10.0", "prerelease": True},
                    {"tag_name": "v2.0.0", "draft": True}, {"tag_name": "latest"}]
        with patch.object(updates, "fetch", return_value=json.dumps(releases).encode()) as request:
            self.assertEqual(updates.check("1.2.7", True)["latest"], "1.10.0")
            self.assertEqual(updates.check("1.10.0", True)["status"], "current")
            self.assertEqual(updates.check("1.11.0", True)["status"], "current")
            self.assertEqual(updates.check("1.2.7", False)["status"], "disabled")
            self.assertEqual(request.call_count, 3)

    def test_offline(self):
        with patch.object(updates, "fetch", side_effect=TimeoutError):
            self.assertEqual(updates.check("1.1.0", True)["status"], "unavailable")

    def test_install_only_after_explicit_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skill = root / "linkedin-agent"
            shutil.copytree(ROOT / "linkedin-agent", skill, ignore=shutil.ignore_patterns("__pycache__"))
            data = root / "linkedin-agent-data"
            data.mkdir()
            memory = data / "profiles.json"
            memory.write_text('{"example":true}')
            before = memory.read_bytes()
            old = updates.installed_version(skill)
            version = "9.8.7"
            tag = "v" + version
            bundle = io.BytesIO()
            with ZipFile(bundle, "w") as archive:
                for file in (skill / "scripts").glob("*.py"):
                    if file.name != "setup.py":
                        archive.write(file, file.relative_to(skill))
                archive.writestr("SKILL.md", (skill / "SKILL.md").read_text().replace(old, version))
            payload = bundle.getvalue()
            asset = {"name": updates.BUNDLE, "digest": "sha256:" + hashlib.sha256(payload).hexdigest(),
                     "browser_download_url": f"{updates.WEB}/releases/download/{tag}/{updates.BUNDLE}"}
            release = {"tag_name": tag, "assets": [asset]}
            with patch.object(updates, "SKILL", skill), patch.object(updates, "fetch") as request:
                request.return_value = json.dumps([release]).encode()
                self.assertEqual(updates.check(old, True)["status"], "available")
                self.assertEqual(updates.installed_version(skill), old)
                self.assertEqual(memory.read_bytes(), before)
                request.side_effect = [json.dumps(release).encode(), payload + b"bad"]
                with self.assertRaises(ValueError):
                    updates.install(version, data)
                self.assertEqual(updates.installed_version(skill), old)
                request.side_effect = [json.dumps(release).encode(), payload]
                self.assertEqual(updates.install(version, data)["current"], version)
                self.assertEqual(updates.installed_version(skill), version)
                self.assertEqual(memory.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
