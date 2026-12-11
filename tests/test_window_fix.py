"""Regression tests for the master-to-issuance fix.

Covers:
* exact additive master across sheets/batches/order/resends (no per-sheet
  clipping that destroys cross-order cancellation);
* the adjacent two-frame square-sum ceiling with a common per-frame gear and
  the physical predecessor at a pass seam;
* the explicit waiting result when no legal continuation exists;
* the real-CLI acceptance walkthrough script.
"""
import base64
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cuespool.gateway.http import dispatch, perform
from cuespool.journal.service import Journal
from cuespool.media.service import unpack
from cuespool.mix.service import mix
from cuespool.power.contracts import Amplifier, DriveWaiting
from cuespool.power.drive import schedule, window_loads
from cuespool.sources.service import freeze, receive

REPO = Path(__file__).resolve().parents[1]


def journal_with(rows_by_sheet, frames, limit, pass_name='hall', seal='main'):
    journal = Journal()
    perform(journal, 'open', {'show': 'fix', 'frames': frames})
    for name, rows in rows_by_sheet:
        perform(journal, 'sheet', {'name': name, 'revision': 1, 'rows': rows})
    perform(journal, 'seal', {'seal': seal})
    perform(journal, 'arm', {'pass': pass_name, 'seal': seal, 'limit': limit})
    return journal


def issue(journal, ticket, count, pass_name='hall'):
    return perform(journal, 'emit', {'pass': pass_name, 'ticket': ticket, 'count': count})


def confirm(journal, receipt, pass_name='hall'):
    return perform(journal, 'ack', {'pass': pass_name, 'ticket': receipt['ticket'],
                                    'sha256': receipt['file']['sha256']})


def wav_pcm(receipt):
    audio, _ = unpack(receipt['audio'], receipt['file']['sha256'])
    return audio.pcm


class TestExactCancellationMaster(unittest.TestCase):
    def mixed(self, layouts, frames=8):
        sheets = {}
        for name, rows in layouts:
            receive(sheets, {'name': name, 'revision': 1, 'rows': rows}, frames)
        return mix(freeze(sheets, frames))

    def test_over_range_sheet_subtotals_cancel_across_orders(self):
        # +40000 and -39998 at frame 0 strike merge to the intended +2.
        bed = self.mixed([
            ('west', [[0, 'strike', 20000], [0, 'strike', 20000]]),
            ('east', [[0, 'strike', -20000], [0, 'strike', -19998]]),
        ])
        self.assertEqual(bed.pcm[0], (2, 0))
        self.assertEqual(bed.output_clips, 0)
        self.assertEqual(bed.local_clips, 2)  # both sheet subtotals exceed s16

    def test_perfect_cancellation_does_not_become_a_reverse_tap(self):
        # The old per-sheet saturation produced +32767 + (-32768) == -1.
        bed = self.mixed([
            ('west', [[0, 'strike', 20000], [0, 'strike', 20000]]),
            ('east', [[0, 'strike', -20000], [0, 'strike', -20000]]),
        ])
        self.assertEqual(bed.pcm[0], (0, 0))

    def test_whole_micro_reversed_and_retry_build_identical_master(self):
        rows = [
            [0, 'strike', 20000], [0, 'strike', 20000],
            [0, 'strike', -20000], [0, 'strike', -19998],
            [1, 'strike', 120], [2, 'texture', -140],
            [3, 'strike', 90], [3, 'texture', 110],
            [4, 'texture', -60], [4, 'strike', 500, True],
            [5, 'strike', 200], [6, 'texture', 75],
        ]
        whole = self.mixed([('trial', rows)])
        micro = self.mixed([(f'batch-{i:02d}', list(chunk))
                            for i, chunk in enumerate(
                                [list(reversed(rows))[i:i + 2]
                                 for i in range(0, len(rows), 2)])])
        reversed_rows = self.mixed([('trial', list(reversed(rows)))])
        self.assertEqual(micro.pcm, whole.pcm)
        self.assertEqual(reversed_rows.pcm, whole.pcm)
        self.assertEqual(whole.pcm[:4], ((2, 0), (120, 0), (0, -140), (90, 110)))
        self.assertEqual(whole.pcm[4], (0, -60))  # muted +500 strike excluded


