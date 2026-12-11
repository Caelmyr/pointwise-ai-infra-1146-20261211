from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .contracts import JournalError, VERSION, blank


def verify(value):
    if not isinstance(value, dict) or value.get('format') != VERSION:
        raise JournalError('unsupported spool journal format')
    serial = value.get('serial')
    show = value.get('show')
    if type(serial) is not int or serial < 0:
        raise JournalError('invalid journal serial')
    if show is not None:
        if not isinstance(show, dict) or not isinstance(show.get('name'), str):
            raise JournalError('invalid show record')
        for key in ('sheets', 'passes', 'tickets'):
            if not isinstance(show.get(key), dict):
                raise JournalError(f'invalid show {key}')
    if show is not None:
        validate_passes(show)
    return value


def read(address):
    try:
        text = address.file.read_text(encoding='utf-8')
        return verify(json.loads(text))
    except FileNotFoundError:
        return blank()
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise JournalError('journal is not valid JSON') from exc


def write(address, state):
    verify(state)
    name = None
    try:
        with NamedTemporaryFile(dir=address.file.parent, suffix='.spool.part', delete=False,
                                mode='w', encoding='utf-8') as handle:
            name = Path(handle.name)
            json.dump(state, handle, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        name.replace(address.file)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)


@contextmanager
def locked(address):
    with address.lock.open('a+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def validate_passes(show):
    if not isinstance(show.get('seals'), dict):
        raise JournalError('invalid show seals')
    frames = show.get('frames')
    if type(frames) is not int or frames < 1:
        raise JournalError('invalid show duration')
    known = show['tickets']
    for name, card in show['passes'].items():
        if not isinstance(card, dict) or card.get('pass') != name:
            raise JournalError('malformed playout pass')
        cursor = card.get('cursor')
        length = card.get('length')
        if type(cursor) is not int or type(length) is not int or not 0 <= cursor <= length == frames:
            raise JournalError('invalid playback checkpoint cursor')
        last = card.get('last')
        if (not isinstance(last, list) or len(last) != 2 or
                any(type(v) is not int or not -32768 <= v <= 32767 for v in last)):
            raise JournalError('invalid playback checkpoint sample')
        seal = card.get('seal')
        if not isinstance(seal, str) or seal not in show['seals']:
            raise JournalError('playout seal no longer exists')
        stamp = show['seals'][seal]
        if not isinstance(stamp, dict) or stamp.get('digest') != card.get('digest'):
            raise JournalError('playout seal disagrees with checkpoint')
        pending = card.get('pending')
        if pending is not None:
            if not isinstance(pending, str):
                raise JournalError('invalid outstanding playback ticket')
            entry = known.get(pending)
            if not isinstance(entry, dict) or entry.get('pass') != name or entry.get('start') != cursor:
                raise JournalError('invalid outstanding playback ticket')
            pending_stop = entry.get('stop')
            if type(pending_stop) is not int or not cursor < pending_stop <= length:
                raise JournalError('outstanding playback range outside the pass')
            if entry.get('source_digest') != card.get('digest'):
                raise JournalError('outstanding playback uses a different render seal')
        history = card.get('history')
        if not isinstance(history, list):
            raise JournalError('invalid playout history')
        position = 0
        if pending in history:
            raise JournalError('outstanding ticket already appears in playback history')
        for played in history:
            if not isinstance(played, str):
                raise JournalError('invalid playout history ticket')
            entry = known.get(played)
            if not isinstance(entry, dict) or entry.get('pass') != name or entry.get('start') != position:
                raise JournalError('playout history has a gap')
            stop = entry.get('stop')
            if type(stop) is not int or not position < stop <= length:
                raise JournalError('invalid playout history stop')
            position = stop
        if position != cursor:
            raise JournalError('playout checkpoint disagrees with history')
