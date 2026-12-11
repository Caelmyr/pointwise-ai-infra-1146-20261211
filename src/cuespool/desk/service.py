from ..mix.service import compare, envelope, interchange, mix, preview
from ..sources.contracts import MAX_FRAMES, integer, token
from ..sources.service import changes, freeze, inspect, receive, survey
from .contracts import ACTIONS, MUTATIONS, Absent, DeskError, found
from .playout import ack, arm, emit, itinerary, meter, setting


__all__ = ['run', 'ACTIONS', 'MUTATIONS', 'Absent', 'DeskError']


def open_show(state, payload):
    if state['show'] is not None:
        raise DeskError('journal already belongs to a show')
    name = token(payload.get('show'), 'show name')
    frames = integer(payload.get('frames'), 1, MAX_FRAMES, 'frame count')
    state['show'] = {'name': name, 'frames': frames, 'sheets': {},
                     'seals': {}, 'passes': {}, 'tickets': {}}
    return {'show': name, 'frames': frames}


def seal(show, payload):
    name = token(payload.get('seal'), 'seal name')
    snapshot = freeze(show['sheets'], show['frames'])
    if name in show['seals'] and show['seals'][name] != snapshot:
        raise DeskError('seal already holds a different render snapshot')
    show['seals'][name] = snapshot
    return {'seal': name, 'digest': snapshot['digest'], 'sheets': len(snapshot['sheets']),
            'frames': snapshot['frames']}


def source(show, name):
    return found(show['seals'], name, 'seal') if name is not None else freeze(show['sheets'], show['frames'])


def run(state, action, payload):
    if not isinstance(payload, dict):
        raise DeskError('expected request object')
    if action == 'open':
        return open_show(state, payload)
    if action not in ACTIONS:
        raise Absent('unknown spool operation')
    show = state['show']
    if show is None:
        raise Absent('no show opened')
    if action == 'sheet':
        return receive(show['sheets'], payload, show['frames'])
    if action == 'survey':
        return survey(show['sheets'], show['frames'])
    if action == 'seal':
        return seal(show, payload)
    if action == 'preview':
        return preview(mix(source(show, payload.get('seal'))), payload.get('start', 0), payload.get('stop'))
    if action == 'compare':
        left = source(show, payload.get('left'))
        right = source(show, payload.get('right'))
        difference = compare(mix(left), mix(right), payload.get('start', 0), payload.get('stop'))
        return {**difference, 'sheets': changes(left, right)}
    if action == 'marks':
        return interchange(mix(source(show, payload.get('seal'))), payload.get('marks'))
    if action in ('origin', 'envelope'):
        snapshot = source(show, payload.get('seal'))
        start = payload.get('start', 0)
        stop = payload.get('stop', snapshot['frames'])
        if action == 'origin':
            return inspect(snapshot, start, stop)
        return envelope(mix(snapshot), payload.get('width', 16), start, stop)
    if action == 'arm':
        return arm(show, payload)
    if action == 'fetch':
        return found(show['tickets'], payload.get('ticket'), 'ticket')
    if action == 'ledger':
        return {'show': show['name'], 'frames': show['frames'], 'serial': state['serial'],
                'seals': sorted(show['seals']), 'passes': sorted(show['passes']), 'tickets': sorted(show['tickets'])}
    card = found(show['passes'], payload.get('pass'), 'pass')
    if action == 'status':
        return card
    if action == 'setting':
        return setting(card, payload)
    if action == 'emit':
        return emit(show, card, payload)
    if action == 'ack':
        return ack(show, card, payload)
    if action == 'itinerary':
        return itinerary(show, card)
    return meter(show, card, payload)
