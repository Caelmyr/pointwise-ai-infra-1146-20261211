import unittest

from cuespool.power.contracts import Amplifier, PowerError
from cuespool.power.service import choose, headroom, meter, query_windows, render, summarize


class TestPower(unittest.TestCase):
    def test_quiet_amplifier_retains_zero_audio(self):
        amp = Amplifier.from_request(0)
        result = render(((0, 0), (0, 0)), amp)
        self.assertEqual(result.pcm, ((0, 0), (0, 0)))
        self.assertEqual(summarize(result, amp)['peak_window'], 0)
        self.assertEqual(headroom(result.pcm, amp)['bands']['at_limit'], 2)

    def test_magnitude_symmetric_for_negative_full_scale(self):
        amp = Amplifier.from_request(0, 'notch')
        self.assertEqual(render(((-32768, 0), (32767, 0)), amp).pcm, ((0, 0), (0, 0)))
        out = render(((-7, 7),), Amplifier.from_request(20))
        self.assertEqual(out.pcm, ((-3, 3),))
        self.assertEqual(out.strike_steps, (2,))

    def test_meter_includes_physical_predecessor_and_consecutive_windows(self):
        readings = meter(((2, 0), (0, -2), (1, 1)), 12, (-3, 1), 9)
        self.assertEqual(readings, {'peak': 14, 'over_limit': 1, 'first_excess': 9, 'windows': [14, 8, 6]})

    def test_ranges_and_hot_stretches_include_final_tail(self):
        amp = Amplifier.from_request(4)
        data = ((0, 0), (2, 0), (2, 0), (0, 0), (0, 0), (4, 0))
        summary = query_windows(data, amp, 3, 6)
        self.assertEqual(summary['hot_stretches'], [
            {'start': 5, 'stop': 6, 'peak': 8, 'peak_at': 5},
            {'start': 8, 'stop': 9, 'peak': 16, 'peak_at': 8}])
        self.assertEqual(summary['channel_peaks'], {'strike': 16, 'texture': 0})
        self.assertEqual(query_windows(data, amp, 3, 0)['over_limit'], 0)

    def test_configuration_rejects_invalid_numbers_and_modes(self):
        for limit, mode in ((-1, 'strike'), (True, 'strike'), (2 ** 32 + 1, 'strike'), (2, 'auto')):
            with self.subTest(limit=limit, mode=mode), self.assertRaises(PowerError):
                Amplifier.from_request(limit, mode)

    def test_normal_delivery_slices_values_and_gain_metadata(self):
        amp = Amplifier.from_request(100, 'notch')
        result = choose(((2, 0), (-2, 5), (0, 0)), amp, 1, 2)
        self.assertEqual(result.pcm, ((-2, 5),))
        self.assertEqual(result.texture_steps, (4,))
        self.assertEqual(summarize(result, amp, (2, 0), 1)['peak_window'], 33)

    def test_receipt_power_summary_keeps_offsets_and_attenuation_counts(self):
        records = ((2, 2), (2, 2), (0, 0), (1, 1))
        amp = Amplifier.from_request(16)
        result = render(records, amp)
        report = summarize(result, amp, (2, 0), 6)
        self.assertEqual(report['frames'], len(records))
        self.assertEqual(report['amplifier']['mode'], 'balanced')
        self.assertEqual(report['strike_steps'], {'4': 4})
        self.assertEqual(report['texture_steps'], {'4': 4})
        self.assertEqual(report['attenuated_strike'], 0)
        self.assertEqual(report['attenuated_texture'], 0)
        self.assertEqual(report['peak_window'], 16)
        self.assertEqual(report['over_limit'], 0)
        self.assertIsNone(report['first_excess'])

    def test_hot_window_offsets_work_at_nonzero_cursor_and_clear_after_run(self):
        frames = ((4, 2), (4, 0), (0, 0), (0, 0), (4, 2))
        amp = Amplifier.from_request(16)
        report = headroom(frames, amp, 7, (1, 0))
        self.assertEqual(report['first_excess'], {'end': 7, 'draw': 21, 'margin': -5})
        self.assertEqual(report['last_excess'], {'end': 11, 'draw': 20, 'margin': -4})
        self.assertEqual(report['hot_stretches'][0], {'start': 7, 'stop': 9, 'peak': 36, 'peak_at': 8})
        self.assertEqual(report['least_margin'], -20)
        self.assertEqual(report['bands'], {'zero': 1, 'at_limit': 1, 'headroom': 0, 'over': 3})
        for count in (6, -1, True):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'range'):
                query_windows(frames, amp, 7, count)
