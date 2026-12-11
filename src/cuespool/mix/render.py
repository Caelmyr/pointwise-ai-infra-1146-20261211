from collections import defaultdict

from .contracts import MAX_PCM, MIN_PCM, Bed, saturate


CHANNEL = {'strike': 0, 'texture': 1}


def mix(snapshot):
    frames = snapshot['frames']
    # The master track is the exact additive sum of every non-muted record at
    # its absolute frame/actuator. Duplicate contributions inside one sheet and
    # contributions spread across sheets/batches all count; sheet subtotals are
    # never clipped locally, because an over-range subtotal may cancel with
    # another sheet before the native signed-16-bit master is formed.
    total = [[0, 0] for _ in range(frames)]
    muted = present = local_clips = 0
    for sheet in snapshot['sheets']:
        partial = defaultdict(int)
        for offset, channel, sample, is_muted in sheet['rows']:
            if is_muted:
                muted += 1
                continue
            present += 1
            partial[offset, CHANNEL[channel]] += sample
        for (offset, channel), value in partial.items():
            if value < MIN_PCM or value > MAX_PCM:
                # A sheet subtotal beyond device amplitude is carried exactly;
                # it is only reported, never clamped before cross-sheet sums.
                local_clips += 1
            total[offset][channel] += value
    pcm = []
    output_clips = 0
    for row in total:
        samples = tuple(saturate(value) for value in row)
        output_clips += sum(a != b for a, b in zip(row, samples))
        pcm.append(samples)
    return Bed(tuple(pcm), present, muted, local_clips, output_clips, snapshot['digest'])


def channel_extent(frames, channel):
    low = high = power = audible = 0
    if frames:
        low = high = frames[0][channel]
    for frame in frames:
        value = frame[channel]
        low = min(low, value)
        high = max(high, value)
        power += value ** 2
        audible += bool(value)
    return {'min': low, 'max': high, 'peak': max(-low, high), 'energy': power,
            'audible_frames': audible, 'silent_frames': len(frames) - audible}


def blank_runs(frames, start):
    runs = []
    opened = None
    for index, frame in enumerate(frames, start):
        if frame == (0, 0):
            if opened is None:
                opened = index
        elif opened is not None:
            runs.append([opened, index])
            opened = None
    if opened is not None:
        runs.append([opened, start + len(frames)])
    return runs


def block_peaks(frames, start, width):
    result = []
    for offset in range(0, len(frames), width):
        block = frames[offset:offset + width]
        peaks = [0, 0]
        peak_at = [start + offset, start + offset]
        zeros = 0
        signs = [0, 0]
        for frame, row in enumerate(block, start + offset):
            zeros += row == (0, 0)
            for channel, sample in enumerate(row):
                if abs(sample) > peaks[channel]:
                    peaks[channel] = abs(sample)
                    peak_at[channel] = frame
                signs[channel] += (sample > 0) - (sample < 0)
        result.append({'start': start + offset, 'stop': start + offset + len(block),
                       'silence': zeros, 'peaks': peaks, 'peak_at': peak_at,
                       'sign_balance': signs})
    return result
