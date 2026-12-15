# SPDX-License-Identifier: Apache-2.0
"""Host tests for scout_shade_compare.py. No device and no settings writes."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import scout_shade_compare as shade

DIAG = Path(__file__).resolve().parents[4] / 'Diagnostics/device/ux-20261215-080725'
TOOL = TOOLS / 'scout_shade_compare.py'
HEADER = (
    'Flags,FrameTimelineVsyncId,IntendedVsync,Vsync,InputEventId,HandleInputStart,'
    'AnimationStart,PerformTraversalsStart,DrawStart,FrameDeadline,FrameStartTime,'
    'FrameInterval,WorkloadTarget,AnimationTime,SyncQueued,SyncStart,'
    'IssueDrawCommandsStart,SwapBuffers,FrameCompleted,DequeueBufferDuration,'
    'QueueBufferDuration,GpuCompleted,SwapBuffersCompleted,DisplayPresentTime,'
    'CommandSubmissionCompleted,'
)


def frame_row(intended, duration_ms, interval=16_666_667, gpu_ms=2, present='after'):
    deadline = intended + 20_000_000
    completed = intended + int(duration_ms * 1_000_000)
    draw = intended + 2_000_000
    gpu = draw + int(gpu_ms * 1_000_000)
    if present == 'zero':
        shown = 0
    elif present == 'before':
        shown = intended - 1_000_000
    else:
        shown = completed + 1_000_000
    cols = {
        'Flags': 0,
        'FrameTimelineVsyncId': 1,
        'IntendedVsync': intended,
        'Vsync': intended,
        'InputEventId': 0,
        'HandleInputStart': intended,
        'AnimationStart': intended,
        'PerformTraversalsStart': intended,
        'DrawStart': draw,
        'FrameDeadline': deadline,
        'FrameStartTime': intended,
        'FrameInterval': interval,
        'WorkloadTarget': 20_000_000,
        'AnimationTime': intended,
        'SyncQueued': intended,
        'SyncStart': intended,
        'IssueDrawCommandsStart': draw,
        'SwapBuffers': draw,
        'FrameCompleted': completed,
        'DequeueBufferDuration': 1,
        'QueueBufferDuration': 1,
        'GpuCompleted': gpu,
        'SwapBuffersCompleted': completed,
        'DisplayPresentTime': shown,
        'CommandSubmissionCompleted': draw,
    }
    names = [name.strip() for name in HEADER.split(',') if name.strip()]
    return ','.join(str(cols[name]) for name in names) + ','


def gfxinfo(shade_rows, bar_rows, shade_hist='5ms=1 101ms=0', bar_hist='5ms=1 150ms=0',
            shade_total=1, bar_total=1, shade_p99=10, bar_p99=8):
    def block(name, rows, hist, total, p99):
        body = '\n'.join(rows)
        return f"""Window: {name}
Stats since: 1000000000ns
Total frames rendered: {total}
Janky frames: 0 (0.00%)
99th percentile: {p99}ms
Number Frame deadline missed: 0
HISTOGRAM: {hist}
GPU HISTOGRAM: 1ms=1 4950ms=0

