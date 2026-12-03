import unittest

from manga_editor.reading_position import ReadingPositions, source_key


class _Store:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


class ReadingPositionTests(unittest.TestCase):
    def test_round_trip_and_clamping(self):
        positions = ReadingPositions(_Store())
        positions.save("dir", r"C:\comics\a", 7, 1.8, total=30)
        entry = positions.get("dir", r"C:\comics\a")
        self.assertEqual((entry["index"], entry["offset"], entry["total"]), (7, 1.0, 30))
        self.assertIsNone(positions.get("archive", r"C:\comics\a"))

    def test_path_spelling_does_not_matter(self):
        self.assertEqual(source_key("dir", "C:/comics/a/"), source_key("dir", "C:\\comics\\a"))

    def test_last_is_the_most_recently_saved(self):
        positions = ReadingPositions(_Store())
        positions.save("dir", "a", 1)
        positions.save("archive", "b.cbz", 2)
        self.assertEqual(positions.last()["path"], "b.cbz")
        positions.save("dir", "a", 5)
        self.assertEqual(positions.last()["path"], "a")

    def test_old_entries_are_dropped_beyond_the_limit(self):
        positions = ReadingPositions(_Store())
        for index in range(110):
            positions.save("dir", f"comic{index}", 1)
        self.assertIsNone(positions.get("dir", "comic0"))
        self.assertIsNotNone(positions.get("dir", "comic109"))

    def test_broken_stored_value_is_ignored(self):
        store = _Store()
        store.data["reading_positions"] = "{not json"
        self.assertIsNone(ReadingPositions(store).last())


if __name__ == "__main__":
    unittest.main()
