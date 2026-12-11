from collections import Counter
import hashlib
import json

from .contracts import MAX_ROWS, SourceError
from .intake import accept, canonical_rows, parse_sheet


def receive(sheets, payload, frames):
    sheet = parse_sheet(payload, frames)
    prior = sheets.get(sheet.name)
    count = sum(len(item['rows']) for item in sheets.values())
    if prior is None or prior['revision'] < sheet.revision:
        prior_rows = len(prior['rows']) if prior else 0
        if count - prior_rows + len(sheet.rows) > MAX_ROWS:
            raise SourceError('render batch row limit reached')
    status = accept(sheets, sheet, frames)
    return {'status': status, 'sheet': sheet.name, 'revision': sheet.revision,
            'rows': len(sheet.rows)}


def freeze(sheets, frames):
    ordered = []
    for key in sorted(sheets):
        sheet = parse_sheet(sheets[key], frames)
        ordered.append({'name': sheet.name, 'revision': sheet.revision,
                        'rows': [list(row) for row in canonical_rows(sheet)]})
    encoded = json.dumps([frames, ordered], separators=(',', ':')).encode('utf-8')
    return {'frames': frames, 'sheets': ordered, 'digest': hashlib.sha256(encoded).hexdigest()}


def survey(sheets, frames):
    tracks = Counter({'strike': 0, 'texture': 0})
    muted = 0
    coverage = set()
    active = []
    for key in sorted(sheets):
        sheet = parse_sheet(sheets[key], frames)
        active.append({'name': key, 'revision': sheet.revision, 'rows': len(sheet.rows)})
        for row in sheet.rows:
            if row.muted:
                muted += 1
            else:
                tracks[row.track] += 1
                coverage.add(row.frame)
    return {'sheets': active, 'active': dict(tracks), 'muted': muted,
            'covered_frames': len(coverage), 'silent_frames': frames - len(coverage)}


def inspect(snapshot, start, stop):
    if type(start) is not int or type(stop) is not int or not 0 <= start <= stop <= snapshot['frames']:
        raise SourceError('source range outside the spool')
    sources = []
    covered = {track: set() for track in ('strike', 'texture')}
    for sheet in snapshot['sheets']:
        counts = Counter()
        signed = Counter()
        first = None
        last = None
        for frame, track, value, muted in sheet['rows']:
            if not start <= frame < stop:
                continue
            if muted:
                counts['muted'] += 1
                continue
            counts[track] += 1
            signed[track] += value
            covered[track].add(frame)
            first = frame if first is None else min(first, frame)
            last = frame if last is None else max(last, frame)
        if not counts:
            continue
        sources.append({'sheet': sheet['name'], 'revision': sheet['revision'],
                        'active': {track: counts[track] for track in covered},
                        'signed': {track: signed[track] for track in covered},
                        'muted': counts['muted'], 'first': first, 'last': last})
    both = covered['strike'] & covered['texture']
    return {'digest': snapshot['digest'], 'start': start, 'stop': stop,
            'sources': sources, 'both': len(both),
            'gaps': stop - start - len(covered['strike'] | covered['texture']),
            'coverage': {track: len(items) for track, items in covered.items()}}


def changes(left, right):
    before = {item['name']: item for item in left['sheets']}
    after = {item['name']: item for item in right['sheets']}
    events = []
    for name in sorted(before.keys() | after.keys()):
        original, updated = before.get(name), after.get(name)
        if original == updated:
            continue
        events.append({'sheet': name, 'from_revision': original['revision'] if original else None,
                       'to_revision': updated['revision'] if updated else None,
                       'row_delta': (len(updated['rows']) if updated else 0) -
                                    (len(original['rows']) if original else 0)})
    return events