class TestWindowScheduler(unittest.TestCase):
    def assertLegal(self, plan, limit, predecessor=(0, 0)):
        windows = window_loads(plan.output.pcm, predecessor)
        self.assertEqual(tuple(windows), plan.windows)
        self.assertTrue(all(w <= limit for w in windows), windows)
        self.assertEqual(len(plan.output.pcm), len(plan.gears))
        self.assertEqual(plan.output.strike_steps, plan.output.texture_steps)
        self.assertTrue(all(g in (0, 1, 2, 3, 4) for g in plan.gears))
        return windows

    def test_adjacent_pair_overload_single_frames_feasible(self):
        plan = schedule(((120, 0), (120, 0)), Amplifier.from_request(20000))
        windows = self.assertLegal(plan, 20000)
        self.assertEqual(max(windows), 18000)
        # Deterministic energy-optimal tie: one neighbouring 120 beat is
        # halved while the later beat keeps full gear.
        self.assertEqual(plan.gears, (2, 4))
        self.assertEqual(plan.output.pcm, ((60, 0), (120, 0)))

    def test_seam_window_checked_against_executed_last_frame(self):
        # Front tail frame (60,0) draws 3600; new span is the three beats.
        pred = (60, 0)
        plan = schedule(((120, 0), (120, 0), (0, 80)),
                         Amplifier.from_request(18000), predecessor=pred)
        self.assertEqual(plan.gears, (4, 2, 4))
        self.assertEqual(plan.output.pcm, ((120, 0), (60, 0), (0, 80)))
        self.assertEqual(plan.windows, (18000, 18000, 10000))
        self.assertLegal(plan, 18000, pred)

    def test_gear_multiplication_truncates_toward_zero(self):
        plan = schedule(((-7, 7),), Amplifier.from_request(20))
        self.assertEqual(plan.output.pcm, ((-3, 3),))
        self.assertEqual(plan.gears, (2,))

    def test_predecessor_hotter_than_limit_is_an_explicit_wait(self):
        with self.assertRaises(DriveWaiting) as raised:
            schedule(((120, 0),), Amplifier.from_request(9000), predecessor=(100, 0))
        self.assertEqual(raised.exception.detail['reason'], 'seam_predecessor_over_limit')
        self.assertEqual(raised.exception.detail['predecessor_draw'], 10000)
        self.assertIn('waiting', str(raised.exception))

    def test_random_spans_always_have_a_legal_deterministic_plan(self):
        import random
        rng = random.Random(20261211)
        for _ in range(300):
            n = rng.randint(1, 10)
            frames = tuple((rng.randint(-500, 500), rng.randint(-500, 500))
                           for _ in range(n))
            limit = rng.randint(0, 500000)
            pred = (rng.randint(-500, 500), rng.randint(-500, 500))
            try:
                first = schedule(frames, Amplifier.from_request(limit), predecessor=pred)
            except DriveWaiting:
                self.assertGreater(sum(v * v for v in pred), limit)
                continue
            self.assertLegal(first, limit, pred)
            second = schedule(frames, Amplifier.from_request(limit), predecessor=pred)
            self.assertEqual(second.output.pcm, first.output.pcm)
            self.assertEqual(second.gears, first.gears)


class TestDeskSeamAndWaitingFlow(unittest.TestCase):
    BEATS = [
        [0, 'strike', 120], [1, 'strike', 120], [2, 'strike', 60],
        [3, 'strike', 120], [4, 'strike', 120], [5, 'texture', 80],
        [6, 'strike', 100], [7, 'texture', 100],
    ]

    def test_issue_ack_lower_limit_reopen_seam_fetch_wait_recover(self):
        journal = journal_with([('beats', self.BEATS)], 8, 40000)
        front = issue(journal, 'front', 3)
        front_pcm = wav_pcm(front)
        self.assertEqual(front_pcm, ((120, 0), (120, 0), (60, 0)))
        self.assertEqual(front['summary']['tradeoff']['affected_range'], None)
        confirm(journal, front)

        perform(journal, 'setting', {'pass': 'hall', 'limit': 18000})
        status = perform(journal, 'status', {'pass': 'hall'})
        self.assertEqual((status['cursor'], status['last'], status['amplifier']['limit']),
                         (3, [60, 0], 18000))

        rest = issue(journal, 'rest', 3)
        rest_pcm = wav_pcm(rest)
        self.assertEqual(rest_pcm, ((120, 0), (60, 0), (0, 80)))
        self.assertEqual(rest['summary']['windows'], [18000, 18000, 10000])
        tradeoff = rest['summary']['tradeoff']
        self.assertEqual([f['frame'] for f in tradeoff['attenuated_frames']], [4])
        self.assertEqual(tradeoff['attenuated_frames'][0]['gain'], '1/2')
        self.assertEqual(tradeoff['stopped_frames'], [])
        # Independent WAV-boundary recomputation from the two issued clips.
        front_audio, _ = unpack(front['audio'], front['file']['sha256'])
        seam = (front_audio.pcm[-1][0] ** 2 + front_audio.pcm[-1][1] ** 2
                + rest_pcm[0][0] ** 2 + rest_pcm[0][1] ** 2)
        self.assertEqual(seam, 18000)

        # The original ticket is still recoverable with its exact WAV bytes.
        fetched = perform(journal, 'fetch', {'ticket': 'front'})
        self.assertEqual(fetched, front)
        self.assertEqual(base64.b64decode(fetched['audio']),
                         base64.b64decode(front['audio']))
        confirm(journal, rest)
        status = perform(journal, 'status', {'pass': 'hall'})
        self.assertEqual((status['cursor'], status['last']), (6, [0, 80]))

        # New ceiling below the executed tail draw: explicit waiting, no commit.
        perform(journal, 'setting', {'pass': 'hall', 'limit': 5000})
        serial_before = perform(journal, 'ledger', {})['serial']
        with self.assertRaises(DriveWaiting):
            issue(journal, 'tail', 2)
        status = perform(journal, 'status', {'pass': 'hall'})
        self.assertEqual((status['cursor'], status['pending'], status['last']),
                         (6, None, [0, 80]))
        ledger = perform(journal, 'ledger', {})
        self.assertEqual(ledger['serial'], serial_before)
        self.assertEqual(ledger['tickets'], ['front', 'rest'])

        # Raising the limit resumes the preserved position.
        perform(journal, 'setting', {'pass': 'hall', 'limit': 30000})
        tail = issue(journal, 'tail', 2)
        self.assertEqual(wav_pcm(tail), ((100, 0), (0, 100)))
        confirm(journal, tail)
        self.assertEqual(perform(journal, 'status', {'pass': 'hall'})['cursor'], 8)

    def test_http_waiting_is_a_clear_422_and_changes_nothing(self):
        journal = journal_with([('s', [[0, 'strike', 100], [1, 'strike', 0]])], 2, 100000)
        first = issue(journal, 'first', 1)
        confirm(journal, first)
        perform(journal, 'setting', {'pass': 'hall', 'limit': 9000})
        reply = dispatch(journal, 'POST', '/api/emit',
                         {'pass': 'hall', 'ticket': 'next', 'count': 1})
        self.assertEqual(reply.code, 422)
        self.assertIn('waiting', reply.data['error'])
        status = perform(journal, 'status', {'pass': 'hall'})
        self.assertEqual((status['cursor'], status['pending']), (1, None))
        self.assertEqual(perform(journal, 'ledger', {})['tickets'], ['first'])

    def test_preview_uses_the_same_sealed_master_as_issuance(self):
        journal = journal_with([('beats', self.BEATS)], 8, 40000)
        preview = perform(journal, 'preview', {'seal': 'main'})
        self.assertEqual(preview['frames'], [list(row) for row in
                                            ((120, 0), (120, 0), (60, 0), (120, 0),
                                             (120, 0), (0, 80), (100, 0), (0, 100))])
        receipt = issue(journal, 'opening', 8)
        self.assertEqual(receipt['source_digest'],
                         journal.view()['show']['seals']['main']['digest'])
        self.assertEqual(receipt['summary']['frames'], 8)


