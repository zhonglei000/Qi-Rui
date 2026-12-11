"""Restore a synthetic vault and sidecar state without using deployment paths."""

import base64
import io
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from ai import session
from server import api, store


class RestoreDrill(unittest.TestCase):
    def test_restore_export_state_config_and_rebuild_index(self):
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source, restored = base / "source", base / "restored"
            state, restored_state = base / "state", base / "restored-state"
            config, restored_config = base / "config", base / "restored-config"
            config.mkdir()
            config_file = config / "app.password"
            config_file.write_text("isolated-restore-fixture\n", encoding="utf-8")
            config_file.chmod(0o600)
            store.ensure_vault(source)
            png = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
                "/x8AAwMCAO+jFrkAAAAASUVORK5CYII=")
            with patch.dict(os.environ, {"KB_STATE_DIR": str(state),
                                         "KB_INDEX_PATH": str(base / "source-index.db")}):
                self.assertEqual(api.create_folder(source, {"path": "演练目录"})[0], 200)
                status, asset = api.upload(source, png, "image/png")
                self.assertEqual(status, 201)
                status, note = api.create_entry(source, {
                    "type": "runbook", "title": "isolatedrestore nginx",
                    "body": "恢复演练\n![附件](/a/" + asset["path"] + ")",
                })
                self.assertEqual(status, 201)
                entry_id = note["id"]
                rev = api.get_entry(source, entry_id)[1]["revision"]
                code, verified = api.verify_entry(source, entry_id, {
                    "revision": rev, "env": "lab", "version": "1.0", "evidence": ["隔离环境验证"],
                })
                self.assertEqual(code, 200)
                sid = session.append(source, None, {"q": "恢复演练", "answer": "仅使用模拟数据"})
                code, archive = api.export_archive(source)
                self.assertEqual(code, 200)

            # The app export covers notes and attachments. The isolated drill copies
            # state and config from separate backups, then restores to fresh paths.
            shutil.copytree(state, base / "backup-state")
            shutil.copytree(config, base / "backup-config")
            shutil.copytree(base / "backup-state", restored_state)
            shutil.copytree(base / "backup-config", restored_config)
            with zipfile.ZipFile(io.BytesIO(archive["data"])) as exported:
                self.assertFalse(any("_derived/" in name or "ai-sessions/" in name
                                     for name in exported.namelist()))
                exported.extractall(restored)
            store.ensure_vault(restored)
            new_index = base / "restored-index.db"
            self.assertFalse(new_index.exists())
            with patch.dict(os.environ, {"KB_STATE_DIR": str(restored_state),
                                         "KB_INDEX_PATH": str(new_index)}):
                rebuilt = api.reindex_entries(restored)
                self.assertEqual(rebuilt[0], 200, rebuilt)
                self.assertTrue(new_index.is_file())
                search = api.search_entries(restored, {"q": "isolatedrestore"})
                self.assertEqual([row["id"] for row in search[1]["results"]], [entry_id])
                restored_entry = api.get_entry(restored, entry_id)[1]
                self.assertEqual(restored_entry["body"], verified["runbook"]["body"])
                self.assertEqual(restored_entry["reviews"][0]["evidence"], "隔离环境验证")
                resolved = api.resolve_asset(restored, "/a/" + asset["path"])
                self.assertEqual(resolved[0], 200)
                self.assertEqual(Path(resolved[1]["path"]).read_bytes(), png)
                self.assertEqual(session.load(restored, sid)["turns"][0]["q"], "恢复演练")
                self.assertIn("演练目录", [row["path"] for row in api.folders(restored)[1]["folders"]])
            self.assertEqual((restored_config / "app.password").read_bytes(), config_file.read_bytes())
            self.assertEqual((restored_config / "app.password").stat().st_mode & 0o777, 0o600)
        print("Restore drill: %.3fs, index rebuild reported %sms" % (
            time.monotonic() - start, rebuilt[1]["ms"]))