---PROFILEDATA---
{HEADER}
{body}
---PROFILEDATA---
"""
    return (
        '** Graphics info for pid 2130 [com.android.systemui] **\n'
        + block('NotificationShade', shade_rows, shade_hist, shade_total, shade_p99)
        + block('StatusBar', bar_rows, bar_hist, bar_total, bar_p99)
    )


def surface(hz=60, ceiling=60, blur=96, scale='0.95', wakeup=True, shade_comp='CLIENT',
            bar_comp='CLIENT'):
    wake = (
        ' Early Wakeup Requests (count=1):\n'
        '   EarlyWakeupInfo{token: binder:0x1, trace: com.android.systemui.statusbar.BlurUtils::setPersistentEarlyWakeup, isStartRequest: true}\n'
        if wakeup else
        ' Early Wakeup Requests (count=0):\n'
    )
    return f"""           SF duration:  15600000 ns	   early SF duration:  27600000 ns
    renderRate={hz:.2f} Hz
    activeMode={{id=2, hwcId=2, resolution=1220x2712, vsyncRate={hz:.2f} Hz, dpi=445.61x445.99, group=0}}
    displayManagerPolicy={{defaultModeId=2, primaryRanges={{physical=[0.00 Hz, {ceiling:.2f} Hz], render=[0.00 Hz, {ceiling:.2f} Hz]}}}}
{wake}
  Layer [81] VRI-NotificationShade#81
    visible reason= buffer=1 frame=1 backgroundBlurRadius={blur} backgroundBlurScale={scale}
  - Output Layer 0x1(VRI-StatusBar#80)
      hwc: layer=0x1 composition={bar_comp} (1)
  - Output Layer 0x2(VRI-NotificationShade#81)
      hwc: layer=0x2 composition={shade_comp} (1)
"""


def write_capture(root, scenario, rows, dirname=None, **sf):
    path = root / (dirname or scenario)
    path.mkdir(parents=True)
    (path / 'scenario.txt').write_text(scenario + '\n')
    (path / 'gfxinfo.txt').write_text(gfxinfo(rows, [frame_row(1_000_000_000, 8)]))
    (path / 'SurfaceFlinger.txt').write_text(surface(**sf))
    return path


class ShadeCompareTest(unittest.TestCase):
    def test_histogram_slow_bins_and_profile_deadline(self):
        text = gfxinfo(
            [frame_row(1_000_000_000, 10), frame_row(2_000_000_000, 30, gpu_ms=40)],
            [frame_row(1_000_000_000, 8)],
            shade_hist='97ms=13 101ms=16 150ms=3',
            shade_total=32, shade_p99=36)
        windows = shade.parse_gfxinfo(text)
        window = windows['com.android.systemui/NotificationShade']
        self.assertEqual(window.slow100, 19)
        self.assertEqual(window.total, 32)
        self.assertEqual(window.p99_ms, 36)
        summary = shade.timeline(window)
        self.assertEqual(summary['frames'], 2)
        self.assertEqual(summary['missed'], 1)
        self.assertEqual(summary['gpu_late'], 1)
        self.assertAlmostEqual(summary['hz'], 60.0, places=2)
        self.assertGreater(summary['first']['slack_ms'], 0)

    def test_ignores_present_and_gpu_timestamps_before_the_frame(self):
        stale_gpu = frame_row(7_000_000_000, 10, present='zero')
        stale_gpu = stale_gpu.replace(',7004000000,', ',1000000000,')
        text = gfxinfo(
            [frame_row(5_000_000_000, 10, present='before'),
             frame_row(6_000_000_000, 10, present='zero'),
             stale_gpu],
            [frame_row(5_000_000_000, 8)])
        summary = shade.timeline(shade.parse_gfxinfo(text)['com.android.systemui/NotificationShade'])
        self.assertEqual(summary['frames'], 3)
        self.assertEqual(summary['present_n'], 0)
        self.assertEqual(summary['gpu_late'], 0)
        self.assertEqual(summary['gpu_p99'], 2.0)

    def test_surface_flinger_doze_fields(self):
        display = shade.parse_surface_flinger(surface())
        self.assertEqual(display.active_hz, 60.0)
        self.assertEqual(display.ceiling_hz, 60.0)
        self.assertEqual(display.shade_blur, 96)
        self.assertEqual(display.shade_blur_scale, 0.95)
        self.assertEqual(display.early_count, 1)
        self.assertIn('setPersistentEarlyWakeup', display.wakeups[0].trace)
        self.assertTrue(display.wakeups[0].start)
        self.assertEqual(display.composition['VRI-NotificationShade#81'], 'CLIENT')
        self.assertEqual(display.composition['VRI-StatusBar#80'], 'CLIENT')
        self.assertEqual(display.early_sf_ns, 27600000)
        self.assertEqual(display.sf_ns, 15600000)

    def test_matched_refresh_reports_deltas_without_changing_blur(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = write_capture(
                root, 'shade-expansion',
                [frame_row(1_000_000_000, 10), frame_row(2_000_000_000, 30, gpu_ms=40)],
                blur=96)
            reduced = write_capture(
                root, 'shade-expansion-reduced',
                [frame_row(1_000_000_000, 10), frame_row(2_000_000_000, 12, gpu_ms=3)],
                blur=0, scale='1.0', wakeup=False)
            (normal / 'blur.txt').write_text('normal\n')
            (reduced / 'scenario.txt').write_text('shade-expansion\n')
            (reduced / 'blur.txt').write_text('reduced\n')
            report = '\n'.join(shade.compare_captures(
                shade.load_capture(normal, 'normal'),
                shade.load_capture(reduced, 'reduced')))
            again = '\n'.join(shade.compare_captures(
                shade.load_capture(normal, 'normal'),
                shade.load_capture(reduced, 'reduced')))
        self.assertEqual(report, again)
        self.assertIn('verdict: matched refresh; observed shade blur radii differ', report)
        self.assertIn('blur and refresh left unchanged', report)
        self.assertNotIn('disable', report)
        self.assertIn('blur_radius.normal: 96', report)
        self.assertIn('blur_radius.reduced: 0', report)
        self.assertIn('NotificationShade missed_deadline_pp: -50.000', report)
        self.assertIn('NotificationShade slow100_pct_delta: 0.000', report)
        self.assertIn('setPersistentEarlyWakeup', report)
        self.assertIn('first_retained_frame:', report)
        self.assertIn('frame_hz.normal: 60.00', report)
        self.assertIn('frame_hz.reduced: 60.00', report)

    def test_different_frame_rate_is_unmatched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = write_capture(root, 'quick-settings', [frame_row(1_000_000_000, 10)])
            reduced = write_capture(
                root, 'quick-settings',
                [frame_row(1_000_000_000, 10, interval=11_111_111)],
                dirname='reduced', hz=90, ceiling=90, blur=0, wakeup=False)
            report = '\n'.join(shade.compare_captures(
                shade.load_capture(normal, 'normal'),
                shade.load_capture(reduced, 'reduced')))
        self.assertIn('verdict: unmatched frame refresh, refresh ceiling', report)
        self.assertIn('blur and refresh left unchanged', report)
        self.assertNotIn('matched refresh', report)

    def test_empty_or_different_status_bar_is_unmatched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [frame_row(1_000_000_000, 10)]
            normal = write_capture(root, 'unlock', rows)
            reduced = write_capture(root, 'unlock', rows, dirname='reduced')
            for bar in ([], [frame_row(1_000_000_000, 10, interval=11_111_111)]):
                (reduced / 'gfxinfo.txt').write_text(gfxinfo(rows, bar))
                report = '\n'.join(shade.compare_captures(
                    shade.load_capture(normal, 'normal'),
                    shade.load_capture(reduced, 'reduced')))
                self.assertIn('verdict: unmatched StatusBar', report)
                self.assertNotIn('StatusBar missed_deadline_pp:', report)

    def test_same_frames_different_ceiling_is_unmatched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = write_capture(root, 'unlock', [frame_row(1_000_000_000, 10)], ceiling=60)
            reduced = write_capture(
                root, 'unlock', [frame_row(1_000_000_000, 10)], dirname='reduced', ceiling=90)
            report = '\n'.join(shade.compare_captures(
                shade.load_capture(normal, 'normal'),
                shade.load_capture(reduced, 'reduced')))
        self.assertIn('verdict: unmatched refresh ceiling', report)
        self.assertNotIn('frame refresh', report)

    def test_run_directories_cover_each_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for scenario in shade.SCENARIOS:
                write_capture(root / 'normal', scenario, [frame_row(1_000_000_000, 12)], blur=96)
                write_capture(root / 'reduced', scenario, [frame_row(1_000_000_000, 11)],
                              blur=48, wakeup=False)
            blocks = shade.run_pairs(root / 'normal', root / 'reduced')
        self.assertEqual(len(blocks), 4)
        text = '\n'.join('\n'.join(block) for block in blocks)
        for scenario in shade.SCENARIOS:
            self.assertIn(f'=== {scenario} ===', text)
        self.assertEqual(text.count('verdict: matched refresh'), 4)
        self.assertIn('first_retained_frame:', text)

    def test_cli_missing_files_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run([sys.executable, str(TOOL), 'compare', tmp, tmp],
                                 capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn('error:', run.stderr)
        self.assertEqual(run.stdout, '')

    def test_cli_report_is_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_capture(Path(tmp), 'first-doze', [frame_row(3_000_000_000, 18, gpu_ms=6)])
            first = subprocess.run([sys.executable, str(TOOL), 'report', str(path)],
                                   capture_output=True, text=True, check=True)
            second = subprocess.run([sys.executable, str(TOOL), 'report', str(path)],
                                    capture_output=True, text=True, check=True)
        self.assertEqual(first.stdout, second.stdout)
        self.assertIn('scenario: first-doze', first.stdout)
        self.assertIn('shade_blur_radius: 96', first.stdout)
        self.assertIn('gpu_after_deadline=0', first.stdout)
        self.assertIn('NotificationShade first_retained_frame: duration=18.000ms', first.stdout)

    def test_december_capture_matches_review(self):
        gfx = DIAG / 'gfxinfo.txt'
        sf = DIAG / 'SurfaceFlinger.txt'
        if not gfx.is_file() or not sf.is_file():
            self.skipTest('diagnostic capture not present')
        windows = shade.parse_gfxinfo(gfx.read_text(errors='replace'))
        shade_w = windows['com.android.systemui/NotificationShade']
        bar = windows['com.android.systemui/StatusBar']
        gesture = windows['com.android.systemui/DisplayBackGestureHandler 0']
        self.assertEqual(shade_w.stats_since_ns, 23368676923)
        self.assertEqual(bar.stats_since_ns, 23326977846)
        self.assertEqual(shade_w.total, 46220)
        self.assertEqual(shade_w.slow100, 204)
        self.assertEqual(shade_w.p99_ms, 36)
        self.assertEqual(bar.total, 19426)
        self.assertEqual(bar.slow100, 47)
        self.assertEqual(bar.p99_ms, 40)
        self.assertEqual(gesture.total, 13732)
        self.assertEqual(gesture.slow100, 0)
        self.assertEqual(gesture.p99_ms, 12)
        self.assertGreater(len(shade_w.frames), 0)
        self.assertGreater(len(bar.frames), 0)
        display = shade.parse_surface_flinger(sf.read_text(errors='replace'))
        self.assertEqual(display.active_hz, 60.0)
        self.assertEqual(display.ceiling_hz, 60.0)
        self.assertEqual(display.shade_blur, 96)
        self.assertEqual(display.shade_blur_scale, 0.95)
        self.assertEqual(display.early_count, 1)
        self.assertTrue(any('setPersistentEarlyWakeup' in item.trace and item.start
                            for item in display.wakeups))
        self.assertEqual(display.composition['VRI-NotificationShade#81'], 'CLIENT')
        self.assertEqual(display.composition['VRI-StatusBar#80'], 'CLIENT')
        self.assertEqual(display.render_hz, 60.0)
        self.assertEqual(display.sf_ns, 15600000)
        self.assertEqual(display.early_sf_ns, 27600000)

    def test_missing_scenario_stays_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_capture(root / 'normal', 'shade-expansion', [frame_row(1_000_000_000, 10)])
            write_capture(root / 'reduced', 'shade-expansion', [frame_row(1_000_000_000, 10)])
            write_capture(root / 'normal', 'unlock', [frame_row(1_000_000_000, 10)])
            text = '\n'.join('\n'.join(block) for block in shade.run_pairs(
                root / 'normal', root / 'reduced'))
        self.assertIn('=== unlock ===\nincomplete: missing reduced', text)
        self.assertIn('=== shade-expansion ===', text)


if __name__ == '__main__':
    unittest.main()