class TestSplitLayoutsIssueIdenticalSegmentedWav(unittest.TestCase):
    ROWS = [
        [0, 'strike', 130], [0, 'texture', 40],
        [1, 'strike', 130],
        [2, 'texture', 120], [2, 'strike', 30],
        [3, 'strike', 130], [3, 'texture', 130],
        [4, 'strike', 70],
        [5, 'texture', 90], [5, 'strike', 90],
        [6, 'strike', 110],
        [7, 'texture', 110],
    ]
    COUNTS = (3, 3, 2)
    LIMIT = 18000

    def run_layout(self, layout):
        journal = journal_with(layout, 8, self.LIMIT)
        clips = []
        for index, count in enumerate(self.COUNTS):
            receipt = issue(journal, f't{index}', count)
            clips.append(wav_pcm(receipt))
            confirm(journal, receipt)
        return clips

    def test_whole_vs_micro_reversed_batches_match_every_segment(self):
        whole = self.run_layout([('trial', self.ROWS)])
        reversed_rows = list(reversed(self.ROWS))
        batches = [(f'b{i:02d}', chunk) for i, chunk in enumerate(
            [reversed_rows[i:i + 2] for i in range(0, len(reversed_rows), 2)])]
        micro = self.run_layout(batches)
        self.assertEqual(micro, whole)
        # Every issued clip is independently within its window ceiling when
        # stitched to the actual preceding confirmed clip.
        predecessor = (0, 0)
        for clip in whole:
            windows = window_loads(clip, predecessor)
            self.assertTrue(all(w <= self.LIMIT for w in windows), windows)
            predecessor = clip[-1]


class TestAcceptanceScript(unittest.TestCase):
    def test_cli_acceptance_walkthrough_passes(self):
        script = REPO / 'scripts' / 'acceptance.py'
        self.assertTrue(script.exists())
        import subprocess
        with TemporaryDirectory() as scratch:
            proc = subprocess.run([sys.executable, str(script), '--workdir', scratch],
                                 capture_output=True, text=True, timeout=180,
                                 env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
            self.assertEqual(proc.returncode, 0, proc.stdout[-4000:] + proc.stderr[-4000:])
            self.assertIn('ALL ACCEPTANCE CHECKS PASSED', proc.stdout)
            evidence = json.loads((Path(scratch) / 'evidence.json').read_text())
            self.assertEqual(evidence['part1']['whole_sha'], evidence['part1']['micro_sha'])
            self.assertEqual(evidence['part2']['seam_window'], 18000)


if __name__ == '__main__':
    unittest.main()
