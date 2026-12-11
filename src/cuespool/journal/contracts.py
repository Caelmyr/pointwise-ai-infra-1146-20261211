from dataclasses import dataclass
from pathlib import Path

VERSION = 1


class JournalError(ValueError):
    """The spool journal cannot be opened or committed."""


@dataclass(frozen=True)
class Address:
    file: Path

    @property
    def lock(self):
        return self.file.with_name(self.file.name + '.lock')

    def status(self):
        return {'persistent': True, 'present': self.file.is_file()}


def blank():
    return {'format': VERSION, 'serial': 0, 'show': None}
