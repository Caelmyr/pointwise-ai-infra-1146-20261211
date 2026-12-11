#!/usr/bin/env python3
"""End-to-end acceptance walkthrough for the CueSpool master->issuance fix.

Drives the real ``python3 -m cuespool`` CLI in fresh subprocesses (so every
"reopen the tool" step reads the persisted journal from disk), exports WAV
files with ``--out`` and independently decodes them with the stdlib wave
module to verify the adjacent two-frame square-sum ceiling.

Part 1: the same trial ingested as (a) one whole sheet and (b) reversed
        micro-batches plus a same-revision resend -> byte-identical WAV,
        cross-sheet +/- cancellation visible in ``origin``/``preview`` and
        WAV readback via ``fetch``.
Part 2: an 8-frame trial whose adjacent windows overload while every single
        frame is feasible; issue+ack the front segment at a high limit, lower
        the limit, reopen the CLI and claim the remainder with the seam
        checked against the executed last frame; fetch the old ticket WAV;
        then exercise the no-legal-continuation waiting result and recovery.

Usage: python3 scripts/acceptance.py [--workdir DIR] [--keep]
Exits non-zero if any evidence check fails.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / 'src'

TRIAL_FRAMES = 8
# Same logical material for both splits.  Frame 0 strike carries two +20000
# records (sheet subtotal +40000) and -20000/-19998 (subtotal -39998): the
# exact merged instruction is +2, while per-sheet clamping used to turn the
# split ingestion into a spurious -1 reverse tap.
TRIAL_ROWS = [
    [0, 'strike', 20000], [0, 'strike', 20000],
    [0, 'strike', -20000], [0, 'strike', -19998],
    [1, 'strike', 120],
    [2, 'texture', -140],
    [3, 'strike', 90], [3, 'texture', 110],
    [4, 'texture', -60], [4, 'strike', 500, True],
    [5, 'strike', 200],
    [6, 'texture', 75],
]
EXPECTED_MASTER = (
    (2, 0), (120, 0), (0, -140), (90, 110),
    (0, -60), (200, 0), (0, 75), (0, 0),
)

# Part 2 beats (square-sum currency): 120 -> draw 14400.  Consecutive 120
# beats make a 28800 window while each frame alone is under a 40000/18000
# ceiling.  Frame 2 is 60 (draw 3600) and is the executed front tail.
BEAT_FRAMES = 8
BEAT_ROWS = [
    [0, 'strike', 120], [1, 'strike', 120], [2, 'strike', 60],
    [3, 'strike', 120], [4, 'strike', 120], [5, 'texture', 80],
    [6, 'strike', 100], [7, 'texture', 100],
]


class CheckFailed(Exception):
    pass


def say(text=''):
    print(text, flush=True)


def check(condition, label, detail=''):
    if condition:
        say(f'  [PASS] {label}')
    else:
        say(f'  [FAIL] {label} {detail}')
        raise CheckFailed(f'{label} {detail}')


def run_cli(journal, action, request=None, out=None, expect_code=0, cwd=None, extra=None):
    cmd = [sys.executable, '-m', 'cuespool', '--journal', str(journal), action]
    if request is not None:
        cmd.append(request if isinstance(request, str) and request.startswith('@')
                   else json.dumps(request, separators=(',', ':')))
    if out is not None:
        cmd += ['--out', str(out)]
    if extra:
        cmd.extend(str(token) for token in extra)
    env = {**os.environ, 'PYTHONPATH': str(SRC), 'PYTHONDONTWRITEBYTECODE': '1'}
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env,
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != expect_code:
        raise CheckFailed(
            f'CLI {action} expected exit {expect_code} got {proc.returncode}\n'
            f'CMD: {" ".join(cmd)}\nSTDOUT: {proc.stdout[-2000:]}\nSTDERR: {proc.stderr[-2000:]}')
    payload = None
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {'_raw': proc.stdout}
    return proc, payload


def write_request(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    return '@' + str(path)


def read_wav(path):
    with wave.open(str(path), 'rb') as wav:
        assert wav.getnchannels() == 2 and wav.getsampwidth() == 2 and wav.getframerate() == 8000
        raw = wav.readframes(wav.getnframes())
    return tuple(struct.iter_unpack('<hh', raw))


def draw(frame):
    return frame[0] ** 2 + frame[1] ** 2


def windows(pcm, predecessor=(0, 0)):
    out, previous = [], draw(predecessor)
    for frame in pcm:
        load = draw(frame)
        out.append(previous + load)
        previous = load
    return out


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def part_one(work):
    say('\n=== Part 1: same trial, two splits, real CLI to WAV ===')
    evidence = {}

    # ---- Split A: one whole sheet, @file request -------------------------
    whole_dir = work / 'whole'
    whole_dir.mkdir(parents=True, exist_ok=True)
    journal_a = whole_dir / 'show.json'
    whole_req = whole_dir / 'whole.json'
    write_request(whole_req, {'name': 'trial', 'revision': 1, 'rows': TRIAL_ROWS})
    run_cli(journal_a, 'open', {'show': 'cancel-trial', 'frames': TRIAL_FRAMES})
    _, sheet_a = run_cli(journal_a, 'sheet', '@' + str(whole_req))
    check(sheet_a['status'] == 'accepted', 'whole sheet accepted', str(sheet_a))
    _, sheet_a_retry = run_cli(journal_a, 'sheet', '@' + str(whole_req))
    check(sheet_a_retry['status'] == 'retry', 'identical whole-sheet resend is a retry',
          str(sheet_a_retry))
    _, seal_a = run_cli(journal_a, 'seal', {'seal': 'main'})
    run_cli(journal_a, 'arm', {'pass': 'hall', 'seal': 'main', 'limit': 100000})
    wav_a = whole_dir / 'opening.wav'
    _, receipt_a = run_cli(journal_a, 'emit',
                            {'pass': 'hall', 'ticket': 'opening', 'count': TRIAL_FRAMES},
                            out=wav_a)
    run_cli(journal_a, 'decode', extra=[str(wav_a)])  # controller-side decode
    _, ack_a = run_cli(journal_a, 'ack',
                       {'pass': 'hall', 'ticket': 'opening', 'sha256': receipt_a['file']['sha256']})
    _, origin_a = run_cli(journal_a, 'origin', {'seal': 'main', 'start': 0, 'stop': 1})
    _, preview_a = run_cli(journal_a, 'preview', {'seal': 'main', 'start': 0, 'stop': 1})
    _, fetch_a = run_cli(journal_a, 'fetch', {'ticket': 'opening'})

    # ---- Split B: reversed micro-batches + reversed retry/resend ----------
    micro_dir = work / 'micro'
    micro_dir.mkdir(parents=True, exist_ok=True)
    journal_b = micro_dir / 'show.json'
    run_cli(journal_b, 'open', {'show': 'cancel-trial-micro', 'frames': TRIAL_FRAMES})
    batches = [list(batch) for batch in
               (list(reversed(TRIAL_ROWS))[i:i + 2] for i in range(0, len(TRIAL_ROWS), 2))]
    batch_paths = []
    for index, rows in enumerate(batches):
        req = micro_dir / f'batch-{index:02d}.json'
        write_request(req, {'name': f'batch-{index:02d}', 'revision': 1, 'rows': rows})
        batch_paths.append(req)
        _, reply = run_cli(journal_b, 'sheet', '@' + str(req))
        check(reply['status'] == 'accepted', f'micro batch {index:02d} accepted', str(reply))
    # Same revision, rows reversed inside the batch -> canonical retry rule.
    retry_req = micro_dir / 'batch-04-reversed.json'
    retry_rows = [list(row) for row in reversed(batches[4])]
    write_request(retry_req, {'name': 'batch-04', 'revision': 1, 'rows': retry_rows})
    _, retry_reply = run_cli(journal_b, 'sheet', '@' + str(retry_req))
    check(retry_reply['status'] == 'retry', 'same-revision reordered resend is a retry', str(retry_reply))
    run_cli(journal_b, 'seal', {'seal': 'main'})
    run_cli(journal_b, 'arm', {'pass': 'hall', 'seal': 'main', 'limit': 100000})
    wav_b = micro_dir / 'opening.wav'
    emit_req = {'pass': 'hall', 'ticket': 'opening', 'count': TRIAL_FRAMES}
    _, receipt_b = run_cli(journal_b, 'emit', emit_req, out=wav_b)
    # Re-send the identical emit while the file is outstanding: byte-identical
    # stored receipt and no new serial commit.
    _, receipt_b_retry = run_cli(journal_b, 'emit', emit_req)
    check(receipt_b_retry == receipt_b, 'duplicate emit returns the identical receipt')
    run_cli(journal_b, 'decode', extra=[str(wav_b)])
    run_cli(journal_b, 'ack',
            {'pass': 'hall', 'ticket': 'opening', 'sha256': receipt_b['file']['sha256']})
    _, origin_b = run_cli(journal_b, 'origin', {'seal': 'main', 'start': 0, 'stop': 1})
    _, preview_b = run_cli(journal_b, 'preview', {'seal': 'main', 'start': 0, 'stop': 1})
    _, fetch_b = run_cli(journal_b, 'fetch', {'ticket': 'opening'})

    # ---- Cross-checks -----------------------------------------------------
    pcm_a, pcm_b = read_wav(wav_a), read_wav(wav_b)
    hash_a, hash_b = sha256_file(wav_a), sha256_file(wav_b)
    say(f'  whole WAV sha256: {hash_a}')
    say(f'  micro  WAV sha256: {hash_b}')
    check(pcm_a == EXPECTED_MASTER, 'whole WAV equals exact merged master (net +2 tap at frame 0)', str(pcm_a))
    check(pcm_b == EXPECTED_MASTER, 'micro-batch/reversed WAV equals the same master', str(pcm_b))
    check(hash_a == hash_b == receipt_a['file']['sha256'] == receipt_b['file']['sha256'],
          'both splits issue byte-identical WAV and receipt digests')
    check(preview_a['frames'] == [[2, 0]], 'whole preview frame 0 is the cancelled residual [2,0]', str(preview_a['frames']))
    check(preview_b['frames'] == [[2, 0]], 'micro preview frame 0 is [2,0]', str(preview_b['frames']))

    signed_b = {item['sheet']: item['signed']['strike'] for item in origin_b['sources']}
    say(f'  micro origin frame 0 sheet strike subtotals: {signed_b}')
    check(signed_b.get('batch-05') == 40000 and signed_b.get('batch-04') == -39998,
          'per-order over-range subtotals +40000 / -39998 are both recorded')
    check(sum(signed_b.values()) == 2, 'cancelling sheet subtotals merge to +2', str(signed_b))
    signed_a = {item['sheet']: item['signed']['strike'] for item in origin_a['sources']}
    check(signed_a == {'trial': 2}, 'whole-sheet origin keeps the same +2 raw instruction', str(signed_a))

    check(base64.b64decode(fetch_a['audio']) == wav_a.read_bytes(), 'fetch recovers whole ticket WAV bytes')
    check(base64.b64decode(fetch_b['audio']) == wav_b.read_bytes(), 'fetch recovers micro ticket WAV bytes')
    check(ack_a['cursor'] == TRIAL_FRAMES and ack_a['last'] == [0, 0], 'whole flow confirms full position')
    evidence['part1'] = {'whole_sha': hash_a, 'micro_sha': hash_b,
                         'origin_micro': signed_b,
                         'receipt_a_tradeoff': receipt_a['summary']['tradeoff']['message']}
    return evidence


def part_two(work):
    say('\n=== Part 2: adjacent-window overload, limit cut, seam reopen, waiting ===')
    seam_dir = work / 'seam'
    seam_dir.mkdir(parents=True, exist_ok=True)
    journal = seam_dir / 'show.json'
    beats_req = seam_dir / 'beats.json'
    write_request(beats_req, {'name': 'beats', 'revision': 1, 'rows': BEAT_ROWS})

    run_cli(journal, 'open', {'show': 'seam-trial', 'frames': BEAT_FRAMES})
    _, sheet_reply = run_cli(journal, 'sheet', '@' + str(beats_req))
    check(sheet_reply['status'] == 'accepted', 'beats sheet accepted')
    run_cli(journal, 'seal', {'seal': 'main'})
    run_cli(journal, 'arm', {'pass': 'hall', 'seal': 'main', 'limit': 40000})

    front_wav = seam_dir / 'front.wav'
    _, front = run_cli(journal, 'emit',
                       {'pass': 'hall', 'ticket': 'front', 'count': 3}, out=front_wav)
    front_pcm = read_wav(front_wav)
    front_windows = windows(front_pcm)
    say(f'  front gears {front["summary"]["strike_steps"]} WAV {front_pcm} windows {front_windows}')
    check(front_pcm == ((120, 0), (120, 0), (60, 0)), 'front segment issued at full gear')
    check(all(w <= 40000 for w in front_windows), 'front windows respect the high limit', str(front_windows))
    check(front['summary']['tradeoff']['affected_range'] is None, 'front needs no attenuation')

    run_cli(journal, 'ack', {'pass': 'hall', 'ticket': 'front',
                             'sha256': front['file']['sha256']})
    _, status_after_ack = run_cli(journal, 'status', {'pass': 'hall'})
    check((status_after_ack['cursor'], status_after_ack['last']) == (3, [60, 0]),
          'front confirmation persists cursor 3 and real last WAV frame [60,0]',
          str((status_after_ack['cursor'], status_after_ack['last'])))

    # Lower the shared ceiling after execution and before claiming the rest.
    _, setting = run_cli(journal, 'setting', {'pass': 'hall', 'limit': 18000})
    check(setting['amplifier'] == {'limit': 18000, 'mode': 'balanced'}, 'limit lowered to 18000')

    # A brand-new CLI process reopens the tool from the journal file.
    _, reopened = run_cli(journal, 'status', {'pass': 'hall'})
    check(reopened['cursor'] == 3 and reopened['last'] == [60, 0]
          and reopened['amplifier']['limit'] == 18000,
          'reopened CLI reads confirmed position and new limit')

    rest_wav = seam_dir / 'rest.wav'
    _, rest = run_cli(journal, 'emit',
                      {'pass': 'hall', 'ticket': 'rest', 'count': 3}, out=rest_wav)
    rest_pcm = read_wav(rest_wav)
    rest_windows = windows(rest_pcm, predecessor=(60, 0))
    seam_window = draw(front_pcm[-1]) + draw(rest_pcm[0])
    say(f'  rest  gears {rest["summary"]["strike_steps"]} WAV {rest_pcm}')
    say(f'  seam window (front last {front_pcm[-1]} + rest first {rest_pcm[0]}) = {seam_window}')
    say(f'  rest windows incl. seam: {rest_windows}')
    say(f'  tradeoff: {rest["summary"]["tradeoff"]["message"]}')
    check(rest_pcm == ((120, 0), (60, 0), (0, 80)),
          'remainder tradeoff is gears 1, 1/2, 1 (frame 4 halved to protect neighbours)',
          str(rest_pcm))
    check(tuple(rest['summary']['windows']) == (18000, 18000, 10000),
          'receipt WAV-measured windows are [18000,18000,10000]', str(rest['summary']['windows']))
    check(seam_window == 18000 and all(w <= 18000 for w in rest_windows),
          'first seam window and every remainder window obey the new limit from the WAV')
    affected = rest['summary']['tradeoff']['attenuated_frames']
    check([item['frame'] for item in affected] == [4]
          and affected[0]['gain'] == '1/2' and affected[0]['emitted'] == [60, 0],
          'receipt names the sole affected beat (absolute frame 4, gain 1/2)')
    check(rest['summary']['tradeoff']['stopped_frames'] == [], 'no beat had to be fully stopped')
    check(rest['start'] == 3 and rest['stop'] == 6 and len(rest_pcm) == 3,
          'frame count and absolute timeline preserved (no deletion/retiming)')

    # Old ticket WAV must still come back byte-for-byte from the original票.
    _, fetch_front = run_cli(journal, 'fetch', {'ticket': 'front'})
    check(base64.b64decode(fetch_front['audio']) == front_wav.read_bytes(),
          'old front WAV recovered by original ticket after limit change')
    check(fetch_front['file']['sha256'] == sha256_file(front_wav),
          'old front receipt digest still matches the exported WAV')
    proc_decode, _ = run_cli(journal, 'decode', extra=[str(front_wav)])
    check(json.loads(proc_decode.stdout)['samples'] == [[120, 0], [120, 0], [60, 0]],
          'CLI decode reads the old WAV without the journal')

    run_cli(journal, 'ack', {'pass': 'hall', 'ticket': 'rest',
                             'sha256': rest['file']['sha256']})
    _, status_rest = run_cli(journal, 'status', {'pass': 'hall'})
    check((status_rest['cursor'], status_rest['last']) == (6, [0, 80]),
          'rest confirmation advances cursor to 6 with last WAV frame [0,80]')

    # ---- No legal continuation under an even lower ceiling ---------------
    run_cli(journal, 'setting', {'pass': 'hall', 'limit': 5000})
    _, ledger_before = run_cli(journal, 'ledger', {})
    serial_before = ledger_before['serial']
    waiting_proc, waiting_out = run_cli(
        journal, 'emit', {'pass': 'hall', 'ticket': 'tail', 'count': 2}, expect_code=2)
    stderr = waiting_proc.stderr
    say(f'  waiting CLI exit=2 stderr: {stderr.strip().splitlines()[-1] if stderr.strip() else ""}')
    check('waiting' in stderr and '6400' in stderr and '5000' in stderr,
          'infeasible continuation gives an explicit waiting result with seam evidence')
    _, status_wait = run_cli(journal, 'status', {'pass': 'hall'})
    check(status_wait['cursor'] == 6 and status_wait['pending'] is None
          and status_wait['last'] == [0, 80] and status_wait['amplifier']['limit'] == 5000,
          'waiting keeps confirmed position, pending slot and checkpoint intact')
    _, ledger_after = run_cli(journal, 'ledger', {})
    check(ledger_after['serial'] == serial_before
          and ledger_after['tickets'] == ['front', 'rest'],
          'failed waiting emit commits no serial and no new ticket/cursor advance')
    _, fetch_rest = run_cli(journal, 'fetch', {'ticket': 'rest'})
    check(base64.b64decode(fetch_rest['audio']) == rest_wav.read_bytes(),
          'rest WAV still recoverable while the tail is waiting')

    # ---- Recovery: raise the limit and claim the preserved tail ----------
    run_cli(journal, 'setting', {'pass': 'hall', 'limit': 30000})
    tail_wav = seam_dir / 'tail.wav'
    _, tail = run_cli(journal, 'emit',
                       {'pass': 'hall', 'ticket': 'tail', 'count': 2}, out=tail_wav)
    tail_pcm = read_wav(tail_wav)
    tail_windows = windows(tail_pcm, predecessor=(0, 80))
    say(f'  tail WAV {tail_pcm} windows incl. seam {tail_windows}')
    check(tail_pcm == ((100, 0), (0, 100)) and all(w <= 30000 for w in tail_windows),
          'after raising the limit the preserved tail issues legally at full gear')
    run_cli(journal, 'ack', {'pass': 'hall', 'ticket': 'tail',
                             'sha256': tail['file']['sha256']})
    _, final_status = run_cli(journal, 'status', {'pass': 'hall'})
    check(final_status['cursor'] == BEAT_FRAMES, 'pass reaches full booked duration')

    return {'part2': {
        'front_sha': sha256_file(front_wav), 'rest_sha': sha256_file(rest_wav),
        'front_windows': front_windows, 'rest_windows_incl_seam': rest_windows,
        'seam_window': seam_window,
        'rest_tradeoff': rest['summary']['tradeoff']['message'],
        'waiting_message': stderr.strip(),
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workdir', default='/tmp/cuespool-acceptance')
    parser.add_argument('--keep', action='store_true', help='keep workdir (default: clean it)')
    args = parser.parse_args()

    work = Path(args.workdir)
    if work.exists() and not args.keep:
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    say(f'CueSpool acceptance walkthrough; artifacts under {work}')
    say(f'CLI source: {SRC} (python {sys.version.split()[0]})')

    evidence = {}
    try:
        evidence.update(part_one(work))
        evidence.update(part_two(work))
    except CheckFailed as exc:
        (work / 'evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2),
                                            encoding='utf-8')
        say(f'\nACCEPTANCE FAILED: {exc}')
        return 1
    (work / 'evidence.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2),
                                        encoding='utf-8')
    say('\n=== ALL ACCEPTANCE CHECKS PASSED ===')
    say(f'Evidence report: {work / "evidence.json"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
