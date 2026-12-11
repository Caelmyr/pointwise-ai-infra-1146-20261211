import base64
from pathlib import Path
from tempfile import NamedTemporaryFile

from .contracts import MAX_BYTES, MediaError
from .wav import channel_rms, decode, encode


__all__ = ['decode', 'encode', 'describe', 'export', 'open_file', 'listen', 'portable', 'unpack']


def export(blob, destination):
    audio = decode(blob)
    path = Path(destination)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix='.wav.part', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(blob)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return audio.info()


def open_file(path):
    with Path(path).open('rb') as handle:
        blob = handle.read(MAX_BYTES + 1)
    return decode(blob)


def portable(pcm):
    blob = encode(pcm)
    return base64.b64encode(blob).decode('ascii'), decode(blob).info()


def unpack(text, expected=None):
    if not isinstance(text, str) or len(text) > (MAX_BYTES + 2) // 3 * 4:
        raise MediaError('invalid audio envelope')
    try:
        blob = base64.b64decode(text, validate=True)
    except (ValueError, TypeError) as exc:
        raise MediaError('invalid audio envelope') from exc
    audio = decode(blob)
    if expected is not None and audio.sha256 != expected:
        raise MediaError('audio does not match its receipt')
    return audio, blob


def listen(audio, start=0, stop=None):
    frames = audio.selected(start, len(audio.pcm) if stop is None else stop)
    return {**audio.info(), 'start': start, 'samples': [list(row) for row in frames]}


def describe(audio):
    energies = [0, 0]
    peaks = [0, 0]
    for frame in audio.pcm:
        for index, value in enumerate(frame):
            energies[index] += value * value
            peaks[index] = max(peaks[index], abs(value))
    return {**audio.info(), 'energy': energies, 'peak': peaks, 'rms_floor': channel_rms(audio)}


def verify_receipt(receipt):
    if not isinstance(receipt, dict) or not isinstance(receipt.get('file'), dict):
        raise MediaError('invalid playback receipt')
    recorded = receipt['file']
    audio, blob = unpack(receipt.get('audio'), recorded.get('sha256'))
    if any(recorded.get(key) != value for key, value in audio.info().items()):
        raise MediaError('receipt file metadata mismatch')
    start = receipt.get('start')
    stop = receipt.get('stop')
    if type(start) is not int or type(stop) is not int or start < 0 or stop - start != len(audio.pcm):
        raise MediaError('receipt range does not match its audio')
    return audio, blob


def handover(audio, signed_digest, count):
    if audio.sha256 != signed_digest:
        raise MediaError('player received different audio')
    if type(count) is not int or count != len(audio.pcm) or not count:
        raise MediaError('player must confirm the whole nonempty file')
    return {'sha256': audio.sha256, 'played': count, 'last': list(audio.pcm[-1])}


def preview_file(path, start, stop):
    audio = open_file(path)
    heard = listen(audio, start, stop)
    levels = describe(audio)
    heard['file_levels'] = {'energy': levels['energy'], 'peak': levels['peak']}
    return heard


def compare_files(existing, candidate):
    before, after = open_file(existing), open_file(candidate)
    changed = 0
    first = None
    for offset, (left, right) in enumerate(zip(before.pcm, after.pcm)):
        if left != right:
            if first is None:
                first = offset
            changed += 1
    fringe = abs(len(before.pcm) - len(after.pcm))
    if fringe and first is None:
        first = min(len(before.pcm), len(after.pcm))
    return {'left': before.info(), 'right': after.info(), 'matching': before.sha256 == after.sha256,
            'changed_frames': changed + fringe, 'first_change': first, 'length_difference': fringe}
