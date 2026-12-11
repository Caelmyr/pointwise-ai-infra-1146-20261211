import hashlib
from io import BytesIO
from struct import error, iter_unpack, pack
import wave

from .contracts import Audio, CHANNELS, MAX_BYTES, MediaError, RATE, WIDTH


def encode(pcm):
    if len(pcm) * WIDTH * CHANNELS + 44 > MAX_BYTES:
        raise MediaError('audio duration exceeds spool limit')
    target = BytesIO()
    try:
        with wave.open(target, 'wb') as out:
            out.setparams((CHANNELS, WIDTH, RATE, 0, 'NONE', 'not compressed'))
            out.writeframes(b''.join(pack('<hh', *frame) for frame in pcm))
    except (error, TypeError) as exc:
        raise MediaError('invalid signed stereo frame') from exc
    return target.getvalue()


def decode(blob):
    if type(blob) is not bytes or len(blob) > MAX_BYTES:
        raise MediaError('invalid WAV size')
    try:
        with wave.open(BytesIO(blob), 'rb') as source:
            actual = (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype())
            if actual != (CHANNELS, WIDTH, RATE, 'NONE'):
                raise MediaError('expected signed stereo PCM at 8000 Hz')
            declared = source.getnframes()
            raw = source.readframes(declared)
    except (wave.Error, EOFError, error) as exc:
        raise MediaError('invalid WAV input') from exc
    if len(raw) != declared * WIDTH * CHANNELS:
        raise MediaError('WAV ended before its declared frames')
    pcm = tuple(iter_unpack('<hh', raw))
    if encode(pcm) != blob:
        raise MediaError('expected a native spool WAV file')
    return Audio(pcm, hashlib.sha256(blob).hexdigest(), len(blob))


def channel_rms(audio):
    from math import isqrt

    totals = [0, 0]
    for left, right in audio.pcm:
        totals[0] += left * left
        totals[1] += right * right
    count = len(audio.pcm)
    if count == 0:
        return [0, 0]
    return [isqrt(total // count) for total in totals]
