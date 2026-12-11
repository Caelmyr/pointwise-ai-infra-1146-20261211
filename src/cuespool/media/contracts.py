from dataclasses import dataclass

RATE = 8000
CHANNELS = 2
WIDTH = 2
MAX_BYTES = 44 + 4 * 48000


class MediaError(ValueError):
    """The WAV cannot be used at the bench controller."""


@dataclass(frozen=True)
class Audio:
    pcm: tuple
    sha256: str
    size: int

    def info(self):
        return {'frames': len(self.pcm), 'channels': CHANNELS, 'rate': RATE,
                'width': WIDTH, 'size': self.size, 'sha256': self.sha256}

    def selected(self, start, stop):
        if type(start) is not int or type(stop) is not int or not 0 <= start <= stop <= len(self.pcm):
            raise MediaError('audio range outside the file')
        return self.pcm[start:stop]
