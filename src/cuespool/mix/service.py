from .contracts import Span
from .render import block_peaks, blank_runs, channel_extent, mix


__all__ = ['mix', 'preview', 'compare', 'levels']


def levels(frames):
    return {name: channel_extent(frames, channel)
            for channel, name in enumerate(('strike', 'texture'))}


def preview(source, start=0, stop=None):
    end = len(source.pcm) if stop is None else stop
    span = Span.request(start, end, len(source.pcm))
    selected = source.pcm[span.start:span.stop]
    return {'source': source.status(), 'range': span.wire(), 'frames': [list(row) for row in selected],
            'levels': levels(selected), 'silence': blank_runs(selected, start)}


def compare(left, right, start=0, stop=None):
    if len(left.pcm) != len(right.pcm):
        raise ValueError('spools have different frame counts')
    span = Span.request(start, len(left.pcm) if stop is None else stop, len(left.pcm))
    count = 0
    sample_errors = [0, 0]
    largest = [0, 0]
    first = None
    for offset in range(span.start, span.stop):
        before, after = left.pcm[offset], right.pcm[offset]
        if before != after:
            count += 1
            if first is None:
                first = {'frame': offset, 'before': list(before), 'after': list(after)}
        for ch in range(2):
            delta = abs(before[ch] - after[ch])
            largest[ch] = max(largest[ch], delta)
            sample_errors[ch] += bool(delta)
    return {'range': span.wire(), 'changed_frames': count, 'first_change': first,
            'changed_samples': dict(zip(('strike', 'texture'), sample_errors)),
            'max_error': dict(zip(('strike', 'texture'), largest))}


def envelope(source, width, start=0, stop=None):
    if type(width) is not int or width < 1:
        raise ValueError('preview block width must be positive')
    span = Span.request(start, len(source.pcm) if stop is None else stop, len(source.pcm))
    return {'source_digest': source.digest, 'range': span.wire(), 'width': width,
            'blocks': block_peaks(source.pcm[span.start:span.stop], span.start, width)}


def interchange(source, marks):
    if not isinstance(marks, list) or len(marks) > 256:
        raise ValueError('at most 256 audition marks are allowed')
    result = []
    for offset in marks:
        if type(offset) is not int or not 0 <= offset < len(source.pcm):
            raise ValueError('audition mark outside the spool')
        cue, bed = source.pcm[offset]
        result.append({'frame': offset, 'strike': cue, 'texture': bed, 'quiet': cue == bed == 0})
    return {'source_digest': source.digest, 'marks': result}
