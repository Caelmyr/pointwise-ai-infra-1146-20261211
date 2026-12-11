import unittest

from cuespool.sources.contracts import SourceError
from cuespool.sources.service import changes, freeze, inspect, receive, survey


class TestSources(unittest.TestCase):
    def setUp(self):
        self.sheets = {}

    def receive(self, rows, revision=1, name='west'):
        return receive(self.sheets, {'name': name, 'revision': revision, 'rows': rows}, 4)

    def test_row_reorder_is_idempotent_and_frozen_bytes_stable(self):
        rows = [[2, 'strike', 5], [0, 'texture', -7], [2, 'strike', 5]]
        self.assertEqual(self.receive(rows)['status'], 'accepted')
        prior = freeze(self.sheets, 4)
        self.assertEqual(self.receive(rows[::-1])['status'], 'retry')
        self.assertEqual(freeze(self.sheets, 4), prior)
        self.assertEqual(len(prior['sheets'][0]['rows']), 3)

    def test_conflicting_retry_does_not_replace_original_sheet(self):
        row = [2, 'strike', -2]
        self.receive([row])
        with self.assertRaisesRegex(SourceError, 'different render contents'):
            self.receive([[2, 'strike', -3]])
        self.assertEqual(self.sheets['west']['rows'], [[2, 'strike', -2, False]])

    def test_revision_replaces_sheet_and_old_retry_is_stale(self):
        self.receive([[3, 'strike', 1]])
        before = freeze(self.sheets, 4)
        self.assertEqual(self.receive([[0, 'texture', -1], [2, 'strike', 5]], 2)['status'], 'replaced')
        self.assertEqual(self.receive([], 1)['status'], 'stale')
        diff = changes(before, freeze(self.sheets, 4))
        self.assertEqual(diff, [{'sheet': 'west', 'from_revision': 1, 'to_revision': 2, 'row_delta': 1}])

    def test_padding_and_mute_do_not_count_as_coverage(self):
        self.receive([[3, 'texture', 32000, True], [2, 'strike', 1], [2, 'texture', 0]])
        self.receive([], name='east')
        result = survey(self.sheets, 4)
        self.assertEqual(result['muted'], 1)
        self.assertEqual(result['active'], {'strike': 1, 'texture': 1})
        self.assertEqual(result['silent_frames'], 3)
        self.assertEqual([row['name'] for row in result['sheets']], ['east', 'west'])

    def test_reject_frame_equal_to_length_unless_it_is_a_slice_end(self):
        for row in ([4, 'strike', 1], [True, 'strike', 1], [0, 'center', 1], [0, 'strike', 1, 1], [0, 'strike', 32768]):
            with self.subTest(row=row), self.assertRaises(SourceError):
                self.receive([row])
        self.assertEqual(self.sheets, {})

    def test_origin_range_keeps_signed_subtotal_and_mute_only_source(self):
        self.receive([[3, 'strike', 10], [2, 'strike', -5], [2, 'texture', 6], [0, 'texture', -2]])
        self.receive([[2, 'strike', 10, True]], name='east')
        evidence = inspect(freeze(self.sheets, 4), 1, 3)
        self.assertEqual(evidence['both'], 1)
        self.assertEqual(evidence['gaps'], 1)
        mute, active = evidence['sources']
        self.assertIsNone(mute['first'])
        self.assertEqual(mute['muted'], 1)
        self.assertEqual(active['signed'], {'strike': -5, 'texture': 6})

    def test_reject_malformed_names_and_revisions_before_writing(self):
        payload = {'name': 'west', 'revision': 1, 'rows': []}
        invalid = ({'name': '../upstairs'}, {'name': ''}, {'revision': False},
                   {'revision': 0}, {'revision': 1000001}, {'rows': 'empty'})
        for patch in invalid:
            with self.subTest(patch=patch):
                with self.assertRaises(SourceError):
                    receive(self.sheets, {**payload, **patch}, 3)
                self.assertEqual(self.sheets, {})

    def test_added_sheet_is_attributed_independently_of_arrival(self):
        self.receive([[0, 'strike', 1], [3, 'texture', 2]])
        original = freeze(self.sheets, 4)
        self.receive([[3, 'strike', -7]], name='east')
        self.receive([[1, 'texture', 3]], name='side')
        joined = freeze(self.sheets, 4)
        self.assertEqual([row['name'] for row in joined['sheets']], ['east', 'side', 'west'])
        differences = changes(original, joined)
        self.assertEqual([item['sheet'] for item in differences], ['east', 'side'])
        self.assertEqual([item['from_revision'] for item in differences], [None, None])
        reversed_sheets = dict(reversed(list(self.sheets.items())))
        self.assertEqual(freeze(reversed_sheets, 4), joined)

    def test_exact_source_bounds_and_zero_width_origin_slice(self):
        self.receive([[1, 'strike', 2], [2, 'texture', 4], [3, 'strike', 7]])
        report = freeze(self.sheets, 4)
        zero = inspect(report, 4, 4)
        self.assertEqual(zero['gaps'], 0)
        self.assertEqual(zero['sources'], [])
        single = inspect(report, 2, 3)
        self.assertEqual(single['sources'][0]['first'], 2)
        self.assertEqual(single['sources'][0]['last'], 2)
        self.assertEqual(single['coverage'], {'strike': 0, 'texture': 1})
        for start, stop in [(0, 5), (3, 2), (False, 2)]:
            with self.subTest(start=start, stop=stop), self.assertRaises(SourceError):
                inspect(report, start, stop)
