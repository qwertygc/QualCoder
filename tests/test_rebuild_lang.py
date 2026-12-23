import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import polib
from lxml import etree

import rebuild_lang


class TestQtTranslationUpdate(TestCase):
    """Regression tests for Qt translation source extraction."""

    def test_pylupdate_uses_qt_designer_sources(self):
        with TemporaryDirectory() as temp_dir:
            ui_dir = Path(temp_dir)
            (ui_dir / "ui_second.ui").touch()
            (ui_dir / "ui_first.ui").touch()
            (ui_dir / "ui_generated.py").touch()

            with (
                patch.object(rebuild_lang, "GUI_UI_DIR", str(ui_dir)),
                patch.object(rebuild_lang, "run_subprocess", return_value=True) as run,
            ):
                result = rebuild_lang.run_pylupdate6(["de.ts"])

            self.assertTrue(result)
            run.assert_called_once_with(
                [
                    "pylupdate6",
                    "--ts",
                    "de.ts",
                    "ui_first.ui",
                    "ui_second.ui",
                ],
                cwd=str(ui_dir),
            )

    def test_delete_obsolete_ts_removes_inactive_messages(self):
        with TemporaryDirectory() as temp_dir:
            ts_path = Path(temp_dir) / "de.ts"
            ts_path.write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1">
  <context>
    <name>MainWindow</name>
    <message><source>Active</source><translation>Aktiv</translation></message>
    <message><source>Pending</source><translation type="unfinished" /></message>
    <message><source>Old</source><translation type="obsolete">Alt</translation></message>
    <message><source>Gone</source><translation type="vanished">Weg</translation></message>
  </context>
