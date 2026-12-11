from dataclasses import dataclass

MAX_BODY = 5 * 1024 * 1024


@dataclass(frozen=True)
class Reply:
    code: int
    data: dict

    @classmethod
    def error(cls, status, message):
        return cls(status, {'error': message})
