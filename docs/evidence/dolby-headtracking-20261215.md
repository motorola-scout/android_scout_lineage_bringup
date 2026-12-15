# Dolby head tracking on Scout, 15 December 2026

Follow-up to the [13 December record](dolby-headtracking-20261213.md). The listening complaint on the 15 December build was a center that slides to the right, audio that ignores the phone, and a pose that freezes until head tracking is toggled.

## What the phone was doing

`uploads/headtracking-diag-20261215` (dumps at 18:11:09, 18:11:56 and 18:12:43 IST, plus `live_logcat_full.txt`):

- Dune Part Two E-AC-3 JOC in Next Player went through `c2.dolby.eac3.decoder` into Dolby DAP profile 4 on the A2DP mixer for the moto buds+. `DlbDap2Process` logged `htEnable=1` with changing yaw/pitch/roll. The framework dump showed `prediction_ms=60` and a rising `predicted` count (8296 of 16494 rotations in the final snapshot).
- The pose source was the buds' own `android.sensor.head_tracker` (`moto buds+`, DynamicSensorHal, 20 ms). `dumpsys audio` kept `mActualHeadTrackingMode: HEAD_TRACKING_MODE_DISABLED`. Patch 0005 keeps DAP off the spatializer, so `SpatializerPoseController` was not running and there was no head-to-stage pose to reuse.
- `recenter_0x204` stayed in the teens while `rotation_0x203` was in the thousands. The only recenters were sensor discontinuities. Nothing compared the buds with the phone.
- The phone already exposes `android.sensor.rotation_vector` (`rot_vec` from the MediaTek HAL, and the AOSP fusion sensor). It was not subscribed.
- At 18:12:43.832 the buds' last ten head-tracker events stop, while the sensor client stays enabled until the toggle at 18:13:03. The same pattern is at 18:11:56. Each stall follows `PduParser: CRC verify failed`. Dolby keeps the last `(yaw, pitch, roll)`. Toggling head tracking is `DynamicSensorHal` `enable(0)` / `enable(1)`.

## Why the center walks

`DapPoseForwarder` sends `quaternionToRotationVector` of the buds sample straight to DAP parameter `0x203`. That sample is an absolute orientation in the buds' own world frame. The frame is an integrated gyro. A small yaw bias, or a left/right cycle that does not return to the same quaternion, accumulates. Dolby treats the vector as the stage reference, so the accumulated yaw is a center that slides and never comes back.

The 60 ms predictor does not cause that walk. `dap::predict` is applied to the current absolute quaternion and then discarded. It adds at most 0.14 rad, it refuses rates below 0.15 rad/s and above 10 rad/s, and calling it a thousand times on the same sample returns the same quaternion. A closed yaw oscillation has no signed bias. It is skipped on a recenter and on a sample that has waited 30 ms, and the new stage also skips it while a recenter is slewing, so the lead cannot fight the return to center.

## Why this is not a call into HeadTrackingProcessor

The processor's screen-relative output is the right idea, and the numbers below are its numbers (6 s stillness inside 10.5°, slew at 0.8 rad/s). It is not called, for three reasons:

1. Its `calculate()` recenters the head on every unstable screen sample. With the screen bias left where it was, that pins the stage to the world. World-relative mode then drops to static while the phone is moving. That is the opposite of audio that follows the phone.
2. `getHeadToStagePose()` is `screenToHead.inverse()` when the stage sits on the screen (`ModeSelector`). Dolby `0x203` already matches the head-tracker rotation vector, which is `worldToHead`, and the December listening tests confirmed that sign. Forwarding head-to-stage unchanged would swap left and right. The pose sent to Dolby is `screenToHead`: inverse(biased screen) times biased head.
3. `SensorPoseProvider` has already put both sensors in one frame, including `rotateX(-pi/2)` on the rotation vector. The stage consumes those poses. It does not read the raw HAL event.

`PoseBias` still removes the constant mismatch between the buds' world and the phone's world. A turn that shows up in both sensors cancels. A buds-only yaw walk remains until the relative pose has left the 10.5° deadband and then rested inside it for the stillness window (6 s unless `sys.audio.dap_recenter_ms` says otherwise). The correction slews at 0.8 rad/s. It does not send another `0x204`; Dolby is already tracking an absolute orientation, and `0x204` stays reserved for a real sensor-reference change.

While the head keeps moving, the walk since the last recenter is still audible. That is the limit of two sensors that do not share a gyro. Resting at the original facing recenters it.

A stale screen sensor holds the last fused pose instead of swinging onto the buds' absolute yaw. With no screen sensor at all, the stage is head-only and the stillness recenter still runs.

## Stall recovery

If the head stream is quiet for 500 ms while tracking is active, the worker stops and starts that sensor subscription. That is the enable cycle the toggle performs, and Dolby head tracking stays enabled. Restarts are at most one every 2 s. The log line is at most one every 10 s.

## Device test

Head tracking has to be on in Dolby. With it off, the worker does not subscribe and none of this runs.

```sh
adb -d shell getprop ro.vendor.audio.dolby_dap_headtracking
adb -d shell dumpsys media.audio_flinger | grep "DAP head tracking:"
```

The dump grows four fields: `screen` (rotation-vector handle, or -1), `anchored` (1 while a fresh screen pose is in use), `stage_events`, `stale_restarts`. `prediction_ms=60` should be unchanged.

Logcat, one line per recenter or anchor change, not per pose:

```sh
adb -d logcat -s AudioFlinger:* | grep "DAP head stage"
```

Expect `recenter start` when playback with tracking begins, `recenter still` after the head rests (the degrees are the error being removed), `screen anchor lost` / `screen anchor acquired` if the phone sensor stalls, and `DAP head pose stale; restarting head sensor` if the buds go quiet. `recenter_0x204` should still move only on a real reference change, not on every stillness slew.

Listening:

- Face a point, shake left and right for several seconds, then hold still on that point. Within about 6 s the center slews back. It previously stayed off to the right.
- Turn the phone while keeping the head still. The image moves with the phone. Previously only the buds moved it.
- Turn head and phone together. The image stays put.
- Leave tracking off for a minute of the same motion. The image stays head-locked.

`sys.audio.dap_screen_anchor=0` (applied on the next tracking session) keeps the stillness recenter and drops the phone sensor. `sys.audio.dap_display_rotation` is 0, 90, 180 or 270 and defaults to 0. It is the physical-to-logical display angle from `HeadTrackingProcessor::setDisplayOrientation`. Nothing in this repository reads WindowManager, so portrait matches the rotation vector and landscape needs that property until an audio-service callback exists. `sys.audio.dap_recenter_ms` defaults to 6000 and is clamped to 1500..15000. `sys.audio.dap_prediction_ms` is unchanged.

No sensor overlay or device-tree change is required. The rotation vector is already in `dumpsys sensorservice`.

## What a host run can prove

`tools/dap/test.sh` applies patches 0001, 0007, 0013 and 0014, checks `DapStage.h` against the patch, and runs the stage tests: phone yaw versus raw buds yaw, shared-turn cancellation, a walked yaw that recenters only after the hold, a 40° oscillation that does not recenter, a stale screen that holds the last pose, the 60 ms predictor's lack of signed bias, and the 500 ms / 2 s stall rule sized to the 18:12:43 gap.

It does not flash a phone, so it does not prove the audible center, the Dolby integer yaw units (those remain the December rotation-vector path), or that `stopSensor`/`startSensor` wakes a CRC-stalled buds HAL. The full `libaudioflinger` build was not run here.
