import unittest

from bot import _status_text, parse_level_comment


class ForwardCommentLevelTests(unittest.TestCase):
    def test_numeric_comments_select_the_matching_compression_level(self):
        self.assertEqual(
            [parse_level_comment(str(level)) for level in range(1, 6)],
            [5, 4, 3, 2, 1],
        )

    def test_non_level_comments_are_ignored(self):
        for value in ("", "0", "6", "Level 4", "4.0", "please use 4", "/cancel"):
            self.assertIsNone(parse_level_comment(value))

    def test_waiting_and_downloading_status_include_bold_source_size_before_cancel(self):
        for stage in ("waiting", "downloading"):
            message = _status_text(stage, 1_572_864)
            self.assertIn("<b>1.5 MB</b>", message)
            self.assertLess(message.index("<b>1.5 MB</b>"), message.index("/cancel"))


if __name__ == "__main__":
    unittest.main()
