# Scout release baseline · 14 December 2026

Target Motorola Edge 60 Fusion (scout), LineageOS 24.0. PixelOS is deferred as a ROM. Keep the previously ported framework changes. Morphy and server provisioning are out of scope.

## Installed comparison build · December 14 capture

Slot A reports 24.0-20261213-UNOFFICIAL-scout, platform patch 2026-12-01,
vendor patch 2026-10-01. The live kernel ends in gb683c07673ad-ab16965225
(r33), newer than the kernel in the ZIP. The user reports excellent smoothness
at 90 Hz. Use this phone as the performance baseline.

Both framework.jar and services.jar match the December 13 OTA by SHA-256.
The extracted framework JARs lack PixelPropsUtils, PixelDeviceRepository,
PlayIntegritySpoofService and TrickyStoreService. The local UX manifest
omitted the integration. No Play Integrity verdict was measured.

The ScoutDrop WLAN image was flashed separately. The WLAN module is loaded.
The latest ADB check found no local.scout.drop package, scoutdropd binary or
socket. The earlier debug APK installation is no longer present. Cause unknown.
The DAP predictor reports 60 ms. This setting alone does not establish the
audio path used by Apple Music.

## Open issues from the evening capture

See the [running ROM investigation](evidence/scout-investigations-20261214.md) for reproduction steps, measurements and secondary findings.

The following observations concern the December 13 system with separately
flashed images. The integrated candidate still needs a signed build and hardware tests.

1. **Dialer and Contacts.** On resume the frozen Contacts process died after a
   synchronous Binder transaction. Dialer exited three milliseconds later on
   that dependency. Trace a warm resume after the provider freezes. The queued
   recorder and Photos fixes address different paths. On a test phone enable
   `adb shell setprop log.tag.ScoutContacts DEBUG` and collect logcat while
   resuming Dialer and searching recents after idle. Restore the prior tag
   value after testing. The trace is off by default. A frozen reply can report
   the sender PID. The December 14 exit message indicates detection at thaw,
   where the sender is unknown. Correlate with a Binder trace before changing
   thaw policy. This instrumentation leaves freezer behavior unchanged.
2. **Video.** A MediaTek AVC worker continued waiting for buffers while idle.
   Repeat with background playback stopped and the screen locked. The observed
   codec restart coincided with dumpstate, so reproduce without a bugreport.
3. **Buds+.** LHDCv5 playback showed presentation timeouts. The sensor was
   registered but tracking was disabled on this route. Compare AAC and LHDC
   with tracking explicitly enabled before tuning the predictor.

## December 15 regression checks

- Test Updater refresh, cancellation, removal and service restart with stale
  progress broadcasts. Check that the current notification survives an older
  download ID and that removing the active entry still clears it.
- Cycle screen wake, dim and sleep. Confirm the lights service omits the
  nonexistent button light on Scout and the panel brightness slider,
  automatic brightness and optical fingerprint illumination still work.
- Repeat unlock, shade expansion and media app switching at matched refresh
  settings. Check per-window frame times and actual display mode. A 90 Hz
  ceiling permits 60 Hz while idle. Save `dumpsys gfxinfo com.android.systemui framestats`
  as `gfxinfo.txt` alongside `dumpsys SurfaceFlinger` as `SurfaceFlinger.txt`.
  Use `python3 tools/scout_shade_compare.py report CAPTURE` for one run or
  `compare NORMAL REDUCED` for matched gestures. The retained frame history
  can include earlier interactions.
- Compare the same AVC clip in two players. Check decoder ownership after
  explicit stop and after backgrounding. Measure sustained fence retries
  through screen-off, client freeze, wake and release. Save threadtime logcat
  as `all.log`, the media.resource_manager dump as `extra.txt` and battery
  history as `batterystats.txt` in a private directory. Run
  `python3 tools/scout_codec_trace.py --capture DIR`. Exit 2 flags polling,
  1 indicates invalid input and 0 means no sustained polling was flagged.
  The December 15 capture shows retries before app freeze and prompt worker
  shutdown after release. Do not force release on surface destruction.
- Compare plugged-in charging, plugged-in full and unplugged idle. Record
  SPMI parent and child interrupt deltas alongside suspend time. Check the
  PMIC and real-time clock before attributing wakeups to a service.

## Next build in dependency order

1. Use the bring-up hub's main branch. Run tools/server_fetch_all.sh from the
   hub to sync the pinned projects and prepare the source tree. Retain the
   existing GApps, release keys and OTA identity. The hub includes both the
   UX changes and the previously omitted platform forks.
2. The pinned kernel e57cdde contains r33, its paired system_dlkm and the
   rebuilt CMDQ module. No local bundle or manual swap is required. Check
   vendor_boot and recovery, camera, display and the four CMDQ proc entries.
   See [kernel notes](reference/scout-gki-r33.md).
3. Use device 048e442, vendor bdd7b79 and ScoutDrop 914794b. Keep ScoutDrop
   enabled. Include the privileged app, radio queue, send/receive lifecycle
   fixes, daemon, helpers, init, configs, group and permission mappings,
   SELinux policy and patched vendor_dlkm. Verify discovery, send, receive,
   cancellation, Wi-Fi recovery and persistence after reboot.
4. Retain 90 Hz, lock screen fingerprint clearance, small AOD clock and
   burn-in movement. Include PowerHAL panel queries, mount-aware UFS read-ahead
   and release of expedited RCU after boot. Compare frame pacing and idle drain.
5. Confirm preparation completed for every patch target. Verify
   Dialer recorder cleanup on unbind, Photos provider thaw,
   the SMPTE 2094-50 capability check and bounded DAP prediction. Keep
   MotColorTone for Natural and Signature. Test calls, camera-to-gallery
   transitions, actual HDR playback and both color modes.
6. Retain USB DAC multichannel spatialization and the shared 48 kHz preference.
   Recheck TWISTURA after calls and reconnects for stale 8 kHz routing.
   Preserve direct playback and microphone capture. Keep the 60 ms stereo
   predictor and conditional DD+ QMF pose forwarding. The stereo DAP pose is
   screen-relative: confirm the center returns after a still hold, the image
   follows a phone turn, and a quiet buds stream restarts without a toggle.
   Test AAC and other
   Bluetooth routes separately. Verify active decoder input and exclude
   double tracking before claiming native Apple Music tracking.
7. Verify both Noto 3D Emoji 3.054 fonts in `system/fonts` against the vendor
   files. Confirm Scout loads ScoutGmsFontCertOverlay and the
   pinned GMS signing certificate. Verify a valid signed update installs,
   a bad signature is rejected and the intended emoji still render after
   reboot. Check system text after boot with 😀, 🧑🏽‍💻, 1️⃣ and 🇮🇳.
8. Inspect the signed OTA contents against this list before sideload.
   Verify the framework classes, Updater and ScoutDrop APKs, daemon, policy, kernel and
   modules in the artifact. Confirm recovery, boot, current kernel in Settings,
   hardware behavior and rollback readiness. Keep platform and vendor patch
   dates separate. Publish only the verified artifact.

The [build instructions](../README.md) describe the shared release path.
The assembled product check runs before staging. Final OTA inspection and
hardware qualification remain separate.