</TS>
""",
                encoding="utf-8",
            )

            rebuild_lang.delete_obsolete_ts(str(ts_path))

            tree = etree.parse(str(ts_path))
            sources = tree.xpath("//message/source/text()")
            self.assertEqual(["Active", "Pending"], sources)

    def test_analyze_po_counts_translated_fuzzy_and_untranslated(self):
        with TemporaryDirectory() as temp_dir:
            po_path = Path(temp_dir) / "sample.po"
            po_path.write_text(
                'msgid ""\n'
                'msgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Hello"\n'
                'msgstr "你好"\n\n'
                '#, fuzzy\n'
                'msgid "World"\n'
                'msgstr "旧译"\n\n'
                'msgid "Untranslated"\n'
                'msgstr ""\n',
                encoding="utf-8",
            )

            stats = rebuild_lang.analyze_translation_file(str(po_path), "po")
            self.assertIsNone(stats["error"])
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["translated"], 1)
            self.assertEqual(stats["partial"], 1)
            self.assertEqual(stats["untranslated"], 1)

    def test_extract_pot_uses_portable_xgettext_and_n_keyword(self):
        with TemporaryDirectory() as temp_dir:
            src_dir = Path(temp_dir) / "src"
            src_dir.mkdir()
            py_file = src_dir / "sample.py"
            py_file.write_text('x = _("Hello")\ny = N_("native")\n', encoding="utf-8")
            pot_file = Path(temp_dir) / "out.pot"

            with (
                patch.object(rebuild_lang, "find_executable", return_value="/usr/bin/xgettext"),
                patch.object(rebuild_lang, "run_subprocess", return_value=True) as run,
            ):
                rebuild_lang.extract_pot_file(str(src_dir), str(pot_file))

            run.assert_called_once_with(
                [
                    "/usr/bin/xgettext",
                    "--language=Python",
                    "--keyword=_",
                    "--keyword=N_",
                    "--output",
                    str(pot_file),
                    str(py_file),
                ]
            )


class TestLanguageFiltering(TestCase):
    def test_filter_languages_known_unknown_and_none(self):
        self.assertEqual(rebuild_lang.filter_languages("fr", ["fr", "de"]), ["fr"])
        self.assertEqual(rebuild_lang.filter_languages("xx", ["fr", "de"]), [])
        self.assertEqual(rebuild_lang.filter_languages(None, ["fr", "de"]), ["fr", "de"])

    def test_main_rejects_lang_followed_by_option(self):
        with patch.object(sys, "argv", ["rebuild_lang.py", "--lang", "--update"]):
            with self.assertRaises(SystemExit) as ctx:
                rebuild_lang.main()
            self.assertEqual(ctx.exception.code, 2)

    def test_main_rejects_unknown_option(self):
        with patch.object(sys, "argv", ["rebuild_lang.py", "--updte"]):
            with self.assertRaises(SystemExit) as ctx:
                rebuild_lang.main()
            self.assertEqual(ctx.exception.code, 2)

    def test_main_create_requires_lang(self):
        with patch.object(sys, "argv", ["rebuild_lang.py", "--create"]):
            with self.assertRaises(SystemExit) as ctx:
                rebuild_lang.main()
            self.assertEqual(ctx.exception.code, 2)

    def test_main_rejects_unknown_language(self):
        with (
            patch.object(sys, "argv", ["rebuild_lang.py", "--check", "--lang", "xx"]),
            patch.object(rebuild_lang, "get_all_languages", return_value=["fr", "de"]),
        ):
            self.assertEqual(rebuild_lang.main(), 2)

    def test_main_no_arguments_prints_usage(self):
        with patch.object(sys, "argv", ["rebuild_lang.py"]):
            self.assertEqual(rebuild_lang.main(), 0)


class TestCreateNewLanguage(TestCase):
    def test_refuses_to_overwrite_existing_po(self):
        with TemporaryDirectory() as temp_dir:
            po_path = Path(temp_dir) / "fr.po"
            po_path.write_text('msgid "Hello"\nmsgstr "Bonjour"\n', encoding="utf-8")
            with patch.object(rebuild_lang, "OTHER_LANGS_DIR", temp_dir):
                result = rebuild_lang.create_new_language_placeholders("fr")
            self.assertFalse(result)
            self.assertEqual(
                po_path.read_text(encoding="utf-8"),
                'msgid "Hello"\nmsgstr "Bonjour"\n',
            )

    def test_new_po_contains_valid_header(self):
        with TemporaryDirectory() as temp_dir:
            missing_ui_dir = str(Path(temp_dir) / "no_such_ui_dir")
            with (
                patch.object(rebuild_lang, "OTHER_LANGS_DIR", temp_dir),
                patch.object(rebuild_lang, "GUI_UI_DIR", missing_ui_dir),
            ):
                result = rebuild_lang.create_new_language_placeholders("fr")
            self.assertFalse(result)
            po = polib.pofile(str(Path(temp_dir) / "fr.po"))
            self.assertEqual(po.metadata.get("Content-Type"), "text/plain; charset=UTF-8")


class TestSubprocessFailures(TestCase):
    def test_extract_pot_returns_false_on_failure(self):
        with TemporaryDirectory() as temp_dir:
            src_dir = Path(temp_dir) / "src"
            src_dir.mkdir()
            (src_dir / "sample.py").write_text('x = _("Hello")\n', encoding="utf-8")
            with (
                patch.object(rebuild_lang, "find_executable", return_value="/usr/bin/xgettext"),
                patch.object(rebuild_lang, "run_subprocess", return_value=False),
            ):
                result = rebuild_lang.extract_pot_file(str(src_dir), str(Path(temp_dir) / "out.pot"))
            self.assertFalse(result)

    def test_update_po_files_returns_false_on_failure(self):
        with TemporaryDirectory() as temp_dir:
            (Path(temp_dir) / "fr.po").write_text(
                'msgid "Hello"\nmsgstr "Bonjour"\n', encoding="utf-8"
            )
            with patch.object(rebuild_lang, "run_subprocess", return_value=False):
                self.assertFalse(rebuild_lang.update_po_files(temp_dir, "out.pot"))

    def test_update_translation_placeholders_aborts_when_pot_extraction_fails(self):
        with patch.object(rebuild_lang, "extract_pot_file", return_value=False), patch.object(
            rebuild_lang, "update_po_files"
        ) as update_po:
            self.assertFalse(rebuild_lang.update_translation_placeholders())
            update_po.assert_not_called()


class TestCheckTranslations(TestCase):
    def test_untranslated_entry_reported_only_once(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            i18n_dir = root / "i18n"
            i18n_dir.mkdir()
            other_dir = root / "other"
            other_dir.mkdir()
            (i18n_dir / "fr.po").write_text(
                'msgid ""\n'
                'msgstr ""\n'
                '"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                'msgid "Hello"\n'
                'msgstr ""\n',
                encoding="utf-8",
            )
            with (
                patch.object(rebuild_lang, "I18N_DIR", str(i18n_dir)),
                patch.object(rebuild_lang, "OTHER_LANGS_DIR", str(other_dir)),
                patch.object(rebuild_lang, "PROJECT_ROOT", temp_dir),
            ):
                report_path = rebuild_lang.check_translations()
            report = Path(report_path).read_text(encoding="utf-8")
            self.assertEqual(report.count("Untranslated entry"), 1)
            self.assertNotIn("Empty translation", report)

    def test_unknown_language_produces_no_report(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            i18n_dir = root / "i18n"
            i18n_dir.mkdir()
            other_dir = root / "other"
            other_dir.mkdir()
            with (
                patch.object(rebuild_lang, "I18N_DIR", str(i18n_dir)),
                patch.object(rebuild_lang, "OTHER_LANGS_DIR", str(other_dir)),
                patch.object(rebuild_lang, "PROJECT_ROOT", temp_dir),
            ):
                self.assertEqual(rebuild_lang.check_translations("xx"), "")
            self.assertFalse((root / "TRANSLATION_CHECK_REPORT.txt").exists())


class TestProgressBar(TestCase):
    def test_progress_bar_uses_ascii_characters(self):
        self.assertEqual(rebuild_lang.generate_progress_bar(50.0, 30.0), "[#####---  ]")
        self.assertEqual(rebuild_lang.generate_progress_bar(100.0, 0.0), "[##########]")
        self.assertEqual(rebuild_lang.generate_progress_bar(0.0, 0.0), "[          ]")


class TestConfirmAction(TestCase):
    def test_eof_returns_false(self):
        with patch("builtins.input", side_effect=EOFError):
            self.assertFalse(rebuild_lang.confirm_action("Proceed? (y/n)"))

    def test_accepts_y_and_yes_case_insensitively(self):
        for answer in ("y", "Y", "yes", "YES"):
            with patch("builtins.input", return_value=answer):
                self.assertTrue(rebuild_lang.confirm_action("Proceed? (y/n)"))

    def test_other_answers_return_false(self):
        with patch("builtins.input", return_value="n"):
            self.assertFalse(rebuild_lang.confirm_action("Proceed? (y/n)"))

