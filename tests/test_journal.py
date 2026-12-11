from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from cuespool.journal.contracts import JournalError
from cuespool.journal.service import Journal
from cuespool.gateway.http import perform


class TestJournal(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'desk.json'
        self.journal = Journal(self.path)

    def test_open_creates_nonempty_snapshot_reopened_independently(self):
        self.assertEqual(self.journal.check()['serial'], 0)
        perform(self.journal, 'open', {'show': 'gallery', 'frames': 2})
        reopened = Journal(self.path)
        self.assertEqual(reopened.check(), {'present': True, 'persistent': True, 'serial': 1,
                                           'show': 'gallery', 'sheets': 0, 'passes': 0, 'files': 0})
        self.assertEqual(reopened.view()['show']['frames'], 2)

    def test_transaction_exception_preserves_previous_bytes(self):
        perform(self.journal, 'open', {'show': 'gallery', 'frames': 2})
        saved = self.path.read_bytes()
        with self.assertRaises(RuntimeError), self.journal.transaction() as proposed:
            proposed['show']['frames'] = 8
            raise RuntimeError('discard')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_competing_writers_keep_both_sheets_and_commit_serial(self):
        perform(self.journal, 'open', {'show': 'gallery', 'frames': 2})
        def work(name):
            return perform(Journal(self.path), 'sheet', {'name': name, 'revision': 1, 'rows': [[1, 'strike', 8]]})
        with ThreadPoolExecutor(max_workers=2) as workers:
            answers = list(workers.map(work, ('east', 'west')))
        self.assertEqual([row['status'] for row in answers], ['accepted'] * 2)
        self.assertEqual(set(self.journal.view()['show']['sheets']), {'east', 'west'})
        self.assertEqual(self.journal.check()['serial'], 3)

    def test_invalid_json_and_future_format_do_not_mutate_journal(self):
        for content in ('{"serial":', '{"format":2,"serial":0,"show":null}'):
            self.path.write_text(content)
            with self.subTest(content=content), self.assertRaises(JournalError):
                perform(self.journal, 'open', {'show': 'gallery', 'frames': 2})
            self.assertEqual(self.path.read_text(), content)

    def test_memory_view_is_detached_and_reads_do_not_advance_serial(self):
        memory = Journal()
        with memory.transaction() as model:
            model['show'] = {'name': 'tryout'}
        memory.view()['show']['name'] = 'edit outside transaction'
        self.assertEqual(memory.view()['show']['name'], 'tryout')
        with memory.transaction():
            pass
        self.assertEqual(memory.status()['serial'], 1)

    def test_checkpoint_cursor_conflicting_with_history_rejected_on_open(self):
        for action, data in [('open', {'show': 'walk', 'frames': 2}),
                             ('seal', {'seal': 'main'}),
                             ('arm', {'pass': 'morning', 'seal': 'main', 'limit': 20})]:
            perform(self.journal, action, data)
        broken = self.journal.view()
        broken['show']['passes']['morning']['cursor'] = 1
        self.path.write_text(json.dumps(broken))
        with self.assertRaisesRegex(JournalError, 'disagrees with history'):
            Journal(self.path).view()

    def test_file_summary_groups_played_pending_and_booked_durations(self):
        def call(action, payload):
            return perform(self.journal, action, payload)
        call('open', {'show': 'walk', 'frames': 3})
        call('seal', {'seal': 'a'})
        for name in ('open', 'quiet', 'waiting'):
            call('arm', {'pass': name, 'seal': 'a', 'limit': 65})
        heard = call('emit', {'pass': 'quiet', 'ticket': 'heard', 'count': 2})
        call('ack', {'pass': 'quiet', 'ticket': 'heard', 'sha256': heard['file']['sha256']})
        first = call('emit', {'pass': 'open', 'ticket': 'waiting', 'count': 1})
        summary = Journal(self.path).summary()
        self.assertEqual(summary['sealed'], 1)
        self.assertEqual(summary['played'], 2)
        self.assertEqual(summary['pending'], 1)
        self.assertEqual(summary['frames_booked'], 9)
        self.assertEqual(summary['wav_bytes'], heard['file']['size'] + first['file']['size'])

    def test_returned_memory_receipt_has_no_write_alias(self):
        journal = Journal()
        perform(journal, 'open', {'show': 'alias', 'frames': 2})
        perform(journal, 'seal', {'seal': 'cover'})
        returned = perform(journal, 'arm', {'pass': 'north', 'seal': 'cover', 'limit': 5})
        returned['amplifier']['limit'] = 100
        returned['history'].append('injected')
        fresh = perform(journal, 'status', {'pass': 'north'})
        self.assertEqual(fresh['amplifier']['limit'], 5)
        self.assertEqual(fresh['history'], [])
        self.assertEqual(journal.summary()['serial'], 3)

    def test_outstanding_file_reopens_only_with_its_own_source_and_extent(self):
        def call(action, data):
            return perform(self.journal, action, data)
        call('open', {'show': 'walk', 'frames': 3})
        call('seal', {'seal': 'original'})
        call('arm', {'pass': 'east', 'seal': 'original', 'limit': 88})
        call('emit', {'pass': 'east', 'ticket': 'opening', 'count': 2})
        good = self.path.read_text()
        for patch, issue in [({'stop': 5}, 'outside the pass'),
                             ({'source_digest': 'bad'}, 'different render seal')]:
            with self.subTest(patch=patch):
                stale = json.loads(good)
                stale['show']['tickets']['opening'].update(patch)
                self.path.write_text(json.dumps(stale))
                with self.assertRaisesRegex(JournalError, issue):
                    Journal(self.path).view()
        self.path.write_text(good)
        self.assertEqual(Journal(self.path).view()['show']['passes']['east']['pending'], 'opening')
