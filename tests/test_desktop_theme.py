
"""GUI-1: PySide6 theme persistence tests."""

import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from desktop.main import MainWindow


class DesktopThemeTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # A single QApplication is shared by the tests.
        cls.qt_app = QApplication.instance()

        if cls.qt_app is None:
            cls.qt_app = QApplication([])

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)

        self.settings_path = (
            self.root / "desktop-theme.ini"
        )

        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.preferences.sync()
            window.close()
            window.deleteLater()

        self.qt_app.processEvents()
        self.temp.cleanup()

    def make_window(self):
        """Create a window with isolated test settings."""

        settings = QSettings(
            str(self.settings_path),
            QSettings.Format.IniFormat,
        )

        # Replace only the desktop module's QSettings.
        with patch(
            "desktop.main.QSettings",
            return_value=settings,
        ):
            window = MainWindow(
                self.root / "library"
            )

        self.windows.append(window)

        return window

    def test_default_theme_is_light(self):
        window = self.make_window()

        self.assertEqual(
            window.theme_mode,
            "light",
        )

        self.assertEqual(
            window.theme_selector.count(),
            2,
        )

        self.assertEqual(
            window.theme_selector.currentData(),
            "light",
        )

        self.assertIn(
            "#f5f7f5",
            window.styleSheet(),
        )

    def test_theme_persists_after_restart(self):
        first = self.make_window()

        # Change Light -> Dark.
        first.theme_selector.setCurrentIndex(1)

        self.assertEqual(
            first.theme_mode,
            "dark",
        )

        self.assertIn(
            "#151c19",
            first.styleSheet(),
        )

        first.preferences.sync()
        first.close()

        # Simulate another application launch.
        second = self.make_window()

        self.assertEqual(
            second.theme_mode,
            "dark",
        )

        self.assertEqual(
            second.theme_selector.currentData(),
            "dark",
        )

        # Change Dark -> Light.
        second.theme_selector.setCurrentIndex(0)

        self.assertEqual(
            second.theme_mode,
            "light",
        )

        second.preferences.sync()
        second.close()

        # Confirm Light is also persisted.
        third = self.make_window()

        self.assertEqual(
            third.theme_mode,
            "light",
        )

        self.assertEqual(
            third.theme_selector.currentData(),
            "light",
        )

    def test_legacy_system_theme_uses_light(self):
        # Simulate a preference saved by the old GUI.
        settings = QSettings(
            str(self.settings_path),
            QSettings.Format.IniFormat,
        )

        settings.setValue("theme", "system")
        settings.sync()

        window = self.make_window()

        # The removed mode must not appear in the UI.
        self.assertEqual(
            window.theme_selector.count(),
            2,
        )

        self.assertEqual(
            window.theme_mode,
            "light",
        )

        self.assertEqual(
            window.theme_selector.currentData(),
            "light",
        )


if __name__ == "__main__":
    unittest.main()
