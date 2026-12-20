"""Desktop smoke checks. Never send requests or persist the user's paths."""
import tempfile
import tkinter as tk
from pathlib import Path
import unittest
from unittest.mock import patch

import zoa


class DesktopTest(unittest.TestCase):
    def make_root(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            if "display" not in str(exc):
                raise
            self.skipTest("No display")
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        return root

    def test_collections_and_run_controls(self):
        root = self.make_root()
        errors = []
        root.report_callback_exception = lambda cls, err, tb: errors.append(str(err))
        with patch.object(zoa.ZOAApp, "_try_autoload_collections"), \
                patch.object(zoa, "load_config", return_value={}), \
                patch.object(zoa, "save_config") as save, \
                patch.object(zoa.ZOAApp, "_start_run") as run:
            ui = zoa.ZOAApp(root)
            root.geometry("850x620")
            ui._set_collections([{"id": 12, "display": "Science"},
                                 {"id": 13, "display": "History"}])
            root.update()
            picker = ui._picker
            picker._row_frames[0][2].event_generate("<ButtonPress-1>")
            root.update()
            self.assertEqual(picker.get_selected_ids(), [12])
            picker._search_var.set("hist")
            self.assertEqual(len(picker._filtered), 1)
            picker._toggle(13)
            root.update()
            self.assertEqual(ui.selection_label.cget("text"), "2 collections")
            ui.all_chk._toggle()
            root.update()
            self.assertTrue(picker._is_disabled)
            self.assertEqual(ui.selection_label.cget("text"), "All libraries")
            ui.all_chk._toggle()
            ui._update_active_info("Test", "Reading PDF", 0, 1, 3)
            ui._set_progress(1, 3)
            root.update()
            ui.run_btn.event_generate("<ButtonPress-1>")
            run.assert_called_once()
            root.after(100)  # Allow the button's pressed-state callback to run.
            root.update()
            self.assertEqual(ui.prog_count.cget("text"), "1 / 3")
            for widget in (ui.run_btn, ui.stop_btn, ui.log_box):
                self.assertTrue(widget.winfo_ismapped())
                self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                     root.winfo_rooty() + root.winfo_height())
            self.assertEqual(set(picker.get_selected_ids()), {12, 13})
            self.assertFalse(errors, errors)
            save.assert_not_called()

    def test_tree_scope_and_filter(self):
        root = self.make_root()
        picker = zoa.CollectionPicker(root)
        picker.pack(fill="both", expand=True)
        picker.load([
            dict(kind="library", name="My Library", library_id=1),
            dict(kind="library", name="Lab", library_id=2),
            dict(name="Projects", library_id=1, id=1),
            dict(name="Methods", library_id=1, id=3, parent=1),
            dict(name="Fieldwork", library_id=1, id=4, parent=3),
            dict(name="Methods", library_id=2, id=2),
        ])
        root.update()

        def click(index, arrow=False):
            _, row, label = picker._row_frames[index]
            target = row.winfo_children()[1] if arrow else label
            target.event_generate("<ButtonPress-1>")
            root.update()

        self.assertEqual([row[0] for row in picker._row_frames],
                         ["My Library", "Projects", "Lab", "Methods"])
        click(1, arrow=True)
        self.assertEqual(picker.get_selected_ids(), [])
        click(2)
        self.assertEqual(picker.get_selected(), ["My Library / Projects / Methods"])
        click(1, arrow=True)
        picker._search_var.set("FIELD")
        root.update()
        self.assertEqual([r[0] for r in picker._row_frames],
                         ["My Library", "Projects", "Methods", "Fieldwork"])
        click(3)
        picker._search_var.set("no matches")
        self.assertFalse(picker._filtered)
        picker._search_var.set("")
        root.update()
        self.assertEqual(len(picker._filtered), 4)
        click(2)
        self.assertEqual(picker.get_selected_libraries(), [2])
        self.assertEqual(set(picker.get_selected_ids()), {3, 4})
        click(3)
        self.assertEqual(set(picker.get_selected_ids()), {2, 3, 4})
        picker.load([])
        self.assertFalse(picker.get_selected())

    def test_helium_saved_by_settings(self):
        root = self.make_root()
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(zoa, "get_app_dir", return_value=Path(tmp)), \
                patch.object(zoa.SettingsDialog, "_sync_globals_from_config"), \
                patch.object(zoa.ZOAApp, "_try_autoload_collections"), \
                patch.object(zoa, "CONFIG", {"API_PROVIDER": "gemini", "MODEL_NAME": "gemini-3.8-flash"}):
            app = zoa.ZOAApp(root)
            dialog = zoa.SettingsDialog(root, app)
            dialog.attributes("-alpha", 0)
            root.update()
            self.assertEqual(dialog.model_cb.get(), "gemini-3.8-flash")
            dialog.model_cb.set("gemini-helium")
            self.assertIn("gemini-helium", dialog.model_cb["values"])
            dialog.model_cb.event_generate("<<ComboboxSelected>>")
            root.update()
            self.assertEqual(zoa.load_config()["MODEL_NAME"], "gemini-helium")
            dialog._on_close()
