from dataclasses import dataclass

from .contracts import FULL, Output, SILENT, DriveWaiting

# The one gain gear shared by both channels of a frame.  Step is the numerator
# over FULL (4): 4 -> 1, 3 -> 3/4, 2 -> 1/2, 1 -> 1/4, 0 -> drive stopped.
# Iterated high-to-low for deterministic tie handling.
GEAR_STEPS = (FULL, FULL - 1, FULL - 2, 1, 0)
GEAR_GAIN = {0: '0', 1: '1/4', 2: '1/2', 3: '3/4', 4: '1'}


def scaled(value, step):
    # Multiply by step/FULL then truncate toward zero.  Floor the magnitude and
    # restore the sign, which is exactly truncation toward zero for negatives.
    magnitude = abs(value) * step // FULL
    return -magnitude if value < 0 else magnitude


def drive(frame, cue, bed):
    return scaled(frame[0], cue), scaled(frame[1], bed)


def draw(frame):
    return frame[0] ** 2 + frame[1] ** 2


def gear_choice(frame, step):
    out = drive(frame, step, step)
    return out, draw(out)


def settings(mode):
    # Both amplifier modes expose the same five common gears; mode is carried
    # in the receipt and does not change the legal gear set.
    for step in GEAR_STEPS:
        yield step, step


def window_loads(frames, predecessor=SILENT):
    """Adjacent two-frame square-sum loads for emitted frames.

    Window ``i`` pairs ``frames[i]`` with ``frames[i-1]`` (or the fixed
    physical predecessor for the span's first frame).
    """
    previous = draw(tuple(predecessor))
    loads = []
    for frame in frames:
        load = draw(frame)
        loads.append(previous + load)
        previous = load
    return loads


@dataclass(frozen=True)
class DrivePlan:
    output: Output
    windows: tuple
    gears: tuple
    predecessor: tuple
    predecessor_draw: int

    @property
    def peak_window(self):
        return max(self.windows) if self.windows else 0


def schedule(frames, amplifier, *, predecessor=SILENT):
    """Choose a common gear per frame satisfying every adjacent window.

    The ceiling binds each window of two neighbouring frames over both
    channels (sum of four squared emitted samples).  The first window of a
    span is checked against ``predecessor`` -- the actual last emitted frame of
    the already executed entity -- so a limit cut at a pass boundary is enforced
    at the seam.

    A dynamic program over the previous frame's gear maximises retained emitted
    energy (the same square-sum currency as the ceiling), with total commanded
    gear as a deterministic tie-break.  Gear 0 keeps the frame in place as a
    silent beat; frames are never dropped or retimed.  When even stopping every
    new frame cannot make the seam legal (the fixed predecessor alone exceeds
    the ceiling), :class:`DriveWaiting` is raised before any ticket exists.
    """
    limit = amplifier.limit
    predecessor = tuple(predecessor)
    pred_draw = draw(predecessor)
    frames = tuple(frames)
    n = len(frames)

    choices = [[(*gear_choice(frame, step), step) for step in GEAR_STEPS]
               for frame in frames]
    # choices[i][k] = (emitted_frame, frame_draw, gear_step)

    if pred_draw > limit:
        raise DriveWaiting(
            f'waiting: the executed last frame {list(predecessor)} alone draws '
            f'{pred_draw} > limit {limit}; the seam window cannot be legal even '
            f'with the next frame stopped. Confirmation position is retained; '
            f'raise the limit before claiming the remainder.',
            {'reason': 'seam_predecessor_over_limit', 'limit': limit,
             'predecessor': list(predecessor), 'predecessor_draw': pred_draw,
             'minimum_seam_window': pred_draw})

    if n == 0:
        return DrivePlan(Output((), (), ()), (), (), predecessor, pred_draw)

    # dp[i][k] = best (retained_energy, commanded_gear_sum) for the prefix
    # ending at frame i with gear index k; parent[i][k] is the previous gear
    # index (-1 for the first frame).
    dp = []
    parent = []
    first_scores = []
    for k, (_out, load, step) in enumerate(choices[0]):
        first_scores.append((load, step) if pred_draw + load <= limit else None)
    dp.append(first_scores)
    parent.append([-1] * len(GEAR_STEPS))

    for i in range(1, n):
        scores = []
        parents = []
        previous = choices[i - 1]
        current = choices[i]
        for k, (_out, load, step) in enumerate(current):
            best_score = None
            best_prev = -1
            for pk, (_pout, prev_load, _prev_step) in enumerate(previous):
                prefix = dp[i - 1][pk]
                if prefix is None or load + prev_load > limit:
                    continue
                candidate = (prefix[0] + load, prefix[1] + step)
                if best_score is None or candidate > best_score:
                    best_score = candidate
                    best_prev = pk
            scores.append(best_score)
            parents.append(best_prev)
        dp.append(scores)
        parent.append(parents)

    end_k = None
    best_score = None
    for k in range(len(GEAR_STEPS)):
        score = dp[n - 1][k]
        if score is None:
            continue
        if best_score is None or score > best_score:
            best_score = score
            end_k = k

    if end_k is None:  # pragma: no cover - gear 0 always opens a legal path
        raise DriveWaiting(
            f'waiting: no gear sequence satisfies the {n}-frame span at '
            f'limit {limit}',
            {'reason': 'no_legal_sequence', 'limit': limit, 'frames': n,
             'predecessor': list(predecessor), 'predecessor_draw': pred_draw})

    gear_index = [0] * n
    k = end_k
    for i in range(n - 1, -1, -1):
        gear_index[i] = k
        k = parent[i][k]

    gears = tuple(choices[i][gear_index[i]][2] for i in range(n))
    pcm = tuple(choices[i][gear_index[i]][0] for i in range(n))
    windows = []
    for i in range(n):
        load = choices[i][gear_index[i]][1]
        previous_load = (pred_draw if i == 0
                         else choices[i - 1][gear_index[i - 1]][1])
        windows.append(previous_load + load)

    output = Output(pcm, gears, gears)
    return DrivePlan(output, tuple(windows), gears, predecessor, pred_draw)


