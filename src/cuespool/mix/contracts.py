from dataclasses import dataclass

MIN_PCM = -32768
MAX_PCM = 32767


def saturate(value):
    return max(MIN_PCM, min(MAX_PCM, value))


@dataclass(frozen=True)
class Span:
    start: int
    stop: int

    @classmethod
    def request(cls, start, stop, length):
        if type(start) is not int or type(stop) is not int or not 0 <= start <= stop <= length:
            raise ValueError('preview range outside the spool')
        return cls(start, stop)

    def wire(self):
        return {'start': self.start, 'stop': self.stop, 'count': self.stop - self.start}


@dataclass(frozen=True)
class Bed:
    pcm: tuple
    present: int
    muted: int
    local_clips: int
    output_clips: int
    digest: str

    def status(self):
        return {'frame_count': len(self.pcm), 'present': self.present, 'muted': self.muted,
                'local_clips': self.local_clips, 'output_clips': self.output_clips,
                'source_digest': self.digest}
