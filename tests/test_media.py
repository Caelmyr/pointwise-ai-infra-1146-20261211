from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from cuespool.media.contracts import MediaError
from cuespool.media.service import (compare_files, decode, describe, encode, export, handover,
                                    open_file, portable, preview_file, unpack, verify_receipt)


class TestMedia(unittest.TestCase):
    def test_signed_native_bytes_and_sha(self):
        wave = encode(((-32768, 32767), (-17, 16)))
        self.assertEqual(wave[-8:], pack('<hhhh', -32768, 32767, -17, 16))
        audio = decode(wave)
        self.assertEqual(audio.pcm, ((-32768, 32767), (-17, 16)))
        self.assertEqual(audio.sha256, sha256(wave).hexdigest())
        self.assertEqual(audio.info()['rate'], 8000)

    def test_partial_wav_rejected_before_playback(self):
        wave = encode(((1, 2), (3, 4)))
        for data in (wave[:-1], wave[:32], wave + b'pad'):
            with self.subTest(length=len(data)), self.assertRaises(MediaError):
                decode(data)

    def test_file_metadata_is_bound_to_receipt_range(self):
        text, metadata = portable(((1, 2),))
        record = {'audio': text, 'file': metadata, 'start': 7, 'stop': 8}
        audio, _ = verify_receipt(record)
        self.assertEqual(audio.pcm, ((1, 2),))
        with self.assertRaisesRegex(MediaError, 'range'):
            verify_receipt({**record, 'stop': 10})
        with self.assertRaisesRegex(MediaError, 'metadata'):
            verify_receipt({**record, 'file': {**metadata, 'rate': 16000}})

    def test_receipt_not_playable_on_wrong_digest_or_partial_ack(self):
        text, _ = portable(((-8, 4), (4, 4)))
        audio, _ = unpack(text)
        for key, count in [('bad', 2), (audio.sha256, 1)]:
            with self.subTest(count=count), self.assertRaises(MediaError):
                handover(audio, key, count)
        with self.assertRaises(MediaError):
            unpack('\\')
        self.assertEqual(handover(audio, audio.sha256, 2)['last'], [4, 4])

    def test_compare_reads_tail_and_keeps_local_file_addresses(self):
        with TemporaryDirectory() as scratch:
            old, new = [Path(scratch) / f'{name}.wav' for name in ('old', 'new')]
            metadata = export(encode(((3, 0), (-4, 1))), old)
            export(encode(((3, 0), (-4, 1), (8, 6))), new)
            self.assertEqual(open_file(old).info(), metadata)
            diff = compare_files(old, new)
            self.assertEqual((diff['first_change'], diff['changed_frames'], diff['length_difference']), (2, 1, 1))
            clip = preview_file(new, 1, 2)
            self.assertEqual(clip['samples'], [[-4, 1]])
            self.assertEqual(clip['file_levels']['peak'], [8, 6])

    def test_meter_handles_silence_and_reports_rms_floor(self):
        self.assertEqual(describe(decode(encode(())))['rms_floor'], [0, 0])
        report = describe(decode(encode(((-2, 6), (0, 8)))))
        self.assertEqual(report['energy'], [4, 100])
        self.assertEqual(report['rms_floor'], [1, 7])

    def test_compare_same_length_reports_first_changed_frame_by_index(self):
        with TemporaryDirectory() as scratch:
            before = Path(scratch) / 'before.wav'
            after = Path(scratch) / 'after.wav'
            one = ((3, -1), (0, 0), (9, 2), (-2, 7))
            two = ((3, -1), (0, 2), (9, 2), (-3, 7))
            export(encode(one), before)
            export(encode(two), after)
            equal = compare_files(before, before)
            self.assertTrue(equal['matching'])
            self.assertIsNone(equal['first_change'])
            changed = compare_files(before, after)
            self.assertFalse(changed['matching'])
            self.assertEqual(changed['length_difference'], 0)
            self.assertEqual((changed['first_change'], changed['changed_frames']), (1, 2))

    def test_bad_export_leaves_preexisting_file_and_no_temporary_copy(self):
        with TemporaryDirectory() as scratch:
            pending = Path(scratch) / 'ticket.wav'
            intact = encode(((8, -6), (2, -3)))
            export(intact, pending)
            with self.assertRaises(MediaError):
                export(encode(((2, 2),))[:-1], pending)
            self.assertEqual(pending.read_bytes(), intact)
            self.assertEqual([p.name for p in Path(scratch).iterdir()], ['ticket.wav'])
            for start, stop in [(1, 3), (2, 1), (False, 1)]:
                with self.subTest(start=start, stop=stop), self.assertRaises(MediaError):
                    preview_file(pending, start, stop)
            info = preview_file(pending, 2, 2)
            self.assertEqual(info['samples'], [])
            self.assertEqual(info['file_levels']['energy'], [68, 45])

    def test_wrong_wav_layout_cannot_be_promoted_to_a_receipt(self):
        from io import BytesIO
        import wave

        buffer = BytesIO()
        with wave.open(buffer, 'wb') as writer:
            writer.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            writer.writeframes(pack('<hh', 6, -3))
        with self.assertRaisesRegex(MediaError, 'signed stereo'):
            decode(buffer.getvalue())
        original = encode(((6, -3),))
        with self.assertRaisesRegex(MediaError, 'signed stereo'):
            decode(original[:24] + (16000).to_bytes(4, 'little') + original[28:])
