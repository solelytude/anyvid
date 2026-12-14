import unittest

from bot import _group_intake_entries


def entry(token, chat_id=1, media_group_id=None):
    return {
        "token": token,
        "chat_id": chat_id,
        "media_group_id": media_group_id,
    }


class VideoIntakeGroupingTests(unittest.TestCase):
    def test_album_entries_are_grouped_in_original_order(self):
        items = [
            entry("a1", media_group_id="album-a"),
            entry("a2", media_group_id="album-a"),
            entry("a3", media_group_id="album-a"),
        ]
        groups = _group_intake_entries(items)
        self.assertEqual([[item["token"] for item in group] for group in groups],
                         [["a1", "a2", "a3"]])

    def test_standalone_videos_remain_individual_jobs(self):
        items = [entry("one"), entry("two"), entry("three")]
        groups = _group_intake_entries(items)
        self.assertEqual([[item["token"] for item in group] for group in groups],
                         [["one"], ["two"], ["three"]])

    def test_album_grouping_is_scoped_to_chat(self):
        items = [
            entry("first", chat_id=1, media_group_id="same-id"),
            entry("second", chat_id=2, media_group_id="same-id"),
        ]
        groups = _group_intake_entries(items)
        self.assertEqual([[item["token"] for item in group] for group in groups],
                         [["first"], ["second"]])

    def test_interleaved_groups_keep_first_arrival_order(self):
        items = [
            entry("album-1", media_group_id="album"),
            entry("standalone"),
            entry("album-2", media_group_id="album"),
        ]
        groups = _group_intake_entries(items)
        self.assertEqual([[item["token"] for item in group] for group in groups],
                         [["album-1", "album-2"], ["standalone"]])

    def test_single_member_media_group_is_not_treated_as_batch(self):
        groups = _group_intake_entries([
            entry("only-one", media_group_id="album")
        ])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 1)


if __name__ == "__main__":
    unittest.main()
