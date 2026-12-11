from .contracts import Hit, MAX_FRAMES, MAX_ROWS, Sheet, SourceError, TRACKS, integer, token


def parse_hit(row, frames):
    if not isinstance(row, list) or len(row) not in (3, 4):
        raise SourceError('row must contain frame, track, sample and optional mute')
    frame, track, sample, *flags = row
    integer(frame, 0, frames - 1, 'frame')
    if track not in TRACKS:
        raise SourceError('unknown track')
    integer(sample, -32768, 32767, 'sample')
    muted = flags[0] if flags else False
    if type(muted) is not bool:
        raise SourceError('mute must be a boolean')
    return Hit(frame, track, sample, muted)


def parse_sheet(payload, frames):
    integer(frames, 1, MAX_FRAMES, 'frame count')
    if not isinstance(payload, dict):
        raise SourceError('expected render sheet object')
    name = token(payload.get('name'), 'sheet name')
    revision = integer(payload.get('revision'), 1, 1000000, 'revision')
    rows = payload.get('rows')
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise SourceError('invalid render sheet row count')
    return Sheet(name, revision, tuple(parse_hit(row, frames) for row in rows))


def canonical_rows(sheet):
    return sorted((row.frame, row.track, row.sample, row.muted) for row in sheet.rows)


def accept(sheets, incoming, frames):
    current = sheets.get(incoming.name)
    if current is not None:
        prior = parse_sheet(current, frames)
        if prior.revision > incoming.revision:
            return 'stale'
        if prior.revision == incoming.revision:
            if canonical_rows(prior) != canonical_rows(incoming):
                raise SourceError('same revision has different render contents')
            return 'retry'
    sheets[incoming.name] = incoming.wire()
    return 'replaced' if current is not None else 'accepted'
