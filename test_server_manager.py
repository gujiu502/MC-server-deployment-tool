import io
import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton

import run
import server_tasks as tasks


class MockResponse:
    def __init__(self, payload):
        self.headers = {"Content-Length": str(len(payload))}
        self.payload = payload

    def raise_for_status(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def iter_content(self, chunk_size):
        yield self.payload


class ApplicationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(run.STYLE)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        before = Path.cwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.base)
        self.window = run.ServerWindow()
        self.window.show()
        self.addCleanup(self.window.close)
        self.app.processEvents()

    def wait_for(self, expected):
        for _ in range(200):
            if expected():
                return
            QTest.qWait(25)
        self.fail("Timed out while waiting for the UI state")

    def test_deploy_consent_and_chooser_with_synthetic_jar(self):
        w = self.window
        self.assertFalse(w.deploy_button.isEnabled())
        self.assertTrue(all(not b.icon().isNull() for b in w.findChildren(QPushButton)))
        folder = self.base / "server"
        folder.mkdir()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
            chooser = next(b for b in w.tabs.widget(0).findChildren(QPushButton) if b.text() == "选择目录")
            QTest.mouseClick(chooser, Qt.MouseButton.LeftButton)
        self.assertEqual(w.install.text(), str(folder))
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("fixture", "Synthetic JAR container")
        w.deploy_type.setCurrentIndex(w.deploy_type.findData("fabric"))
        QTest.mouseClick(w.eula, Qt.MouseButton.LeftButton)
        with patch.object(tasks, "download_url", return_value="https://example.invalid/mock"), \
             patch.object(tasks.requests, "get", return_value=MockResponse(stream.getvalue())):
            QTest.mouseClick(w.deploy_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: w.deploy_work is None)
        self.assertEqual(w.deploy_status.text(), "部署完成")
        self.assertTrue(zipfile.is_zipfile(folder / "fabric-server-launch.jar"))
        self.assertEqual((folder / "eula.txt").read_text(), "eula=true\n")
        self.assertEqual(w.launch.text(), str(folder))

    def test_reject_existing_directory_contents(self):
        w = self.window
        (self.base / "world.txt").write_text("fixture")
        w.eula.setChecked(True)
        with patch.object(w, "alert") as alert, patch.object(tasks, "download_url") as request:
            QTest.mouseClick(w.deploy_button, Qt.MouseButton.LeftButton)
        alert.assert_called_once()
        request.assert_not_called()
        self.assertEqual((self.base / "world.txt").read_text(), "fixture")

    def test_invalid_jar_does_not_publish(self):
        with patch.object(tasks, "download_url", return_value="https://example.invalid/mock"), \
             patch.object(tasks.requests, "get", return_value=MockResponse(b"not a jar")):
            with self.assertRaisesRegex(ValueError, "JAR"):
                tasks.deploy("1.21.4", "fabric", self.base, lambda x: None, lambda x: None, True)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_native_launch_and_stop_use_fake_process(self):
        w = self.window
        w.tabs.setCurrentIndex(1)
        self.assertFalse(w.stop_button.isEnabled())
        with patch.object(tasks, "launch_command", return_value=[
            sys.executable, "-u", "-c", "print('Fixture running'); assert input() == 'stop'; print('Fixture stopped')"
        ]):
            QTest.mouseClick(w.start_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: "Fixture running" in w.launch_log.toPlainText())
            self.assertFalse(w.start_button.isEnabled())
            QTest.mouseClick(w.stop_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: w.server is None)
        self.assertIn("Fixture stopped", w.launch_log.toPlainText())
        self.assertTrue(w.start_button.isEnabled())

    def test_quarantine_preserves_conflicts_and_decline_preserves_source(self):
        current = self.base / "mods"
        current.mkdir()
        duplicate = current / "OptiFine-a.jar"
        duplicate.write_text("new")
        unique = current / "OptiFine-b.jar"
        unique.write_text("move")
        target = self.base / "incompatible_mods"
        target.mkdir()
        (target / duplicate.name).write_text("old")
        w = self.window
        w.tabs.setCurrentIndex(2)
        with patch.object(QMessageBox, "exec", return_value=0):
            QTest.mouseClick(w.scan_button, Qt.MouseButton.LeftButton)
        self.assertTrue(duplicate.is_file() and unique.is_file())
        moved, conflicts = tasks.quarantine(self.base, tasks.inspect_optifine(self.base))
        self.assertEqual(moved, [unique.name])
        self.assertEqual(conflicts, [duplicate.name])
        self.assertEqual((target / duplicate.name).read_text(), "old")
        self.assertEqual(duplicate.read_text(), "new")
        self.assertFalse(unique.exists())

    def test_refresh_updates_cached_versions(self):
        w = self.window
        with patch.object(tasks, "get_versions", return_value=["1.99.0"]):
            QTest.mouseClick(w.refresh_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: w.version_work is None)
        self.assertEqual(w.deploy_status.text(), "版本列表已更新")
        self.assertIn("1.99.0", run.CACHE.read_text())
