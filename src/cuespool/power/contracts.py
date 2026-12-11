from dataclasses import dataclass

FULL = 4
MAX_LIMIT = 4 * 32768 ** 2
SILENT = (0, 0)


class PowerError(ValueError):
    """The amplifier cannot accept the request."""


@dataclass(frozen=True)
class Amplifier:
    limit: int
    mode: str

    @classmethod
    def from_request(cls, limit, mode='balanced'):
        if type(limit) is not int or not 0 <= limit <= MAX_LIMIT:
            raise PowerError('invalid amplifier limit')
        if mode not in ('balanced', 'notch'):
            raise PowerError('invalid amplifier mode')
        return cls(limit, mode)

    def wire(self):
        return {'limit': self.limit, 'mode': self.mode}


@dataclass(frozen=True)
class Output:
    pcm: tuple
    strike_steps: tuple
    texture_steps: tuple

    def __post_init__(self):
        if len(self.pcm) != len(self.strike_steps) or len(self.pcm) != len(self.texture_steps):
            raise PowerError('output and amplifier steps disagree')

    def slice(self, start, stop):
        if not 0 <= start <= stop <= len(self.pcm):
            raise PowerError('invalid output range')
        return Output(self.pcm[start:stop], self.strike_steps[start:stop], self.texture_steps[start:stop])
