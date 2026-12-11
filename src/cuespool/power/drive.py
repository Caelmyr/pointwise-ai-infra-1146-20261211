from .contracts import FULL, Output, SILENT


def scaled(value, step):
    magnitude = abs(value) * step // FULL
    return -magnitude if value < 0 else magnitude


def drive(frame, cue, bed):
    return scaled(frame[0], cue), scaled(frame[1], bed)


def draw(frame):
    return frame[0] ** 2 + frame[1] ** 2


def settings(mode):
    for step in range(FULL, -1, -1):
        yield step, step


def render(frames, amplifier, *, predecessor=SILENT):
    pcm, strike_steps, texture_steps = [], [], []
    possible = tuple(settings(amplifier.mode))
    for frame in frames:
        for cue, bed in possible:
            out = drive(frame, cue, bed)
            if draw(out) <= amplifier.limit:
                pcm.append(out)
                strike_steps.append(cue)
                texture_steps.append(bed)
                break
    return Output(tuple(pcm), tuple(strike_steps), tuple(texture_steps))


def meter(frames, limit, predecessor=SILENT, start=0):
    peak = 0
    breaches = 0
    first = None
    windows = []
    previous = draw(predecessor)
    for offset, frame in enumerate(frames, start):
        load = draw(frame)
        value = previous + load
        windows.append(value)
        peak = max(peak, value)
        if value > limit:
            breaches += 1
            if first is None:
                first = offset
        previous = load
    return {'peak': peak, 'over_limit': breaches, 'first_excess': first, 'windows': windows}


def overloads(windows, limit, start):
    stretches = []
    begin = worst = peak_at = None
    for index, value in enumerate(windows, start):
        if value > limit:
            if begin is None:
                begin = peak_at = index
                worst = value
            elif value > worst:
                worst = value
                peak_at = index
        elif begin is not None:
            stretches.append({'start': begin, 'stop': index, 'peak': worst, 'peak_at': peak_at})
            begin = worst = peak_at = None
    if begin is not None:
        stretches.append({'start': begin, 'stop': start + len(windows), 'peak': worst, 'peak_at': peak_at})
    return stretches


def ceiling_summary(windows, limit, start):
    buckets = {'zero': 0, 'headroom': 0, 'at_limit': 0, 'over': 0}
    for value in windows:
        if value > limit:
            buckets['over'] += 1
        elif value == limit:
            buckets['at_limit'] += 1
        elif value == 0:
            buckets['zero'] += 1
        else:
            buckets['headroom'] += 1
    return {'bands': buckets, 'hot_stretches': overloads(windows, limit, start)}


def channel_loads(frames, predecessor):
    answer = [0, 0]
    before = predecessor
    for frame in frames:
        for channel in range(2):
            answer[channel] = max(answer[channel], before[channel] ** 2 + frame[channel] ** 2)
        before = frame
    return dict(zip(('strike', 'texture'), answer))
