from collections import Counter

from .contracts import Amplifier, FULL, SILENT
from .drive import (ceiling_summary, channel_loads, describe_plan, draw, meter,
                    render, schedule, window_loads)

__all__ = ['draw', 'meter', 'render', 'choose', 'schedule_span', 'summarize',
           'headroom', 'query_windows', 'describe_plan', 'window_loads', 'Amplifier']


def choose(pcm, amplifier, start, stop, predecessor=SILENT):
    # Schedule only the requested absolute span; ``predecessor`` is the actual
    # last emitted frame of the already executed entity at ``start - 1``.
    segment = tuple(pcm[start:stop])
    return render(segment, amplifier, predecessor=predecessor)


def schedule_span(pcm, amplifier, start, stop, predecessor=SILENT):
    segment = tuple(pcm[start:stop])
    return schedule(segment, amplifier, predecessor=predecessor)


def summarize(result, amplifier, predecessor=SILENT, start=0):
    compared = meter(result.pcm, amplifier.limit, predecessor, start)
    cue = Counter(map(str, result.strike_steps))
    bed = Counter(map(str, result.texture_steps))
    return {'amplifier': amplifier.wire(), 'frames': len(result.pcm),
            'strike_steps': dict(sorted(cue.items())), 'texture_steps': dict(sorted(bed.items())),
            'attenuated_strike': sum(step != FULL for step in result.strike_steps),
            'attenuated_texture': sum(step != FULL for step in result.texture_steps),
            'peak_window': compared['peak'], 'over_limit': compared['over_limit'],
            'first_excess': compared['first_excess']}


def headroom(pcm, amplifier, start=0, predecessor=SILENT):
    measured = meter(pcm, amplifier.limit, predecessor, start)
    hot = [{'end': offset, 'draw': load, 'margin': amplifier.limit - load}
           for offset, load in enumerate(measured['windows'], start) if load > amplifier.limit]
    return {'limit': amplifier.limit, 'peak': measured['peak'], 'over_limit': len(hot),
            'first_excess': hot[0] if hot else None, 'last_excess': hot[-1] if hot else None,
            'least_margin': amplifier.limit - measured['peak'],
            'channel_peaks': channel_loads(pcm, predecessor),
            **ceiling_summary(measured['windows'], amplifier.limit, start)}


def query_windows(pcm, amplifier, start, count, predecessor=SILENT):
    if count is None:
        count = len(pcm)
    if type(count) is not int or not 0 <= count <= len(pcm):
        raise ValueError('meter range outside the remaining frames')
    samples = pcm[:count]
    readings = headroom(samples, amplifier, start, predecessor)
    return {'start': start, 'stop': start + count,
            'preceding_draw': draw(predecessor), **readings}