def render(frames, amplifier, *, predecessor=SILENT):
    return schedule(frames, amplifier, predecessor=predecessor).output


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


def describe_plan(plan, raw_frames, amplifier, start, measured_windows=None):
    """Build the receipt's human/structured tradeoff explanation."""
    windows = tuple(measured_windows if measured_windows is not None else plan.windows)
    gears = plan.gears
    runs = []
    for i, step in enumerate(gears):
        absolute = start + i
        if runs and runs[-1]['step'] == step and runs[-1]['last_abs'] + 1 == absolute:
            runs[-1]['count'] += 1
            runs[-1]['last_abs'] = absolute
        else:
            runs.append({'step': step, 'gain': GEAR_GAIN[step], 'count': 1,
                         'first_abs': absolute, 'last_abs': absolute})

    attenuated = []
    stopped = []
    for i, (step, raw, emitted) in enumerate(zip(gears, tuple(raw_frames), plan.output.pcm)):
        if step == FULL:
            continue
        entry = {'frame': start + i, 'step': step, 'gain': GEAR_GAIN[step],
                 'raw': [raw[0], raw[1]], 'emitted': [emitted[0], emitted[1]],
                 'window': windows[i]}
        attenuated.append(entry)
        if step == 0:
            stopped.append(start + i)

    peak = max(windows, default=0)
    margin = amplifier.limit - peak
    seam_frame = start - 1 if start > 0 else None
    if not attenuated:
        message = (
            f'全部 {len(gears)} 个拍位保持满档（两路增益均为 1）；'
            f'共核验 {len(windows)} 个相邻两帧窗口（首个窗口与'
            f'{"已执行末帧" if seam_frame is not None else "从零状态"}相接），'
            f'实际最大平方和 {peak}，未超过上限 {amplifier.limit}（余量 {margin}）。')
    else:
        detail = '、'.join(f"帧 {item['frame']} 降至 {item['gain']}"
                          + ('（停驱）' if item['step'] == 0 else '')
                          for item in attenuated)
        scope = f"帧 {attenuated[0]['frame']}..{attenuated[-1]['frame']}"
        message = (
            f'为使每个相邻两帧窗口（含帧 {seam_frame} 末帧到帧 {start} 的接缝窗）'
            f'的两路实际样本平方和不超过 {amplifier.limit}，采用联合档位取舍：{detail}。'
            f'受影响范围 {scope}；降档/停驱只改变该拍发出幅度，帧位、帧数与时间轴不变，'
            f'没有删帧、挪时或以全静音替换未选中的动作。实际最大窗口 {peak}，余量 {margin}。')

    return {
        'policy': 'joint adjacent-window dynamic program maximizing retained emitted energy',
        'rule': '同一帧两路共用档位 {0,1/4,1/2,3/4,1}，乘后向零截断；约束为相邻两帧内两路实际发出样本平方和 <= limit',
        'limit': amplifier.limit,
        'mode': amplifier.mode,
        'window_count': len(windows),
        'windows': list(windows),
        'window_end_frames': [start + i for i in range(len(gears))],
        'seam': {'boundary_frame': seam_frame,
                 'predecessor_samples': [plan.predecessor[0], plan.predecessor[1]],
                 'predecessor_draw': plan.predecessor_draw},
        'peak_window': peak,
        'margin': margin,
        'gear_runs': runs,
        'attenuated_frames': attenuated,
        'stopped_frames': stopped,
        'affected_range': [attenuated[0]['frame'], attenuated[-1]['frame']] if attenuated else None,
        'message': message,
    }
