import unittest
from selection import FileSelection


class FileSelectionTests(unittest.TestCase):
    def test_removal_preserves_remaining_order_and_checks(self):
        selection = FileSelection()
        selection.add(["A.pdf", "B.pdf", "C.pdf"])
        selection.set_checked(0, False)
        selection.set_checked(2, False)
        selection.move(2, -1)
        selection.move(1, -1)
        selection.remove(0)
        self.assertEqual(selection.paths, ["B.pdf", "C.pdf"])
        self.assertEqual(selection.merge_paths, ["C.pdf", "B.pdf"])
        self.assertEqual(selection.selected_paths, ["B.pdf"])


    def test_add_deduplicates_supported_paths_and_appends_new_selection(self):
        selection = FileSelection()
        self.assertTrue(selection.add(["A.pdf", "B.DOCX", "A.pdf", "note.txt", "C.doc"]))
        selection.set_checked(0, False)
        selection.move(2, -1)
        selection.move(1, -1)
        self.assertTrue(selection.add(["A.pdf", "D.pdf"]))
        self.assertFalse(selection.add(["A.pdf", "note.txt"]))
        self.assertEqual(selection.paths, ["A.pdf", "B.DOCX", "C.doc", "D.pdf"])
        self.assertEqual(selection.merge_paths, ["C.doc", "A.pdf", "B.DOCX", "D.pdf"])
        self.assertEqual(selection.selected_paths, ["C.doc", "B.DOCX", "D.pdf"])

    def test_toggle_clear_and_returned_copies_preserve_state(self):
        selection = FileSelection()
        selection.add(["A.pdf", "B.pdf"])
        selection.set_checked(0, False)
        selection.paths.clear()
        selection.merge_paths.reverse()
        selection.checked_paths.clear()
        selection.selected_paths.clear()
        self.assertEqual(selection.paths, ["A.pdf", "B.pdf"])
        self.assertEqual(selection.selected_paths, ["B.pdf"])
        selection.toggle_all()
        self.assertEqual(selection.selected_paths, ["A.pdf", "B.pdf"])
        selection.toggle_all()
        self.assertEqual(selection.selected_paths, [])
        selection.clear()
        self.assertEqual(selection.paths, [])
        self.assertEqual(selection.merge_paths, [])
        self.assertEqual(selection.checked_paths, set())
        self.assertTrue(selection.add(["A.pdf"]))

    def test_invalid_move_does_not_change_order(self):
        selection = FileSelection()
        selection.add(["A.pdf", "B.pdf"])
        selection.move(0, -1)
        selection.move(1, 1)
        self.assertEqual(selection.merge_paths, ["A.pdf", "B.pdf"])


if __name__ == "__main__":
    unittest.main()
