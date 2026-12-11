from dataclasses import dataclass
import re

MAX_FRAMES = 48000
MAX_ROWS = 120000
TRACKS = ('strike', 'texture')
TOKEN = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}\Z')


class SourceError(ValueError):
    """The render sheet cannot be used on this spool."""


def token(value, label):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise SourceError(f'invalid {label}')
    return value


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise SourceError(f'{label} outside {low}..{high}')
    return value


@dataclass(frozen=True)
class Hit:
    frame: int
    track: str
    sample: int
    muted: bool

    def wire(self):
        return [self.frame, self.track, self.sample, self.muted]


@dataclass(frozen=True)
class Sheet:
    name: str
    revision: int
    rows: tuple[Hit, ...]

    def wire(self):
        return {'name': self.name, 'revision': self.revision,
                'rows': [row.wire() for row in self.rows]}
