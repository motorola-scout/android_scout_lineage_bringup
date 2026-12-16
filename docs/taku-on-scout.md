# Taku on Scout

DO NOT MERGE. This variant is `lineage_scout_taku`, built from its own tree. It is not a Scout release and it is not published to the Scout OTA feed or to Taku's updater.

The product makefile is not in this hub. Lane 4 owns it:

`device/motorola/scout/lineage_scout_taku.mk` on `android_device_motorola_scout` `taku-on-scout` ([draft PR 3](https://github.com/motorola-scout/android_device_motorola_scout/pull/3)). The manifest pins that branch's tip `319972ed7dc2e8db6245d0543d65dd32135c638c`.

## Approach

Lane 3 committed the Launcher3, Recents, and Settings patch bodies on `taku-on-scout`, then added `SCOUT_TAKU` gate commits. Those gates are intentional. They no longer match Taku's afterSha256 contracts, so these scripts must not run:

- `vendor/taku/image/apply-launcher-patches.py`
- `vendor/taku/image/apply-recents-patches.py`
- `vendor/taku/image/apply-product-branding.py` (this would also patch Settings, which Lane 3 already gated)

The same rule covers the other framework scripts in `vendor/taku/image/core/integrate.py` that edit `frameworks/base` (home's framework half, display audio, display power, system-uid CLI, local-app install, Island, lock screen). Lane 2 commits those on `frameworks/base` `taku-on-scout`. Re-running the appliers would reject the gated or conflict-resolved bytes.

`tools/taku/integrate.sh` only prints that fact. `tools/prepare_scout_taku.py` applies the patches whose projects are not motorola-scout forks:

| Checkout | Pin | What prepare applies |
| --- | --- | --- |
| `external/bash` | `1094f161361ad75af92c968da680f2f5b3cf752b` | `image/bash-getcwd/bash-getcwd.patch` |
| `packages/modules/Permission` | `cdbbb94284627e3876c1c5a5591c619d3687de7b` | `image/home/role-home.patch` only. Lane 2 owns `image/home/framework-home.patch`. |
| `packages/apps/Updater` | `6d50e0bf1b16fe7bca818375a3e734f4959e2e57` | `image/updater/download-integrity.patch`, then `image/branding/updater-v12.patch`, then Scout Updater 0001 |

Updater is rewound from the Scout extend-project `1623c335`. The Scout series `patches/lineage-24.0/packages_apps_Updater/0001-Updater-ignore-a-status-broadcast-when-the-download-is-gone.patch` applies last on that older base. The verifier checks the final branded manifest and controller because both patches touch them. It also checks the separate Scout receiver fix. The v12 patch brands the app and reads `ro.taku.product.version`. It does not hard-code a server. Taku's apply script records `https://worker.taku.ai/os-update/v1/canary/{device}/{type}/{incr}` in a side report; this prepare step does not, and it refuses the tree if that host or `motorola-scout/ota` appears in the Updater checkout. The feed that ships is the device prop below.

Aperture is not synced and `image/aperture/menu-capture.patch` is not applied. Scout keeps the Moto camera. `lineage-sdk` stays on the Scout pin `68ee4b71803d1d9174604ac2ecd58dd73a6d5457`. The input method is fcitx5 inside `vendor/taku/system/inputmethod`, not a Lineage project.

## Manifest

`manifest/scout.xml` is the release manifest and does not mention Taku. `tools/taku/sync.sh` copies both `manifest/scout.xml` and `manifest/scout_taku.xml` into a separate tree, default `~/android/lineage-taku`. The filename `scout_taku.xml` sorts after `scout.xml`, which is what makes the removes work. `tools/build_server/pipeline.sh` never copies the Taku manifest.

`vendor/taku` is `Taku-OS/taku-os` at `1e7d2b265e6e19915cddaa6c0c5d8246e426937b`. That path is what `vendor/taku/image/core/taku-core.mk` requires. Core, Island, the lock screen, and the agent services are directories in that repo, not extra git projects.

These four forks are pinned to the `taku-on-scout` tip checked on 2026-12-16. `upstream` is still `refs/heads/taku-on-scout`. `repo sync` checks out the SHA. A later push on that branch does not move this tree until the pin moves, and the SHA has to remain on the branch.

| Path | Remote | Ancestor in scout.xml | Pinned head |
| --- | --- | --- | --- |
| `frameworks/base` | `motorola-scout/android_frameworks_base` | `3b02d0b67532f84340582d449d3147c47898d8ce` | `817ab0bee7d7c52bc338e2b0ffc905d06dd5b8fb` |
| `packages/apps/Launcher3` | `motorola-scout/android_packages_apps_Launcher3` | `27e0908946d1a241a10dc4658fd63eaa9648d8e4` | `426ac70c4f898ff1c394063298fab018056cf88c` |
| `packages/apps/Settings` | `motorola-scout/android_packages_apps_Settings` | `fbb1997d63a590ff10231118b99b5c63dbc73e9e` | `dab727e640df8daa6219c44bf01ad0fdf0ee5082` |
| `device/motorola/scout` | `motorola-scout/android_device_motorola_scout` | `873b36bc1fa7cc474a812c6b5a42e88897c7f506` | `319972ed7dc2e8db6245d0543d65dd32135c638c` |

`device/lineage/sepolicy` stays the Scout pin `a1ff788616e92fc6c27ca51dee010c0b69004288` from `scout.xml`. `motorola-scout/android_device_lineage_sepolicy` has no `taku-on-scout` branch. Lane 4 put the Taku policy in `device/motorola/scout/sepolicy/taku/private` and left the shared repo alone. `device/mediatek/sepolicy_vndr` stays the LineageOS pin `7768689a093f4559d17a3152e84311f1716237f1`. This hub does not create either repo.

Lane 2's first `frameworks/base` commits, before any Taku patch, must be hub patches `patches/lineage-24.0/frameworks_base/0015` through `0017` with the same resulting tree `tools/prepare_scout.py` would produce. Later Taku commits sit on top. Squashing those three into a Taku commit makes prepare reject the branch. Launcher3 has no hub series at this pin; Lane 3's branch is the integration. Do not run `apply-launcher-patches.py` or `apply-recents-patches.py` on it.

Lane 2 still has to resolve, inside those commits, the overlaps called out with the Scout tree: power and torch in `PhoneWindowManager`, Motorola volume and Dolby in `AudioService`, package-install guards, AOD burn-in, and the fingerprint unlock animation. The stock Taku appliers will not do that job.

## Product

Lunch `lineage_scout_taku-cp2a-userdebug`. `vendor/lineage/vars/aosp_target_release` is `cp2a`, the same token as `lineage_scout-cp2a-userdebug`. `SCOUT_TAKU := true` is set only by `lineage_scout_taku.mk`.

Lane 4's makefile already inherits `lineage_scout.mk`, then `vendor/taku/image/core/taku-core.mk`, with `TAKU_INCLUDE_GOOGLE_APPS := false`, `TAKU_RELEASE_HARDENED := true`, and `TAKU_NATIVE_ABI := arm64`. It does not inherit `vendor/taku/image/taku.mk` or the Pixel tokay pack. It drops Core's `vendor/taku/image/home/sepolicy` and `vendor/taku/image/sepolicy` directories and compiles `device/motorola/scout/sepolicy/taku/private` instead. The fingerprint is `motorola/scout_g_sys/scout:17/A171VCH.41-15-taku/ef707c-3e9297:user/release-keys`. `LINEAGE_EXTRAVERSION` and `TARGET_UNOFFICIAL_BUILD_ID` are `-taku` / `taku`. `taku/product.prop` sets:

```
lineage.updater.uri=http://127.0.0.1:9/scout-taku-no-ota
```

Nothing listens there. That replaces the Scout URL in `product.prop`. Do not point this product at `worker.taku.ai`.

Core's `taku-core.mk` already sets `ro.taku.home.package=org.agentos.agent`. `vendor/taku/image/product-branding.mk` sets `ro.taku.product.version=1.4.4`. That is the Scout Taku version. Updater's `TakuBrand` only accepts a numeric `1.4.4` or `1.4` string; a `-scout` suffix would be ignored and the app would fall back to the same constant. The build is distinguished by the `-taku` fingerprint and the Lineage version suffix, not by a second product version.

`dd22028` on that branch adds the app overlays. `tools/build_server/taku.sh` accepts either a one-line or continued assignment, and it accepts the comment in `taku/product.prop` that names `worker.taku.ai` only to say the property is not that host. The required paths are:

```
packages/apps/Launcher3/scout-taku/overlay
packages/apps/Settings/scout-taku/overlay
```

`a62287e323` drops the `1.4.4-scout` override that `dd22028` added, so Core's `1.4.4` is the only assignment. The build script does not pin the version string.

`ro.scout.taku=true` and `config_scout_taku` in those overlays are the gates Lane 3 committed. Stock `lineage_scout` sets neither.

## Build server

Start with `bash tools/build_server/taku.sh --preflight` on the build host. This syncs and prepares the separate source tree, stages dependencies, runs lunch and checks the resolved product. It stops before compilation. The script requires Python 3.11+, Git LFS, repo, Node 22.18+ and npx. Plain `taku.sh` proceeds to a full build and needs separate approval.

The gate checks the Taku product, hardened userdebug flag, signing path, security dates, HOME package, module selection and Scout policy directory. Android imports inherited products after parsing the parent. The generated Core include repeats the policy filter after generic Taku directories have been appended. Compiling both sets would duplicate policy declarations. A temporary signing link is removed on exit. A pre-existing signing directory must resolve to the release directory.


`tools/build_server/taku.sh` is the entry. It syncs `~/android/lineage-taku` with `repo init --reference ~/android/lineage` and refuses to use the release tree as the destination. It does not call `release.sh` or `publish_release.sh`.

Before sync it checks free space on the destination filesystem: 120 GiB when `~/android/lineage-taku/.repo` does not exist yet, 20 GiB on a later run. `--reference` shares git objects with the release tree. The working tree is still a full checkout. `SCOUT_TAKU_MIN_FREE_GB` overrides the floor.

The test build is signed with the same Scout release keys as the current user build, `vendor/lineage-priv/keys/releasekey`. `taku.sh` links `vendor/lineage-priv` at the release tree into the Taku tree. It does not copy the keys and does not commit them. The script uses the same `BUILD_USERNAME` and `BUILD_HOSTNAME` as `tools/build_server/fixbuild.sh`, then checks:

- variant `userdebug`
- `DEFAULT_SYSTEM_DEV_CERTIFICATE` is `vendor/lineage-priv/keys/releasekey`
- `PLATFORM_SECURITY_PATCH` is `2026-12-01` (the `cp2a` flag in `vendor/lineage` at `1bde002f`)
- `VENDOR_SECURITY_PATCH` is `2026-10-01` (device `BoardConfig.mk`)

It unsets `PLATFORM_SECURITY_PATCH` before lunch so a shell override cannot move the patch level. Matching keys and patch levels cannot guarantee access to encrypted data or a safe rollback. Virtual A/B slots share userdata. Snapshot state, AVB rollback indices, package signatures, and database migrations all matter. The fingerprint is different on purpose. Do not publish the zip, and do not sideload it as a Scout OTA.

## Inputs that are not in the Taku git tree

`tools/taku/fetch_inputs.py` runs after sync. `image/runtime-assets.lock.json` at the pinned Taku commit sets `credentialFilesIncluded` to false. Every entry has a public `https` URL, a size, and a SHA-256. The fetch step is Taku's `scripts/prepare-image-assets.py`, which checks size and hash and does not embed credentials. Codex archives are then unpacked by `scripts/codex_prebuilt.py`. The same pass runs `scripts/prepare-markdown.py` and `scripts/prepare-memory-vectors.py`.

| Input | Bytes | License | Where it comes from |
| --- | --- | --- | --- |
| Codex panel archive | 102398579 | Apache-2.0 (upstream Codex; Taku rebuild of rust-v0.161.0) | `Taku-OS/taku-os` release `codex-runtime-0.161.0-repair-20261207` |
| Codex code-mode host | 26002031 | Apache-2.0 | `openai/codex` release `rust-v0.161.0` |
| Magpie gateway | 62259496 | MIT | `yetone/magpie-releases` tag `v0.1.2204` |
| TakuAgent APK | 66532738 | Apache-2.0 (Taku) | `Taku-OS/taku-os` release `agent-ui-0.5.52-code65-208c9ecc` |
| FlClash APK | 61435621 | GPL-3.0 | `chen08209/FlClash` (now `concord-net/FlClash`) tag `v0.9.0`. JNI is extracted for Soong. The module is not in Core's package list. |
| CA bundle, apksig, Surf AARs | under 2 MB together | Apache-2.0 where the lock or Maven metadata says so | curl.se and Google/Apache Maven |
| CommonMark | jar in `markdown-dependencies.json` | BSD-2-Clause | Maven Central |
| Memory ONNX runtime and bekko embedding | model.onnx is 130099079 | MIT | Maven Central and `huggingface.co/hotchpotch/bekko-embedding-v1-a8m` |

The audio engine is the other path. `system/audio-engine/prepare-rom.py` does not download anything. Its default mode checks a sealed `prebuilt/` (about 559 MB, about 523 MB of that models) and `models/rom-files.mk`, which is gitignored. Taku creates those with `bash system/audio-engine/build.sh --with-tts` and then `prepare-rom.py --write-lock`, using a local SDK and a platform-signed APK. The speech weights themselves are public sherpa-onnx release archives (English Zipformer 310414022 bytes, Chinese Zipformer 74004050 bytes, Kokoro 364855331 bytes, asset id 677613419, plus the 50129134 byte SDK AAR), but those archives are not the ROM input. The sealed APK is not published.

The input method is the same kind of input. `system/inputmethod/prepare-rom.py` only accepts a locally built APK (`TAKU_IME_ROM_PREINSTALL=1 bash system/inputmethod/build.sh`). `rom-input-lock.json` pins `system/inputmethod/prebuilt/TakuInputMethod.apk` at 51771576 bytes, SHA-256 `4bf17f13fc60683162beb376e6e5e7eaa738b94873330f5f4b1a22b5d7b40150`, with no URL.

Default for this test build is the opt-out. `SCOUT_TAKU_AUDIO` and `SCOUT_TAKU_IME` default to false. `fetch_inputs.py` writes `system/audio-engine/models/rom-files.mk` so Core's arm64 include succeeds, and that makefile drops `TakuAudioEngine` and `TakuInputMethod`. It also writes gitignored stub files so Soong can see the prebuilt modules that stay in the Taku tree. Those stubs are not installed. Setting either flag to `true` runs the matching `prepare-rom.py` and fails until the sealed tree is present. Delete `system/audio-engine/prebuilt` before turning audio on; the stubs are not the engine.

What the default image does not have:

- on-device ASR and TTS (English and Chinese Zipformer, Kokoro), the audio bridge, and Live Talk's bundled weights
- the Taku keyboard (`org.agentos.inputmethod`, fcitx5) and its JNI sidecars

The runtime needs the assistant reply contract. The fetcher runs the pinned exporter in a temporary npm workspace with npm 11.11.0 and lifecycle scripts disabled. npm 10 rejects this lock. The generated JSON must match the expected SHA-256. A verified cached copy can be reused. Soong skips the Taku test fixtures, which define a second Updater, and any existing agent node_modules.

The fetcher stages ARM64 compilers, libraries and notices with Taku’s `image/app-kit-native.py`. The archive and each extracted file are verified. For an offline cache use `TAKU_APP_KIT_ARCHIVE` pointing at the matching toolchain archive.

## Host regression checks

Run from the bring-up repository with a JDK on PATH. Set `SCOUT_TAKU_SOURCE` to the pinned Taku checkout to include the Updater integration test. It fetches the Updater pin in a temporary repository, checks application and repeat verification, runs the receiver harness and rejects source drift.

```sh
SCOUT_TAKU_SOURCE="$HOME/android/lineage-taku/vendor/taku" python3 -m unittest discover -s tools/tests
```

The shell tests use a simulated lunch and temporary dummy keys. The standalone Core makefile check covers package and policy filtering. Only the build host can verify the resolved Android product and generated images.

## What a real build or a phone has to prove

- `repo sync` of the four pinned heads, with `device/lineage/sepolicy` still at `a1ff7886`, including Lane 2's `frameworks/base` series tree.
- Soong for Launcher3, Settings, Updater, and Taku's `Android.bp` with the overlays from the device branch.
- One `lineage.updater.uri` in `product/etc/build.prop`, and it is the localhost URL.
- Stock `lineage_scout` from the release tree is unchanged. This tree is not that build.
- Before any phone test, verify a restorable backup and a recovery route to the installed release. Check snapshot state, partition sizes, signed images and rollback metadata. Require explicit approval before flashing or rebooting.
- Check SELinux enforcing, authenticated ADB, `ro.debuggable=0`, no placeholder packages, a working keyboard and no public OTA feed. Exercise HOME, Recents, assistant replies, app installation and lock/unlock before adding accounts.
- Recheck charging with control disabled and with a limit, idle drain, doze and fingerprint unlock. Keep the previous Scout measurements for comparison.
- On device: IMS/VoLTE, Moto camera, Dolby, ScoutDrop, 90 Hz, `SCOUT_CSOT_HDR` still opt-in, and the gated Launcher and Settings behavior with `ro.scout.taku=true`.
- The default image has no on-device ASR/TTS and no Taku keyboard. Those return only with `SCOUT_TAKU_AUDIO=true` or `SCOUT_TAKU_IME=true` and the sealed local builds.

### Camera alignment check

On Scout at 1220 × 2712, verify the Taku product overlay exposes a circular
path centred on (610, 52) with radius 44 px. This uses Motorola's protection
drawable as a reference. The default vendor overlay still supplies the layout
rectangle (565, 0)–(655, 128). Check both in `adb shell dumpsys window displays`
after boot. Inspect the compact capsule on the unlocked status bar and lock
screen against the physical hole and check rotation and expanded cards.
