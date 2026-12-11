from ..media.service import handover, portable, unpack, verify_receipt
from ..mix.service import mix
from ..power.contracts import Amplifier, SILENT, DriveWaiting
from ..power.service import (describe_plan, query_windows, schedule_span,
                             summarize, window_loads)
from ..sources.contracts import integer, token
from .contracts import DeskError, found


def arm(show, payload):
    name = token(payload.get('pass'), 'pass name')
    if name in show['passes']:
        raise DeskError('playout pass already exists')
    snapshot = found(show['seals'], payload.get('seal'), 'seal')
    amp = Amplifier.from_request(payload.get('limit'), payload.get('mode', 'balanced'))
    card = {'pass': name, 'seal': payload['seal'], 'digest': snapshot['digest'], 'cursor': 0,
            'last': list(SILENT), 'amplifier': amp.wire(), 'length': snapshot['frames'],
            'pending': None, 'history': []}
    show['passes'][name] = card
    return card


def setting(card, payload):
    if card['pending'] is not None:
        raise DeskError('finish the outstanding delivery before changing settings')
    amp = Amplifier.from_request(payload.get('limit'), payload.get('mode', card['amplifier']['mode']))
    card['amplifier'] = amp.wire()
    return card


def emit(show, card, payload):
    name = token(payload.get('ticket'), 'ticket')
    if card['cursor'] == card['length']:
        raise DeskError('no frames remaining in this pass')
    count = integer(payload.get('count'), 1, card['length'] - card['cursor'], 'length')
    prior = show['tickets'].get(name)
    if prior is not None:
        if prior['pass'] != card['pass'] or name != card['pending'] or prior['stop'] - prior['start'] != count:
            raise DeskError('ticket already used')
        return prior
    if card['pending'] is not None:
        raise DeskError('a delivery already awaits playback')
    snapshot = show['seals'][card['seal']]
    # One valid frozen master feeds preview, scheduling and issuance.
    bed = mix(snapshot).pcm
    amp = Amplifier.from_request(**card['amplifier'])
    start, stop = card['cursor'], card['cursor'] + count
    predecessor = tuple(card['last'])
    raw_span = tuple(bed[start:stop])
    # Raises DriveWaiting when the lowered ceiling admits no legal continuation;
    # nothing below mutates the journal, so no ticket/cursor change is committed.
    plan = schedule_span(bed, amp, start, stop, predecessor)
    result = plan.output
    envelope, metadata = portable(result.pcm)
    # Re-decode the exact WAV bytes that will be handed to the controller and
    # measure the ceiling against those samples, including the seam predecessor.
    audio, _ = unpack(envelope, metadata['sha256'])
    wav_windows = window_loads(audio.pcm, predecessor)
    if max(wav_windows, default=0) > amp.limit:  # defensive; DP is exhaustive
        raise DriveWaiting(
            f'waiting: issued WAV still breaches the {amp.limit} window ceiling',
            {'reason': 'wav_window_breach', 'windows': wav_windows, 'limit': amp.limit})
    report = summarize(result, amp, predecessor, start)
    report['windows'] = wav_windows
    report['tradeoff'] = describe_plan(plan, raw_span, amp, start, wav_windows)
    receipt = {'ticket': name, 'pass': card['pass'], 'start': start, 'stop': stop,
               'seal': card['seal'], 'source_digest': card['digest'], 'audio': envelope,
               'file': metadata, 'summary': report}
    show['tickets'][name] = receipt
    card['pending'] = name
    return receipt


def ack(show, card, payload):
    name = payload.get('ticket')
    receipt = found(show['tickets'], name, 'ticket')
    if receipt['pass'] != card['pass'] or payload.get('sha256') != receipt['file']['sha256']:
        raise DeskError('playback confirmation does not match its delivery')
    if name in card['history']:
        return {**card, 'receipt': name, 'confirmation': 'already played'}
    if name != card['pending']:
        raise DeskError('playback does not match outstanding delivery')
    audio, _ = verify_receipt(receipt)
    confirmed = handover(audio, payload['sha256'], receipt['stop'] - receipt['start'])
    card['last'] = confirmed['last']
    card['cursor'] = receipt['stop']
    card['pending'] = None
    card['history'].append(name)
    return {**card, 'receipt': name, 'confirmation': 'played'}


def meter(show, card, payload):
    pcm = mix(show['seals'][card['seal']]).pcm
    amp = Amplifier.from_request(**card['amplifier'])
    offset = card['cursor']
    return query_windows(pcm[offset:], amp, offset, payload.get('count'), tuple(card['last']))


def itinerary(show, card):
    demand = []
    queue = [*card['history']]
    if card['pending'] is not None:
        queue.append(card['pending'])
    for name in queue:
        issue = show['tickets'][name]
        demand.append({'ticket': name, 'start': issue['start'], 'stop': issue['stop'],
                       'sha256': issue['file']['sha256'], 'amplifier': issue['summary']['amplifier'],
                       'played': name != card['pending']})
    return {'pass': card['pass'], 'seal': card['seal'], 'cursor': card['cursor'],
            'remaining': card['length'] - card['cursor'], 'deliveries': demand}
