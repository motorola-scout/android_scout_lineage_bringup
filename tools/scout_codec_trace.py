#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Correlate MediaTek codec ownership with fence retries, freeze, doze and release.

Host-side reader for logcat plus optional dumpsys media.resource_manager and
batterystats text. It does not talk to a device.

The December 15 capture shows c2.mtk.avc.decoder still owned by Next Player
after video accounting stopped, while C2MtkBufferManager polled one fence until
release joined the fetch thread. That pattern does not justify a frameworks
teardown change: release already stops the worker, and dropping the codec at
surface destroy would cut off background playback the owner had not released.
"""
import argparse
import bisect
from collections import defaultdict
from pathlib import Path
import re
import sys

LOGCAT = re.compile(
    r'^(\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\s+(\d+)\s+(\d+)\s+[VDIWEF]\s+(.*?)\s*:\s?(.*)$')
BATTERY = re.compile(r'^\s*(\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\s+\d+\s+(.*)$')
RESOURCE = re.compile(
    r'^\s*(\d\d-\d\d \d\d:\d\d:\d\d)\s+'
    r'(addResource|removeResource|markClientForPendingRemoval)\((.*)\)\s*$')
FENCE = re.compile(r'^\[(\S+)\] fetchNewBlock: wait fence (\S+) failed\. ret (\d+)$')
IDLE = re.compile(
    r'over 5000ms not request from VCodec but callback hooked, slow BM fetch thread\. '
    r'Last get time was (\d+)ms ago, block status\((\d+), (\d+), (\d+)\)\.')
DEQUEUE = re.compile(r'last successful dequeue was (\d+) us ago')
PROC = re.compile(r'\[(?:\d+),(\d+),(\d+),([^,\]]+)')
FREEZE = re.compile(r'\[(\d+),([^,\]]+)')
SURFACE = re.compile(r'surfaceDestroyed')
MEDIA_NAME = re.compile(r'\[([^\]#]+)')
ON_RELEASE = re.compile(r'^\[(\S+)\] onRelease$')
STOP_FETCH = re.compile(r'^\[(\S+)\] stopFetchThread\b')
INSTANCES = re.compile(r'Number of instances decreased to (\d+)\(([^)]+)\)')
SERVICE_STOP = re.compile(r'\[(?:\d+,)?(\d+,)?([^,\]]+)')
VIDEO = re.compile(r'([+-])state=(\d+):"video"')
VIDEO_TOKEN = re.compile(r'(?<!\S)([+-])video(?!\S)')
LONGWAKE = re.compile(r'([+-])longwake=(u\d+a\d+):"([^"]+)"')
RUNNING = re.compile(r'(?<!\S)([+-])running(?!\S)')
SCREEN_TOKEN = re.compile(r'(?<!\S)([+-])screen(?!\S)')
PID_CID = re.compile(r'pid (\d+).*?clientId (-?\d+)')
RES_NAME = re.compile(r'resources\s+(.*)$')

# Retries after playback has stopped. Short in-flight waits around release stay quiet.
SUSTAINED_COUNT = 8
SUSTAINED_SPAN_MS = 1000
SUSTAINED_RATE = 2.0
PROMPT_RELEASE_MS = 1000
POST_RELEASE_MS = 2000
CAPTURE_NAMES = ('all.log', 'extra.txt', 'batterystats.txt', 'suspend.txt')


def parse_ts(text):
    parts = text.strip().split(' ')
    month, day = (int(n) for n in parts[0].split('-'))
    clock, frac = (parts[1].split('.') + ['0'])[:2]
    hour, minute, second = (int(n) for n in clock.split(':'))
    milli = int(frac.ljust(3, '0')[:3])
    return (month, day, hour, minute, second, milli)


def ts_ms(ts):
    month, day, hour, minute, second, milli = ts
    return ((((month * 31 + day) * 24 + hour) * 60 + minute) * 60 + second) * 1000 + milli


def fmt_ts(ts):
    month, day, hour, minute, second, milli = ts
    return f'{month:02d}-{day:02d} {hour:02d}:{minute:02d}:{second:02d}.{milli:03d}'


def add_ms(ts, delta):
    total = ts_ms(ts) + delta
    milli = total % 1000
    total //= 1000
    second = total % 60
    total //= 60
    minute = total % 60
    total //= 60
    hour = total % 24
    total //= 24
    day = total % 31
    month = total // 31
    if day == 0:
        day = 31
        month -= 1
    return (month, day, hour, minute, second, milli)


def android_uid(token):
    user, app = re.fullmatch(r'u(\d+)a(\d+)', token).groups()
    return int(user) * 100000 + 10000 + int(app)


def video_rank(name):
    lowered = name.lower()
    if any(token in lowered for token in ('aac', 'mp3', 'opus', 'vorbis', 'flac', 'amr', 'g711', 'gsm')):
        return 3
    if any(token in lowered for token in ('avc', 'hevc', 'h264', 'h265', 'vp8', 'vp9', 'mpeg4', 'av1', 'video')):
        return 0
    if lowered.startswith('c2.mtk.'):
        return 1
    return 2


class Trace:
    def __init__(self):
        self.has_logcat = False
        self.fences = []
        self.idles = []
        self.dequeues = []
        self.releases = []
        self.names = []
        self.packages = {}
        self.uids = {}
        self.freezes = []
        self.surfaces = []
        self.services = []
        self.video = []
        self.wakelocks = []
        self.doze = []
        self.screen = []
        self.running = []
        self.suspend = []
        self.clients = defaultdict(lambda: {'uid': None, 'adds': [], 'closes': []})


def parse_file(path, trace):
    with path.open(errors='replace') as handle:
        for line in handle:
            parse_line(line.rstrip('\n'), trace)


def parse_line(line, trace):
    log = LOGCAT.match(line)
    if log:
        trace.has_logcat = True
        ts, pid, tid, tag, msg = log.groups()
        stamp = parse_ts(ts)
        pid, tid = int(pid), int(tid)
        tag = tag.strip()
        consume_log(trace, stamp, pid, tid, tag, msg.strip())
        return
    battery = BATTERY.match(line)
    if battery:
        consume_battery(trace, parse_ts(battery.group(1)), battery.group(2))
        return
    resource = RESOURCE.match(line)
    if resource:
        consume_resource(trace, parse_ts(resource.group(1)), resource.group(2), resource.group(3))


def consume_log(trace, ts, pid, tid, tag, msg):
    fence = FENCE.match(msg)
    if fence and tag == 'C2MtkBufferManager':
        block, fence_id, ret = fence.groups()
        trace.fences.append((ts, pid, tid, block, fence_id, int(ret)))
        return
    idle = IDLE.search(msg)
    if idle and tag == 'C2MtkBufferManager':
        last_get, *status = (int(n) for n in idle.groups())
        trace.idles.append((ts, pid, tid, last_get, tuple(status)))
        return
    dequeue = DEQUEUE.search(msg)
    if dequeue and tag == 'C2BqBuffer':
        trace.dequeues.append((ts, pid, tid, int(dequeue.group(1))))
        return
    if tag == 'C2MtkVdec' and (match := ON_RELEASE.match(msg)):
        trace.releases.append((ts, pid, tid, 'onRelease', match.group(1), None))
    elif tag == 'C2MtkBufferManager' and (match := STOP_FETCH.match(msg)):
        trace.releases.append((ts, pid, tid, 'stopFetch', match.group(1), None))
    elif tag == 'C2MtkBufferManager' and msg == 'C2MtkBMFetchThread terminated':
        trace.releases.append((ts, pid, tid, 'terminated', None, None))
    elif tag == 'C2MtkVdec' and 'Number of instances decreased' in msg and (match := INSTANCES.search(msg)):
        trace.names.append((ts, pid, match.group(2)))
    elif tag == 'MediaCodec' and (match := MEDIA_NAME.search(msg)):
        trace.names.append((ts, pid, match.group(1)))
    elif tag == 'am_proc_start' and (match := PROC.search(msg)):
        proc, uid, package = int(match.group(1)), int(match.group(2)), match.group(3)
        trace.packages[proc] = package
        trace.uids[proc] = uid
    elif tag in ('am_freeze', 'am_unfreeze') and (match := FREEZE.search(msg)):
        proc, package = int(match.group(1)), match.group(2)
        trace.packages.setdefault(proc, package)
        trace.freezes.append((ts, proc, tag == 'am_freeze'))
    elif tag == 'surfaceview_callback' and SURFACE.search(msg):
        trace.surfaces.append((ts, pid))
    elif tag in ('am_foreground_service_stop', 'am_stop_idle_service') and (match := SERVICE_STOP.search(msg)):
        trace.services.append((ts, match.group(2).split('/')[0], tag))
    elif tag == 'PowerManagerService' and msg.startswith('Going to sleep'):
        trace.doze.append((ts, False))
    elif tag == 'PowerManagerService' and msg.startswith('Waking up'):
        trace.doze.append((ts, True))
    elif tag == 'screen_toggled' and msg[:1] in '01':
        trace.screen.append((ts, msg.startswith('1')))
    elif 'PM: suspend entry' in msg:
        trace.suspend.append((ts, 'entry'))
    elif 'PM: suspend exit' in msg:
        trace.suspend.append((ts, 'exit'))


def consume_battery(trace, ts, rest):
    video = VIDEO.search(rest)
    token = VIDEO_TOKEN.search(rest)
    if video and token and video.group(1) == token.group(1):
        trace.video.append((ts, int(video.group(2)), video.group(1) == '+'))
    wake = LONGWAKE.search(rest)
    if wake and 'ExoPlayer' in wake.group(3):
        trace.wakelocks.append((ts, android_uid(wake.group(2)), wake.group(1) == '+'))
    running = RUNNING.search(rest)
    if running:
        trace.running.append((ts, running.group(1) == '+'))
    screen = SCREEN_TOKEN.search(rest)
    if screen:
        trace.screen.append((ts, screen.group(1) == '+'))


def consume_resource(trace, ts, op, body):
    ident = PID_CID.search(body)
    if not ident:
        return
    key = (int(ident.group(1)), ident.group(2))
    client = trace.clients[key]
    uid = re.search(r'uid (\d+)', body)
    if uid:
        client['uid'] = int(uid.group(1))
    if op == 'addResource':
        name = RES_NAME.search(body)
        if name:
            client['adds'].append((ts, name.group(1).strip()))
    elif op == 'removeResource':
        name = RES_NAME.search(body)
        client['closes'].append((ts, name.group(1).strip() if name else None))
    else:
        client['closes'].append((ts, None))


def intervals(events):
    """Fold (ts, uid, active) edges into closed and still-open intervals."""
    opened = {}
    closed = []
    for ts, uid, active in sorted(events, key=lambda item: ts_ms(item[0])):
        if active:
            opened.setdefault(uid, ts)
        elif uid in opened:
            closed.append((uid, opened.pop(uid), ts))
    return closed, opened


def latest_end(closed, uid, last):
    ends = [end for owner, _start, end in closed if owner == uid and ts_ms(end) <= ts_ms(last)]
    return max(ends, key=ts_ms) if ends else None


def still_active(closed, opened, uid, last):
    if uid in opened and ts_ms(opened[uid]) <= ts_ms(last):
        return True
    return any(owner == uid and ts_ms(start) <= ts_ms(last) <= ts_ms(end)
               for owner, start, end in closed)


def freeze_intervals(events, pid):
    start = None
    found = []
    for ts, owner, frozen in sorted(events, key=lambda item: ts_ms(item[0])):
        if owner != pid:
            continue
        if frozen:
            start = start or ts
        elif start is not None:
            found.append((start, ts))
            start = None
    if start is not None:
        found.append((start, None))
    return found


def contains(found, ts):
    moment = ts_ms(ts)
    return any(ts_ms(start) <= moment and (end is None or moment < ts_ms(end)) for start, end in found)


def state_counts(events, stamps):
    """Count samples whose latest preceding event is off, on, or unknown."""
    events = sorted(events, key=lambda item: ts_ms(item[0]))
    times = [ts_ms(ts) for ts, _on in events]
    off = on = unknown = 0
    for stamp in stamps:
        index = bisect.bisect_right(times, ts_ms(stamp)) - 1
        if index < 0:
            unknown += 1
        elif events[index][1]:
            on += 1
        else:
            off += 1
    return off, on, unknown


def resource_span(client, predicate):
    starts = [ts for ts, name in client['adds'] if predicate(name)]
    if not starts:
        return None
    specific = [ts for ts, name in client['closes'] if name and predicate(name)]
    full = [ts for ts, name in client['closes'] if name is None]
    if specific:
        end = max(specific, key=ts_ms)
    elif full:
        end = max(full, key=ts_ms)
    else:
        end = None
    return min(starts, key=ts_ms), end


def choose_client(trace, pid, first, last):
    best = None
    for (owner, client_id), client in trace.clients.items():
        if pid is not None and owner != pid:
            continue
        span = resource_span(client, lambda name: 'video-codec' in name and not name.startswith('battery/'))
        if span is None:
            continue
        start, end = span
        overlaps = ts_ms(start) <= ts_ms(last) and (end is None or ts_ms(end) + 1000 >= ts_ms(first))
        if not overlaps:
            continue
        hardware = any('hw-video-codec' in name for _ts, name in client['adds'])
        rank = (0 if hardware else 1, -(ts_ms(end) if end else 10**18))
        if best is None or rank < best[0]:
            best = (rank, owner, client_id, client, span)
    return None if best is None else best[1:]


def series_key(row):
    _ts, pid, tid, block, fence, ret = row
    return pid, tid, block, fence, ret


def near(ts, other, window):
    return other is not None and abs(ts_ms(ts) - ts_ms(other)) <= window


def in_span(ts, first, last, pad=5000):
    return ts_ms(first) - pad <= ts_ms(ts) <= ts_ms(last) + pad


def teardown_time(stamps, first, last):
    """Prefer the teardown that follows the retries, else the latest one just before them."""
    inside = [ts for ts in stamps if in_span(ts, first, last)]
    if not inside:
        return None
    after = [ts for ts in inside if ts_ms(ts) >= ts_ms(last)]
    return min(after, key=ts_ms) if after else max(inside, key=ts_ms)


def build_series(trace):
    grouped = defaultdict(list)
    for row in trace.fences:
        grouped[series_key(row)].append(row)
    built = []
    for key, rows in grouped.items():
        rows.sort(key=lambda row: ts_ms(row[0]))
        pid, tid, block, fence, ret = key
        built.append(describe_series(trace, pid, tid, block, fence, ret, rows))
    built.sort(key=lambda item: ts_ms(item['first']))
    return built


def describe_series(trace, pid, tid, block, fence, ret, rows):
    first, last = rows[0][0], rows[-1][0]
    idles = [row for row in trace.idles if row[1] == pid and row[2] == tid]
    dequeues = [row for row in trace.dequeues if row[1] == pid and row[2] == tid]
    stops = [row for row in trace.releases if row[1] == pid and row[3] == 'stopFetch' and row[4] == block]
    ends = [row for row in trace.releases if row[1] == pid and row[2] == tid and row[3] == 'terminated']
    release_at = teardown_time([row[0] for row in trace.releases if row[1] == pid and row[3] == 'onRelease'], first, last)
    stop_at = teardown_time([row[0] for row in stops], first, last)
    end_at = teardown_time([row[0] for row in ends], first, last)
    anchor = end_at or stop_at or release_at or last
    names = [(ts, owner, name) for ts, owner, name in trace.names if near(ts, anchor, 2000)]
    names.sort(key=lambda item: (video_rank(item[2]), abs(ts_ms(item[0]) - ts_ms(anchor))))
    codec = names[0][2] if names else None
    owner = next((owner for _ts, owner, name in names if name == codec and owner != pid), None)
    if owner is None and names and names[0][1] != pid:
        owner = names[0][1]
    client = choose_client(trace, owner, first, last)
    if owner is None and client is not None:
        owner = client[0]
    if client is None and owner is not None:
        client = choose_client(trace, owner, first, last)
    uid = trace.uids.get(owner)
    if uid is None and client is not None:
        uid = client[2]['uid']
    package = trace.packages.get(owner)
    implied = None
    if idles:
        sample = max(idles, key=lambda row: row[3])
        implied = add_ms(sample[0], -sample[3])
    video_closed, video_open = intervals(trace.video)
    wake_closed, wake_open = intervals(trace.wakelocks)
    stop_video = None if uid is None or still_active(video_closed, video_open, uid, last) else latest_end(video_closed, uid, last)
    stop_wake = None if uid is None or still_active(wake_closed, wake_open, uid, last) else latest_end(wake_closed, uid, last)
    markers = [stamp for stamp in (stop_video, stop_wake, implied) if stamp is not None]
    stop_at_play = min(markers, key=ts_ms) if markers else None
    after = [row for row in rows if stop_at_play is not None and ts_ms(row[0]) >= ts_ms(stop_at_play)]
    release_stamp = min((stamp for stamp in (release_at, stop_at) if stamp is not None), default=None, key=ts_ms)
    post_release = [row for row in rows if release_stamp is not None and ts_ms(row[0]) > ts_ms(release_stamp) + POST_RELEASE_MS]
    owner_freezes = freeze_intervals(trace.freezes, owner) if owner is not None else []
    worker_freezes = freeze_intervals(trace.freezes, pid)
    relevant = [span for span in owner_freezes
                if ts_ms(span[0]) <= ts_ms(last) and (span[1] is None or ts_ms(span[1]) >= ts_ms(first))]
    thaw = [ts_ms(end) for _start, end in relevant if end is not None]
    buckets = {'before': 0, 'frozen': 0, 'after': 0}
    for row in rows:
        if contains(relevant, row[0]):
            buckets['frozen'] += 1
        elif thaw and ts_ms(row[0]) >= max(thaw):
            buckets['after'] += 1
        else:
            buckets['before'] += 1
    doze_off, doze_on, doze_unknown = state_counts(trace.doze, [row[0] for row in rows])
    screen_off, screen_on, screen_unknown = state_counts(trace.screen, [row[0] for row in rows])
    span = max(ts_ms(last) - ts_ms(first), 0)
    after_span = (ts_ms(after[-1][0]) - ts_ms(after[0][0])) if len(after) > 1 else 0
    after_rate = (len(after) - 1) / (after_span / 1000) if after_span else float(len(after))
    sustained = (len(after) >= SUSTAINED_COUNT and after_span >= SUSTAINED_SPAN_MS and after_rate >= SUSTAINED_RATE)
    prompt = release_stamp is not None and stop_at_play is not None and ts_ms(release_stamp) - ts_ms(stop_at_play) <= PROMPT_RELEASE_MS
    if post_release:
        verdict = 'polling-after-release'
    elif sustained and not prompt:
        verdict = 'polling-after-stop'
    else:
        verdict = 'quiet'
    surface = max((ts for ts, proc in trace.surfaces if proc == owner and ts_ms(ts) <= ts_ms(last)), default=None, key=ts_ms)
    service = [row for row in trace.services if package is not None and row[1] == package]
    window_running = sum(1 for ts, _on in trace.running if ts_ms(first) <= ts_ms(ts) <= ts_ms(last))
    suspend_entries = sum(1 for item in trace.suspend
                          if isinstance(item, tuple) and item[1] == 'entry'
                          and ts_ms(first) <= ts_ms(item[0]) <= ts_ms(last))
    return {
        'worker_pid': pid, 'worker_tid': tid, 'block': block, 'fence': fence, 'ret': ret,
        'retries': len(rows), 'first': first, 'last': last,
        'rate': ((len(rows) - 1) / (span / 1000) if span else float(len(rows))),
        'idle_hooks': len(idles),
        'last_get_max': max((row[3] for row in idles), default=None),
        'block_status': idles[-1][4] if idles else None,
        'dequeue_max_us': max((row[3] for row in dequeues), default=None),
        'owner_pid': owner, 'owner_uid': uid, 'owner_package': package, 'codec': codec,
        'client_id': None if client is None else client[1],
        'instance': None if client is None else client[3],
        'stop_video': stop_video, 'stop_wakelock': stop_wake, 'stop_implied': implied,
        'surface': surface, 'release': release_at, 'fetch_stop': stop_at, 'fetch_end': end_at,
        'buckets': buckets, 'worker_frozen': any(contains(worker_freezes, row[0]) for row in rows),
        'doze_off': doze_off, 'doze_on': doze_on, 'doze_unknown': doze_unknown,
        'screen_off': screen_off, 'screen_on': screen_on, 'screen_unknown': screen_unknown,
        'running_edges': window_running, 'suspend_entries': suspend_entries,
        'service_stops': service, 'verdict': verdict, 'prompt': prompt,
    }


def finding(item):
    if item['verdict'] == 'quiet':
        return 'No sustained single-fence polling after playback accounting stopped.'
    owner = item['owner_package'] or (f"pid {item['owner_pid']}" if item['owner_pid'] else 'an unresolved client')
    codec = item['codec'] or 'the decoder'
    if item['verdict'] == 'polling-after-release':
        return (f'{codec} kept polling one fence after onRelease in the codec process. '
                'Frameworks teardown stays unchanged; the remaining loop is the vendor fetch thread.')
    frozen = item['buckets']['frozen']
    before = item['buckets']['before']
    if item['worker_frozen']:
        where = 'The codec worker itself was frozen during part of the loop. '
    elif frozen:
        where = 'The codec worker stayed in a different process from the frozen owner. '
    else:
        where = ''
    return (f'{owner} kept {codec} after playback accounting stopped. '
            f'The codec process polled one fence until release: {before} retries before the owner froze '
            f'and {frozen} while it was frozen. {where}'
            'Release joined the fetch thread. Frameworks teardown stays unchanged: release already stops this worker, '
            'and releasing at surface destroy would cut off background playback the owner had not released.')


def format_report(paths, series):
    verdicts = [item['verdict'] for item in series]
    verdict = 'polling-after-release' if 'polling-after-release' in verdicts else (
        'polling-after-stop' if 'polling-after-stop' in verdicts else 'quiet')
    lines = [
        'codec-trace',
        f'inputs: {len(paths)}',
        f'verdict: {verdict}',
        f'series-count: {len(series)}',
        'frameworks-teardown: unchanged',
    ]
    for index, item in enumerate(series, 1):
        prefix = f'series {index} '
        def put(key, value):
            if value is not None:
                lines.append(f'{prefix}{key}: {value}')
        put('verdict', item['verdict'])
        put('worker-pid', item['worker_pid'])
        put('worker-tid', item['worker_tid'])
        put('block', item['block'])
        put('fence', item['fence'])
        put('ret', item['ret'])
        put('retries', item['retries'])
        put('first', fmt_ts(item['first']))
        put('last', fmt_ts(item['last']))
        put('rate-per-s', f"{item['rate']:.1f}")
        put('idle-hooks', item['idle_hooks'])
        put('last-get-ms-max', item['last_get_max'])
        if item['block_status'] is not None:
            put('block-status', ','.join(str(n) for n in item['block_status']))
        put('dequeue-stall-us-max', item['dequeue_max_us'])
        put('owner-pid', item['owner_pid'])
        put('owner-uid', item['owner_uid'])
        put('owner-package', item['owner_package'])
        put('codec', item['codec'])
        put('client-id', item['client_id'])
        if item['instance'] is not None:
            start, end = item['instance']
            put('instance-start', fmt_ts(start))
            put('instance-end', None if end is None else fmt_ts(end))
        put('stop-video', None if item['stop_video'] is None else fmt_ts(item['stop_video']))
        put('stop-wakelock', None if item['stop_wakelock'] is None else fmt_ts(item['stop_wakelock']))
        put('stop-implied', None if item['stop_implied'] is None else fmt_ts(item['stop_implied']))
        put('surface-destroyed', None if item['surface'] is None else fmt_ts(item['surface']))
        put('release', None if item['release'] is None else fmt_ts(item['release']))
        put('fetch-stop', None if item['fetch_stop'] is None else fmt_ts(item['fetch_stop']))
        put('fetch-terminated', None if item['fetch_end'] is None else fmt_ts(item['fetch_end']))
        if item['fetch_stop'] is not None and item['fetch_end'] is not None:
            put('stop-to-terminate-ms', ts_ms(item['fetch_end']) - ts_ms(item['fetch_stop']))
        markers = [item['stop_video'], item['stop_wakelock'], item['stop_implied']]
        markers = [stamp for stamp in markers if stamp is not None]
        if markers and item['release'] is not None:
            put('stop-to-release-s', f"{(ts_ms(item['release']) - ts_ms(min(markers, key=ts_ms))) / 1000:.1f}")
        put('retries-before-freeze', item['buckets']['before'])
        put('retries-while-frozen', item['buckets']['frozen'])
        put('retries-after-thaw', item['buckets']['after'])
        put('worker-frozen', 'yes' if item['worker_frozen'] else 'no')
        put('doze-retries', item['doze_off'])
        put('awake-retries', item['doze_on'])
        put('doze-unknown', item['doze_unknown'])
        put('screen-off-retries', item['screen_off'])
        put('screen-on-retries', item['screen_on'])
        put('screen-unknown', item['screen_unknown'])
        put('running-edges', item['running_edges'])
        put('suspend-entries', item['suspend_entries'])
        if item['suspend_entries'] == 0 and item['running_edges'] == 0:
            put('suspend-residency', 'unmeasured')
        for ts, _package, kind in item['service_stops']:
            put('service-stop', f"{fmt_ts(ts)} {kind}")
        put('finding', finding(item))
    if not series:
        lines.append('finding: No MediaTek fence timeouts in the supplied logs.')
    return '\n'.join(lines) + '\n'


def capture_files(root):
    return [root / name for name in CAPTURE_NAMES if (root / name).is_file()]


def analyze(paths):
    trace = Trace()
    for path in paths:
        parse_file(path, trace)
    if not trace.has_logcat:
        raise ValueError("No threadtime logcat records found in the supplied files")
    return build_series(trace)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='*', type=Path, help='logcat, resource-manager or batterystats text')
    parser.add_argument('--capture', type=Path, help='directory containing all.log and optional companions')
    args = parser.parse_args(argv)
    paths = []
    if args.capture:
        if not args.capture.is_dir():
            print(f'{args.capture}: not a directory', file=sys.stderr)
            return 1
        paths.extend(capture_files(args.capture))
    paths.extend(args.files)
    if not paths:
        print('usage: scout_codec_trace.py --capture DIR [FILE ...]', file=sys.stderr)
        return 1
    missing = [path for path in paths if not path.is_file()]
    if missing:
        print('\n'.join(f'{path}: unreadable' for path in missing), file=sys.stderr)
        return 1
    try:
        series = analyze(paths)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(format_report(paths, series), end='')
    verdicts = {item['verdict'] for item in series}
    return 2 if verdicts & {'polling-after-stop', 'polling-after-release'} else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
