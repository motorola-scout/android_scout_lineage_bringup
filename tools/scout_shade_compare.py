#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare shade and status-bar FrameTimeline captures.

Each capture directory holds gfxinfo.txt (dumpsys gfxinfo) and SurfaceFlinger.txt
taken together after one gesture. Optional scenario.txt is one of
shade-expansion, quick-settings, unlock, first-doze. Optional blur.txt records
the blur condition already in effect (normal or reduced). A run directory holds
one capture directory per scenario. The histogram's "Stats since" value is the
monotonic timestamp when that window's counters started, not a duration. The
FrameTimeline block is only the retained ring. The tool never writes settings,
blur, or refresh rate.

Usage:
  scout_shade_compare.py report CAPTURE
  scout_shade_compare.py compare NORMAL REDUCED
"""
import argparse
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SCENARIOS = ('shade-expansion', 'quick-settings', 'unlock', 'first-doze')
WINDOWS = ('NotificationShade', 'StatusBar')
PACKAGE = 'com.android.systemui'
SLOW_BIN_MS = 100
HZ_TOLERANCE = 1.0

PROFILE_FIELDS = (
    'IntendedVsync', 'FrameDeadline', 'FrameCompleted', 'FrameInterval',
    'IssueDrawCommandsStart', 'GpuCompleted', 'DisplayPresentTime',
)
PKG_RE = re.compile(r'\*\* Graphics info for pid \d+ \[([^\]]+)\] \*\*')
HIST_RE = re.compile(r'(\d+)ms=(\d+)')
EARLY_RE = re.compile(
    r'EarlyWakeupInfo\{.*?trace: ([^,]+), isStartRequest: (true|false)\}')
OUTPUT_RE = re.compile(r'Output Layer \S+\(([^)]+)\)')
COMP_RE = re.compile(r'composition=(CLIENT|DEVICE)')


class CaptureError(Exception):
    pass


@dataclass
class Frame:
    intended: int
    deadline: int
    completed: int
    interval: int
    draw: int
    gpu: int
    present: int


@dataclass
class Window:
    key: str
    name: str
    total: int | None = None
    janky: int | None = None
    p99_ms: int | None = None
    stats_since_ns: int | None = None
    deadline_missed: int | None = None
    histogram: dict = field(default_factory=dict)
    frames: list = field(default_factory=list)

    @property
    def slow100(self):
        return sum(count for ms, count in self.histogram.items() if ms >= SLOW_BIN_MS)


@dataclass
class Wakeup:
    trace: str
    start: bool


@dataclass
class Display:
    active_hz: float | None = None
    ceiling_hz: float | None = None
    render_hz: float | None = None
    early_sf_ns: int | None = None
    sf_ns: int | None = None
    shade_blur: int | None = None
    shade_blur_scale: float | None = None
    early_count: int | None = None
    wakeups: list = field(default_factory=list)
    composition: dict = field(default_factory=dict)


@dataclass
class Capture:
    path: Path
    scenario: str
    blur_label: str
    windows: dict
    display: Display


def percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def hz_of(interval_ns):
    if not interval_ns or interval_ns <= 0:
        return None
    return 1e9 / interval_ns


def fmt_ms(value):
    return 'n/a' if value is None else f'{value:.3f}ms'


def fmt_hz(value):
    return 'n/a' if value is None else f'{value:.2f}'


def fmt_num(value):
    return 'n/a' if value is None else str(value)


def close_hz(left, right):
    if left is None or right is None:
        return False
    return abs(left - right) <= HZ_TOLERANCE


def parse_gfxinfo(text):
    windows = {}
    package = 'unknown'
    current = None
    header = None
    profile_open = False
    used = {}

    def open_window(name):
        base = f'{package}/{name}'
        key = base
        n = 2
        while key in used:
            key = f'{base}#{n}'
            n += 1
        window = Window(key, name)
        used[key] = window
        windows[key] = window
        return window

    for raw in text.splitlines():
        line = raw.strip()
        pkg = PKG_RE.search(line)
        if pkg:
            package = pkg.group(1)
            current = None
            header = None
            profile_open = False
            continue
        if line.startswith('Window: '):
            current = open_window(line[8:].strip())
            header = None
            profile_open = False
            continue
        if current is None:
            continue
        if line == '---PROFILEDATA---':
            profile_open = not profile_open
            header = None
            continue
        if profile_open and header is None:
            if not line:
                continue
            cols = [c.strip() for c in line.split(',') if c.strip()]
            missing = [name for name in PROFILE_FIELDS if name not in cols]
            if missing:
                raise CaptureError(f'{current.key}: profile missing {", ".join(missing)}')
            header = {name: cols.index(name) for name in PROFILE_FIELDS}
            continue
        if profile_open and line:
            parts = line.split(',')
            try:
                values = {name: int(parts[index]) for name, index in header.items()}
            except (IndexError, ValueError):
                continue
            current.frames.append(Frame(
                intended=values['IntendedVsync'],
                deadline=values['FrameDeadline'],
                completed=values['FrameCompleted'],
                interval=values['FrameInterval'],
                draw=values['IssueDrawCommandsStart'],
                gpu=values['GpuCompleted'],
                present=values['DisplayPresentTime'],
            ))
            continue
        if line.startswith('Stats since: '):
            current.stats_since_ns = int(line.split()[-1].removesuffix('ns'))
        elif line.startswith('Total frames rendered: '):
            current.total = int(line.split()[-1])
        elif line.startswith('Janky frames: '):
            current.janky = int(line.split()[2])
        elif line.startswith('99th percentile: '):
            current.p99_ms = int(line.split()[-1].removesuffix('ms'))
        elif line.startswith('Number Frame deadline missed: '):
            current.deadline_missed = int(line.split()[-1])
        elif line.startswith('HISTOGRAM: '):
            current.histogram = {int(ms): int(n) for ms, n in HIST_RE.findall(line)}
    return windows


def parse_surface_flinger(text):
    display = Display()
    active = re.search(r'activeMode=\{[^}]*vsyncRate=([0-9.]+) Hz', text)
    if active:
        display.active_hz = float(active.group(1))
    ceiling = re.search(
        r'primaryRanges=\{physical=\[[0-9.]+ Hz, [0-9.]+ Hz\], render=\[[0-9.]+ Hz, ([0-9.]+) Hz\]',
        text)
    if ceiling:
        display.ceiling_hz = float(ceiling.group(1))
    render = re.search(r'renderRate=([0-9.]+) Hz', text)
    if render:
        display.render_hz = float(render.group(1))
    early_sf = re.search(r'early SF duration:\s+(\d+) ns', text)
    if early_sf:
        display.early_sf_ns = int(early_sf.group(1))
    sf = re.search(r'(?<!early )SF duration:\s+(\d+) ns', text)
    if sf:
        display.sf_ns = int(sf.group(1))
    count = re.search(r'Early Wakeup Requests \(count=(\d+)\)', text)
    if count:
        display.early_count = int(count.group(1))
    display.wakeups = [Wakeup(trace, start == 'true') for trace, start in EARLY_RE.findall(text)]

    layer = None
    output = None
    for raw in text.splitlines():
        line = raw.strip()
        out = OUTPUT_RE.search(line)
        if out:
            output = out.group(1)
            continue
        comp = COMP_RE.search(line)
        if comp and output:
            display.composition.setdefault(output, comp.group(1))
            continue
        layer_match = re.match(r'Layer \[\d+\] (.+)$', line)
        if layer_match:
            layer = layer_match.group(1)
            continue
        if layer and 'NotificationShade' in layer and 'backgroundBlurRadius=' in line:
            radius = int(re.search(r'backgroundBlurRadius=(\d+)', line).group(1))
            scale_match = re.search(r'backgroundBlurScale=([0-9.]+)', line)
            scale = float(scale_match.group(1)) if scale_match else None
            if display.shade_blur is None or radius >= display.shade_blur:
                display.shade_blur = radius
                display.shade_blur_scale = scale
    return display


def timeline(window):
    durations = []
    intervals = []
    gpu_ms = []
    present_ms = []
    missed = 0
    gpu_late = 0
    valid = []
    for frame in window.frames:
        if frame.completed <= 0 or frame.intended <= 0 or frame.completed < frame.intended:
            continue
        valid.append(frame)
        durations.append((frame.completed - frame.intended) / 1e6)
        if frame.interval > 0:
            intervals.append(frame.interval)
        if frame.deadline > 0 and frame.completed > frame.deadline:
            missed += 1
        if frame.gpu >= frame.intended and frame.gpu >= frame.draw > 0:
            gpu_ms.append((frame.gpu - frame.draw) / 1e6)
            if frame.deadline > 0 and frame.gpu > frame.deadline:
                gpu_late += 1
        if frame.present >= frame.intended:
            present_ms.append((frame.present - frame.intended) / 1e6)
    first = None
    if valid:
        frame = min(valid, key=lambda item: item.intended)
        gpu = None
        if frame.gpu >= frame.intended and frame.gpu >= frame.draw > 0:
            gpu = (frame.gpu - frame.draw) / 1e6
        first = {
            'duration_ms': (frame.completed - frame.intended) / 1e6,
            'slack_ms': (frame.deadline - frame.completed) / 1e6 if frame.deadline else None,
            'gpu_ms': gpu,
        }
    return {
        'frames': len(valid),
        'missed': missed,
        'p50': percentile(durations, 50),
        'p95': percentile(durations, 95),
        'p99': percentile(durations, 99),
        'hz': hz_of(median(intervals)) if intervals else None,
        'gpu_p50': percentile(gpu_ms, 50),
        'gpu_p99': percentile(gpu_ms, 99),
        'gpu_late': gpu_late,
        'present_p50': percentile(present_ms, 50),
        'present_p99': percentile(present_ms, 99),
        'present_n': len(present_ms),
        'first': first,
    }


def window_key(windows, name):
    exact = f'{PACKAGE}/{name}'
    if exact in windows:
        return exact
    matches = [key for key, window in windows.items() if window.name == name]
    return matches[0] if matches else None


def pace_hz(capture):
    for name in WINDOWS:
        key = window_key(capture.windows, name)
        if key is None:
            continue
        summary = timeline(capture.windows[key])
        if summary['hz'] is not None:
            return summary['hz'], name
    return capture.display.active_hz, 'activeMode'


def load_capture(path, blur_label):
    path = Path(path)
    gfx = path / 'gfxinfo.txt'
    sf = path / 'SurfaceFlinger.txt'
    if not gfx.is_file() or not sf.is_file():
        raise CaptureError(f'{path}: need gfxinfo.txt and SurfaceFlinger.txt')
    scenario_file = path / 'scenario.txt'
    scenario = scenario_file.read_text().strip() if scenario_file.is_file() else path.name
    label_file = path / 'blur.txt'
    if label_file.is_file():
        blur_label = label_file.read_text().strip() or blur_label
    return Capture(
        path, scenario, blur_label,
        parse_gfxinfo(gfx.read_text(errors='replace')),
        parse_surface_flinger(sf.read_text(errors='replace')))


def slow_pct(window):
    if not window.total:
        return None
    return 100.0 * window.slow100 / window.total


def composition_for(display, name):
    hits = [(layer, mode) for layer, mode in sorted(display.composition.items()) if name in layer]
    if not hits:
        return 'n/a'
    return ', '.join(f'{layer}={mode}' for layer, mode in hits)


def wakeup_text(display):
    if display.early_count is None and not display.wakeups:
        return 'n/a'
    count = display.early_count if display.early_count is not None else len(display.wakeups)
    if not display.wakeups:
        return str(count)
    parts = [f'{item.trace} start={str(item.start).lower()}' for item in display.wakeups]
    return f'{count} ' + '; '.join(parts)


def report_capture(capture, role):
    lines = [
        f'role: {role}',
        f'scenario: {capture.scenario}',
        f'blur_label: {capture.blur_label}',
        f'active_hz: {fmt_hz(capture.display.active_hz)}',
        f'ceiling_hz: {fmt_hz(capture.display.ceiling_hz)}',
        f'render_hz: {fmt_hz(capture.display.render_hz)}',
        f'sf_duration_ns: {fmt_num(capture.display.sf_ns)}',
        f'early_sf_duration_ns: {fmt_num(capture.display.early_sf_ns)}',
        f'shade_blur_radius: {fmt_num(capture.display.shade_blur)}',
        f'shade_blur_scale: {fmt_num(capture.display.shade_blur_scale)}',
        f'early_wakeup: {wakeup_text(capture.display)}',
    ]
    for name in WINDOWS:
        lines.append(f'composition.{name}: {composition_for(capture.display, name)}')
        key = window_key(capture.windows, name)
        if key is None:
            lines.append(f'{name}: missing')
            continue
        window = capture.windows[key]
        summary = timeline(window)
        lines.append(
            f'{name} histogram: frames={fmt_num(window.total)} janky={fmt_num(window.janky)} '
            f'p99={fmt_num(window.p99_ms)}ms slow100={window.slow100} '
            f'deadline_missed={fmt_num(window.deadline_missed)} '
            f'stats_start_monotonic_ns={fmt_num(window.stats_since_ns)}')
        if not summary['frames']:
            lines.append(f'{name} frametimeline: no complete frames')
            continue
        missed_pct = 100 * summary['missed'] / summary['frames']
        lines.append(
            f'{name} frametimeline: frames={summary["frames"]} '
            f'missed_deadline={summary["missed"]} ({missed_pct:.3f}%) '
            f'hz={fmt_hz(summary["hz"])} p50={fmt_ms(summary["p50"])} '
            f'p95={fmt_ms(summary["p95"])} p99={fmt_ms(summary["p99"])} '
            f'gpu_p50={fmt_ms(summary["gpu_p50"])} gpu_p99={fmt_ms(summary["gpu_p99"])} '
            f'gpu_after_deadline={summary["gpu_late"]} '
            f'present_p50={fmt_ms(summary["present_p50"])} '
            f'present_p99={fmt_ms(summary["present_p99"])} present_n={summary["present_n"]}')
        first = summary['first']
        if first is None:
            lines.append(f'{name} first_retained_frame: n/a')
        else:
            lines.append(
                f'{name} first_retained_frame: duration={fmt_ms(first["duration_ms"])} '
                f'deadline_slack={fmt_ms(first["slack_ms"])} gpu={fmt_ms(first["gpu_ms"])}')
    return lines


def compare_captures(normal, reduced):
    lines = [f'=== {normal.scenario} ===']
    reasons = []
    if normal.scenario != reduced.scenario:
        reasons.append('scenario')
    normal_hz, normal_src = pace_hz(normal)
    reduced_hz, reduced_src = pace_hz(reduced)
    lines.append(f'frame_hz.normal: {fmt_hz(normal_hz)} ({normal_src})')
    lines.append(f'frame_hz.reduced: {fmt_hz(reduced_hz)} ({reduced_src})')
    if not close_hz(normal_hz, reduced_hz):
        reasons.append('frame refresh')
    if not close_hz(normal.display.ceiling_hz, reduced.display.ceiling_hz):
        reasons.append('refresh ceiling')
    lines.append(f'blur_radius.normal: {fmt_num(normal.display.shade_blur)}')
    lines.append(f'blur_radius.reduced: {fmt_num(reduced.display.shade_blur)}')
    lines.extend(report_capture(normal, 'normal'))
    lines.extend(report_capture(reduced, 'reduced'))
    deltas = []
    for name in WINDOWS:
        left = window_key(normal.windows, name)
        right = window_key(reduced.windows, name)
        if left is None or right is None:
            reasons.append(f'{name} missing')
            lines.append(f'{name} delta: missing')
            continue
        a = timeline(normal.windows[left])
        b = timeline(reduced.windows[right])
        if not a['frames'] or not b['frames']:
            reasons.append(f'{name} missing frames')
            continue
        if not close_hz(a['hz'], b['hz']):
            if 'frame refresh' not in reasons:
                reasons.append(f'{name} frame refresh')
            continue
        if reasons:
            continue
        a_pct = 100 * a['missed'] / a['frames']
        b_pct = 100 * b['missed'] / b['frames']
        deltas.append(f'{name} missed_deadline_pp: {b_pct - a_pct:.3f}')
        if a['p99'] is not None and b['p99'] is not None:
            deltas.append(f'{name} frametimeline_p99_ms_delta: {b["p99"] - a["p99"]:.3f}')
        if a['gpu_p99'] is not None and b['gpu_p99'] is not None:
            deltas.append(f'{name} gpu_p99_ms_delta: {b["gpu_p99"] - a["gpu_p99"]:.3f}')
        a_slow = slow_pct(normal.windows[left])
        b_slow = slow_pct(reduced.windows[right])
        if a_slow is not None and b_slow is not None:
            deltas.append(f'{name} slow100_pct_delta: {b_slow - a_slow:.3f}')
    if reasons:
        lines.append(
            'verdict: unmatched ' + ', '.join(reasons) +
            '; blur and refresh left unchanged')
    else:
        lines.extend(deltas)
        if normal.display.shade_blur is None or reduced.display.shade_blur is None:
            blur = 'shade blur radius missing from a dump'
        elif normal.display.shade_blur == reduced.display.shade_blur:
            blur = 'observed shade blur radii match'
        else:
            blur = 'observed shade blur radii differ'
        lines.append(
            f'verdict: matched refresh; {blur}; comparison only; '
            'blur and refresh left unchanged')
    return lines


def is_capture(path):
    return (Path(path) / 'gfxinfo.txt').is_file()


def run_pairs(normal, reduced):
    normal = Path(normal)
    reduced = Path(reduced)
    if is_capture(normal) or is_capture(reduced):
        if not (is_capture(normal) and is_capture(reduced)):
            raise CaptureError('compare two capture directories or two run directories')
        return [compare_captures(load_capture(normal, 'normal'), load_capture(reduced, 'reduced'))]
    pairs = []
    seen = False
    for scenario in SCENARIOS:
        left = normal / scenario
        right = reduced / scenario
        if not left.is_dir() and not right.is_dir():
            continue
        seen = True
        if not left.is_dir() or not right.is_dir():
            missing = 'normal' if not left.is_dir() else 'reduced'
            pairs.append([f'=== {scenario} ===', f'incomplete: missing {missing}'])
            continue
        pairs.append(compare_captures(load_capture(left, 'normal'), load_capture(right, 'reduced')))
    if not seen:
        raise CaptureError(f'{normal} and {reduced}: no capture files or scenario directories')
    return pairs


def emit(blocks):
    text = '\n\n'.join('\n'.join(block) for block in blocks)
    print(text)
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    report = sub.add_parser('report', help='summarize one capture directory')
    report.add_argument('capture', type=Path)
    compare = sub.add_parser('compare', help='compare a normal capture with a reduced-blur capture')
    compare.add_argument('normal', type=Path)
    compare.add_argument('reduced', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.cmd == 'report':
            emit([report_capture(load_capture(args.capture, 'unspecified'), 'capture')])
        else:
            emit(run_pairs(args.normal, args.reduced))
    except CaptureError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
