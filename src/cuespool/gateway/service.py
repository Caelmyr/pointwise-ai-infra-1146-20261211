from math import ceil
from random import Random
from time import perf_counter
import tracemalloc

from ..journal.service import Journal
from ..media.service import describe, unpack
from .http import dispatch, handler, perform, serve


__all__ = ['dispatch', 'handler', 'perform', 'serve', 'demo', 'bench', 'replay']


def prepare(rows, size, ceiling, width):
    journal = Journal()
    perform(journal, 'open', {'show': 'engineering-desk', 'frames': size})
    for index, start in enumerate(range(0, len(rows), width)):
        perform(journal, 'sheet', {'name': f'render-{index}', 'revision': 1,
                                   'rows': rows[start:start + width]})
    perform(journal, 'seal', {'seal': 'evening'})
    perform(journal, 'arm', {'pass': 'fixture', 'seal': 'evening', 'limit': ceiling})
    return journal


def render(journal, count):
    return perform(journal, 'emit', {'pass': 'fixture', 'ticket': 'listen', 'count': count})


def demo():
    rows = [[0, 'strike', 3], [0, 'texture', 4], [1, 'strike', -4], [2, 'texture', 2], [2, 'strike', 19, True]]
    journal = prepare(rows, 3, 150, len(rows))
    receipt = render(journal, 3)
    audio, _ = unpack(receipt['audio'], receipt['file']['sha256'])
    confirmed = perform(journal, 'ack', {'pass': 'fixture', 'ticket': 'listen',
                                          'sha256': audio.sha256})
    return {'file': describe(audio), 'played': confirmed['cursor'], 'last': confirmed['last'],
            'desk': desk_overview(journal), 'sources': perform(journal, 'survey', {}), 'amplifier': receipt['summary']}


def bench(size):
    if not 1 <= size <= 16000:
        raise ValueError('bench size must be 1..16000')
    rows = [[i, 'strike' if i % 2 else 'texture', i % 65 - 32] for i in range(size)]
    timings = []
    tracemalloc.start()
    try:
        for _ in range(5):
            clock = perf_counter()
            receipt = render(prepare(rows, size, 10000000, size), size)
            timings.append(perf_counter() - clock)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return {'frames': size, 'rows_per_second': 5 * size / sum(timings),
            'p95_ms': sorted(timings)[ceil(.95 * len(timings)) - 1] * 1000,
            'peak_bytes': peak, 'sha256': receipt['file']['sha256']}


def replay(size, seed):
    if not 1 <= size <= 1000:
        raise ValueError('replay size must be 1..1000')
    rng = Random(seed)
    evidence = []
    for ix in range(size):
        frames = 4
        rows = [[rng.randrange(frames), rng.choice(('strike', 'texture')), rng.randint(-32768, 32767),
                 rng.randrange(7) == 0] for _ in range(20)]
        shuffled = rows[:]
        rng.shuffle(shuffled)
        reference = render(prepare(rows, frames, 2 ** 32, len(rows)), frames)
        split = render(prepare(shuffled, frames, 2 ** 32, rng.randint(1, 5)), frames)
        one, _ = unpack(reference['audio'])
        two, _ = unpack(split['audio'])
        if one.pcm != two.pcm:
            evidence.append({'case': ix, 'single': one.sha256, 'split': two.sha256})
    return {'cases': size, 'seed': seed, 'different': len(evidence), 'examples': evidence[:8]}


def desk_overview(journal):
    ledger = perform(journal, 'ledger', {})
    pending = []
    finished = []
    waiting = []
    for name in ledger['passes']:
        state = perform(journal, 'status', {'pass': name})
        if state['pending'] is not None:
            pending.append({'pass': name, 'ticket': state['pending'], 'cursor': state['cursor']})
        elif state['cursor'] == state['length']:
            finished.append(name)
        else:
            waiting.append({'pass': name, 'remaining': state['length'] - state['cursor']})
    return {'show': ledger['show'], 'seals': ledger['seals'], 'pending': pending,
            'waiting': waiting, 'finished': finished}
