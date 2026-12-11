ACTIONS = ('open', 'sheet', 'survey', 'seal', 'preview', 'compare', 'arm', 'setting',
           'status', 'emit', 'ack', 'fetch', 'ledger', 'meter', 'origin', 'envelope', 'marks', 'itinerary')
MUTATIONS = frozenset(('open', 'sheet', 'seal', 'arm', 'setting', 'emit', 'ack'))


class DeskError(ValueError):
    """The rig cannot accept the requested spool operation."""


class Absent(DeskError):
    """The show, pass, or ticket does not exist."""


def found(mapping, key, field):
    if not isinstance(key, str) or key not in mapping:
        raise Absent(f'{field} not found')
    return mapping[key]

