from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import RLock

from .contracts import Address, blank
from .file import locked, read, write


class Journal:
    def __init__(self, filename=None):
        self.address = Address(Path(filename).absolute()) if filename is not None else None
        self.memory = blank()
        self.mutex = RLock()

    def view(self):
        if self.address is not None:
            return read(self.address)
        with self.mutex:
            return deepcopy(self.memory)

    @contextmanager
    def transaction(self):
        if self.address is not None:
            with locked(self.address):
                previous = read(self.address)
                draft = deepcopy(previous)
                yield draft
                if draft != previous:
                    draft['serial'] = previous['serial'] + 1
                    write(self.address, draft)
        else:
            with self.mutex:
                draft = deepcopy(self.memory)
                yield draft
                if draft != self.memory:
                    draft['serial'] = self.memory['serial'] + 1
                    self.memory = deepcopy(draft)

    def status(self):
        return self.location(self.view()['serial'])

    def location(self, serial):
        storage = self.address.status() if self.address else {'persistent': False, 'present': True}
        return {**storage, 'serial': serial}

    def check(self):
        state = self.view()
        show = state['show']
        if show is None:
            return {**self.location(state['serial']), 'show': None, 'sheets': 0, 'passes': 0, 'files': 0}
        return {**self.location(state['serial']), 'show': show['name'], 'sheets': len(show['sheets']),
                'passes': len(show['passes']), 'files': len(show['tickets'])}

    def summary(self):
        current = self.view()
        show = current['show']
        if show is None:
            return {'serial': current['serial'], 'sealed': 0, 'played': 0, 'pending': 0,
                    'frames_booked': 0, 'wav_bytes': 0}
        passes = show['passes'].values()
        return {'serial': current['serial'], 'sealed': len(show['seals']),
                'played': sum(card['cursor'] for card in passes),
                'pending': sum(card['pending'] is not None for card in passes),
                'frames_booked': sum(card['length'] for card in passes),
                'wav_bytes': sum(record['file']['size'] for record in show['tickets'].values())}
