from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cuespool.desk.contracts import DeskError
from cuespool.gateway.http import perform
from cuespool.journal.service import Journal
from cuespool.media.service import unpack


class TestDesk(unittest.TestCase):
    def setUp(self):
        self.journal = Journal()
        self.call('open', show='walk', frames=4)
        self.call('sheet', name='near', revision=1, rows=[[0, 'strike', 2], [1, 'texture', -4], [3, 'strike', 8]])
        self.call('seal', seal='tour')
        self.call('arm', **{'pass': 'fixture', 'seal': 'tour', 'limit': 900})

    def call(self, action, **payload):
        return perform(self.journal, action, payload)

    def issue(self, ticket='first', count=2, name='fixture'):
        return self.call('emit', **{'pass': name, 'ticket': ticket, 'count': count})

    def confirm(self, receipt, name='fixture', checksum=None):
        return self.call('ack', **{'pass': name, 'ticket': receipt['ticket'],
                                   'sha256': checksum or receipt['file']['sha256']})

    def test_seal_stays_frozen_across_sheet_replacement(self):
        self.call('sheet', name='near', revision=3, rows=[[0, 'strike', 9]])
        self.call('seal', seal='later')
        with self.assertRaisesRegex(DeskError, 'different render snapshot'):
            self.call('seal', seal='tour')
        comparison = self.call('compare', left='tour', right='later')
        self.assertEqual(comparison['first_change']['after'], [9, 0])
        self.assertEqual(comparison['sheets'][0]['to_revision'], 3)
        prior, _ = unpack(self.issue()['audio'])
        self.assertEqual(prior.pcm, ((2, 0), (0, -4)))

    def test_same_ticket_retry_is_byte_identical_without_extra_commit(self):
        receipt = self.issue()
        prev = self.journal.status()['serial']
        self.assertEqual(self.issue(), receipt)
        self.assertEqual(self.journal.status()['serial'], prev)
        self.assertEqual(self.call('fetch', ticket='first'), receipt)
        self.assertEqual(self.call('status', **{'pass': 'fixture'})['cursor'], 0)
        with self.assertRaisesRegex(DeskError, 'already used'):
            self.issue(count=1)

    def test_confirmation_enforces_player_and_digest_once(self):
        receipt = self.issue()
        self.call('arm', **{'pass': 'other', 'seal': 'tour', 'limit': 900})
        for name, digest in [('other', None), ('fixture', 'wrong')]:
            with self.subTest(name=name), self.assertRaises(DeskError):
                self.confirm(receipt, name, digest)
        state = self.confirm(receipt)
        self.assertEqual((state['cursor'], state['last']), (2, [0, -4]))
        self.assertEqual(self.confirm(receipt)['confirmation'], 'already played')
        remaining = self.issue('remaining', count=2)
        self.assertEqual((remaining['start'], remaining['stop']), (2, 4))
        self.assertEqual(self.confirm(remaining)['cursor'], 4)
        with self.assertRaisesRegex(DeskError, 'no frames'):
            self.issue('finished', count=1)

    def test_settings_and_itinerary_preserve_prior_amplifier_receipt(self):
        first = self.issue(count=1)
        with self.assertRaisesRegex(DeskError, 'outstanding'):
            self.call('setting', **{'pass': 'fixture', 'limit': 200})
        self.confirm(first)
        self.call('setting', **{'pass': 'fixture', 'limit': 200, 'mode': 'notch'})
        second = self.issue('next', 1)
        self.assertEqual(second['summary']['amplifier'], {'limit': 200, 'mode': 'notch'})
        itinerary = self.call('itinerary', **{'pass': 'fixture'})
        self.assertEqual([item['amplifier']['limit'] for item in itinerary['deliveries']], [900, 200])
        self.assertEqual([item['played'] for item in itinerary['deliveries']], [True, False])
        self.assertEqual(self.call('fetch', ticket='first'), first)

    def test_start_waits_on_pending_but_meter_reads_raw_remaining(self):
        self.issue(count=1)
        with self.assertRaisesRegex(DeskError, 'awaits playback'):
            self.issue('separate', 1)
        raw = self.call('meter', **{'pass': 'fixture', 'count': 2})
        self.assertEqual(raw['start'], 0)
        self.assertEqual(raw['stop'], 2)
        self.assertEqual(raw['peak'], 20)
        self.assertEqual(raw['preceding_draw'], 0)

    def test_checkpoint_reopens_with_last_heard_sample_and_pending_file(self):
        with TemporaryDirectory() as scratch:
            statefile = Path(scratch) / 'player.json'
            old = self.journal.view()['show']
            self.journal = Journal(statefile)
            with self.journal.transaction() as draft:
                draft['show'] = old
            first = self.issue(count=2)
            self.confirm(first)
            self.journal = Journal(statefile)
            self.assertEqual(self.call('status', **{'pass': 'fixture'})['last'], [0, -4])
            last = self.issue('new', 2)
            self.journal = Journal(statefile)
            self.assertEqual(self.call('fetch', ticket='new'), last)
            self.assertEqual(self.confirm(last)['cursor'], 4)
            view = self.journal.summary()
            self.assertEqual((view['played'], view['pending'], view['wav_bytes']), (4, 0, 104))

    def test_independent_passes_hold_distinct_files_on_same_frozen_source(self):
        self.call('arm', **{'pass': 'other', 'seal': 'tour', 'limit': 1, 'mode': 'notch'})
        first = self.issue('first', 3)
        second = self.issue('small', 3, name='other')
        self.assertEqual(first['seal'], second['seal'])
        self.assertEqual(first['source_digest'], second['source_digest'])
        self.assertNotEqual(first['audio'], second['audio'])
        self.assertEqual(first['start'], second['start'])
        self.confirm(first)
        self.assertEqual(self.call('itinerary', **{'pass': 'other'})['cursor'], 0)
        self.assertFalse(self.call('itinerary', **{'pass': 'other'})['deliveries'][0]['played'])
        self.assertEqual(self.call('fetch', ticket='small')['file'], second['file'])

    def test_audition_tools_preserve_same_seal_and_never_move_cursor(self):
        receipt = self.issue('probe', count=2)
        origin = self.call('origin', seal='tour', start=1, stop=4)
        marks = self.call('marks', seal='tour', marks=[3, 2, 1])
        blocks = self.call('envelope', seal='tour', width=3)
        self.assertEqual(origin['digest'], receipt['source_digest'])
        self.assertEqual(marks['source_digest'], origin['digest'])
        self.assertEqual(blocks['source_digest'], origin['digest'])
        self.assertEqual(marks['marks'][1], {'frame': 2, 'strike': 0, 'texture': 0, 'quiet': True})
        self.assertEqual(origin['gaps'], 1)
        self.assertEqual(blocks['blocks'][-1]['start'], 3)
        cursor = self.call('status', **{'pass': 'fixture'})
        self.assertEqual(cursor['cursor'], 0)
        self.assertEqual(cursor['pending'], 'probe')

    def test_changed_setting_and_duplicate_ack_leave_first_receipt_recoverable(self):
        first = self.issue('early', 1)
        first_wav, _ = unpack(first['audio'])
        self.confirm(first)
        self.call('setting', **{'pass': 'fixture', 'limit': 100})
        second = self.issue('rest', 3)
        serial = self.journal.status()['serial']
        repeated = self.confirm(first)
        self.assertEqual(repeated['confirmation'], 'already played')
        self.assertEqual(repeated['pending'], 'rest')
        self.assertEqual(self.journal.status()['serial'], serial)
        fetched = self.call('fetch', ticket='early')
        recovered, _ = unpack(fetched['audio'])
        self.assertEqual(first_wav, recovered)
        self.assertEqual(second['start'], 1)
        self.assertEqual(self.confirm(second)['cursor'], 4)
