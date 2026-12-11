import unittest

from cuespool.mix.service import compare, envelope, interchange, mix, preview
from cuespool.sources.service import freeze, receive


def mixed(rows, count=5):
    sheets = {}
    for index, items in enumerate(rows):
        receive(sheets, {'name': f'work-{index}', 'revision': 1, 'rows': items}, count)
    return mix(freeze(sheets, count))


class TestMix(unittest.TestCase):
    def test_offsets_remain_absolute_with_muted_holes(self):
        sound = mixed([[[4, 'texture', 10], [1, 'strike', -3], [3, 'strike', 99, True]], [[1, 'strike', 1]]])
        self.assertEqual(sound.pcm, ((0, 0), (-2, 0), (0, 0), (0, 0), (0, 10)))
        self.assertEqual(sound.status()['muted'], 1)
        self.assertEqual(preview(sound, 1, 5)['silence'], [[2, 4]])

    def test_all_masked_rows_produce_silent_well_formed_spool(self):
        out = preview(mixed([[[0, 'strike', -32768, True], [4, 'texture', 120, True]]]))
        self.assertEqual(out['frames'], [[0, 0]] * 5)
        self.assertEqual(out['silence'], [[0, 5]])
        self.assertEqual(out['levels']['strike']['energy'], 0)
        self.assertEqual(out['source']['present'], 0)

    def test_output_clips_to_native_signed_sample_range(self):
        sound = mixed([[[1, 'strike', 32767]], [[1, 'strike', 1]], [[0, 'texture', -32768]], [[0, 'texture', -2]]])
        self.assertEqual(sound.pcm[:2], ((0, -32768), (32767, 0)))
        self.assertEqual(sound.output_clips, 2)

    def test_preview_empty_range_keeps_explicit_bounds(self):
        record = preview(mixed([]), 5, 5)
        self.assertEqual(record['range'], {'start': 5, 'stop': 5, 'count': 0})
        self.assertEqual(record['frames'], [])
        self.assertEqual(record['levels']['texture']['max'], 0)
        with self.assertRaises(ValueError):
            preview(mixed([]), 5, 6)

    def test_nondivisible_envelope_tail_retains_peak_address(self):
        source = mixed([[[0, 'texture', -3], [3, 'strike', 8], [4, 'strike', -9]]])
        blocks = envelope(source, 2)['blocks']
        self.assertEqual([(b['start'], b['stop']) for b in blocks], [(0, 2), (2, 4), (4, 5)])
        self.assertEqual(blocks[-1]['peaks'], [9, 0])
        self.assertEqual(blocks[-1]['peak_at'], [4, 4])
        self.assertEqual(blocks[-1]['sign_balance'], [-1, 0])

    def test_comparison_preserves_both_coordinates_and_mark_order(self):
        first = mixed([[[2, 'strike', 4], [4, 'texture', 3]]])
        last = mixed([[[2, 'strike', 2], [4, 'texture', -3]]])
        result = compare(first, last, 1, 5)
        self.assertEqual(result['first_change'], {'frame': 2, 'before': [4, 0], 'after': [2, 0]})
        self.assertEqual(result['max_error'], {'strike': 2, 'texture': 6})
        self.assertEqual([m['frame'] for m in interchange(last, [4, 0, 4])['marks']], [4, 0, 4])

    def test_small_signal_is_equal_under_regular_repartition(self):
        rows = [[0,'texture',-2], [4,'strike',7], [0,'texture',5], [1,'strike',9], [4,'strike',-1]]
        layouts = [[rows], [rows[:2], rows[2:]], [[item] for item in reversed(rows)]]
        self.assertEqual([mixed(layout).pcm for layout in layouts], [mixed(layouts[0]).pcm] * 3)

    def test_preview_reports_per_channel_extrema_without_silent_inflation(self):
        source = mixed([[[offset, 'strike', -offset - 1] for offset in range(4)],
                        [[offset, 'texture', offset + 1] for offset in range(4)]], 4)
        selected = preview(source, 1, 4)
        cue, bed = [selected['levels'][track] for track in ('strike', 'texture')]
        self.assertEqual(cue['min'], -4)
        self.assertEqual(cue['max'], -2)
        self.assertEqual(cue['peak'], 4)
        self.assertEqual(bed['min'], 2)
        self.assertEqual(bed['max'], 4)
        self.assertEqual(bed['energy'], 29)
        self.assertEqual(cue['audible_frames'], 3)
        self.assertEqual(cue['silent_frames'], 0)
        self.assertEqual(selected['silence'], [])

    def test_sparse_mark_validation_and_comparison_duration(self):
        source = mixed([[[0, 'strike', 5], [1, 'texture', 6]]], 2)
        other = mixed([[[0, 'strike', 5], [1, 'texture', 6]]], 3)
        for marks in [(0,), [-1], [2], [True], [0] * 257]:
            with self.subTest(marks=str(marks)[:10]), self.assertRaises(ValueError):
                interchange(source, marks)
        found = interchange(source, [1, 0, 1])
        self.assertEqual(found['marks'][0], {'frame': 1, 'strike': 0, 'texture': 6, 'quiet': False})
        self.assertEqual(found['marks'][2], found['marks'][0])
        with self.assertRaisesRegex(ValueError, 'frame counts'):
            compare(source, other)
        with self.assertRaisesRegex(ValueError, 'width'):
            envelope(source, False)

    def test_normalized_silent_runs_end_at_absolute_requested_stop(self):
        source = mixed([[[2, 'strike', -1], [5, 'texture', 3], [6, 'strike', 3, True]]], 8)
        span = preview(source, 1, 7)
        self.assertEqual(span['range'], {'start': 1, 'stop': 7, 'count': 6})
        self.assertEqual(span['silence'], [[1, 2], [3, 5], [6, 7]])
        self.assertEqual(span['frames'][1], [-1, 0])
        self.assertEqual(span['frames'][4], [0, 3])
        diff = compare(source, source, 6, 8)
        self.assertEqual(diff['changed_frames'], 0)
        self.assertIsNone(diff['first_change'])
        self.assertEqual(diff['changed_samples'], {'strike': 0, 'texture': 0})
