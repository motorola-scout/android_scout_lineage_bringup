# Taku on Scout

DO NOT MERGE. This variant is `lineage_scout_taku`, built from its own tree. It is not a Scout release and it is not published to the Scout OTA feed or to Taku's updater.

The product makefile is not in this hub. Lane 4 owns it:

`device/motorola/scout/lineage_scout_taku.mk` on `android_device_motorola_scout` branch `taku-on-scout` ([draft PR 3](https://github.com/motorola-scout/android_device_motorola_scout/pull/3)). `manifest/scout_taku.xml` tracks that branch, not a device commit.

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
| `packages/apps/Updater` | `6d50e0bf1b16fe7bca818375a3e734f4959e2e57` | `image/updater/download-integrity.patch`, then `image/branding/updater-v12.patch` |

Updater is rewound from the Scout extend-project `1623c335`. The Scout series `patches/lineage-24.0/packages_apps_Updater/0001-Updater-ignore-a-status-broadcast-when-the-download-is-gone.patch` is not applied on that older base. The v12 patch brands the app and reads `ro.taku.product.version`. It does not hard-code a server. Taku's apply script records `https://worker.taku.ai/os-update/v1/canary/{device}/{type}/{incr}` in a side report; this prepare step does not, and it refuses the tree if that host or `motorola-scout/ota` appears in the Updater checkout. The feed that ships is the device prop below.

Aperture is not synced and `image/aperture/menu-capture.patch` is not applied. Scout keeps the Moto camera. `lineage-sdk` stays on the Scout pin `68ee4b71803d1d9174604ac2ecd58dd73a6d5457`. The input method is fcitx5 inside `vendor/taku/system/inputmethod`, not a Lineage project.

## Manifest

`manifest/scout.xml` is the release manifest and does not mention Taku. `tools/taku/sync.sh` copies both `manifest/scout.xml` and `manifest/scout_taku.xml` into a separate tree, default `~/android/lineage-taku`. The filename `scout_taku.xml` sorts after `scout.xml`, which is what makes the removes work. `tools/build_server/pipeline.sh` never copies the Taku manifest.

`vendor/taku` is `Taku-OS/taku-os` at `1e7d2b265e6e19915cddaa6c0c5d8246e426937b`. That path is what `vendor/taku/image/core/taku-core.mk` requires. Core, Island, the lock screen, and the agent services are directories in that repo, not extra git projects.

These forks are `revision="taku-on-scout"`. Create each branch from the Scout pin, then add commits. `repo sync` fails until the branch exists.

| Path | Remote | Branch from |
| --- | --- | --- |
| `frameworks/base` | `motorola-scout/android_frameworks_base` | `3b02d0b67532f84340582d449d3147c47898d8ce` |
| `packages/apps/Launcher3` | `motorola-scout/android_packages_apps_Launcher3` | `27e0908946d1a241a10dc4658fd63eaa9648d8e4` |
| `packages/apps/Settings` | `motorola-scout/android_packages_apps_Settings` | `fbb1997d63a590ff10231118b99b5c63dbc73e9e` |
| `device/motorola/scout` | `motorola-scout/android_device_motorola_scout` | `873b36bc1fa7cc474a812c6b5a42e88897c7f506` |
| `device/lineage/sepolicy` | `motorola-scout/android_device_lineage_sepolicy` | `a1ff788616e92fc6c27ca51dee010c0b69004288` |

`device/mediatek/sepolicy_vndr` stays the LineageOS pin `7768689a093f4559d17a3152e84311f1716237f1` from `scout.xml`. There is no motorola-scout fork, and this hub does not create one.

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

`dd22028` also overrides `ro.taku.product.version` to `1.4.4-scout`. Lane 4 is removing that override so Core's `1.4.4` remains the only assignment. The build script does not pin the version string, so that later head still passes.

`ro.scout.taku=true` and `config_scout_taku` in those overlays are the gates Lane 3 committed. Stock `lineage_scout` sets neither.

## Build server

`tools/build_server/taku.sh` is the entry. It syncs `~/android/lineage-taku` and refuses `~/android/lineage`. It does not call `release.sh` or `publish_release.sh`.

The test build is signed with the same Scout release keys as the current user build, `vendor/lineage-priv/keys/releasekey`. Copy or link that directory into the Taku tree; do not commit it. The script uses the same `BUILD_USERNAME` and `BUILD_HOSTNAME` as `tools/build_server/fixbuild.sh`, then checks:

- variant `userdebug`
- `DEFAULT_SYSTEM_DEV_CERTIFICATE` is `vendor/lineage-priv/keys/releasekey`
- `PLATFORM_SECURITY_PATCH` is `2026-12-01` (the `cp2a` flag in `vendor/lineage` at `1bde002f`)
- `VENDOR_SECURITY_PATCH` is `2026-10-01` (device `BoardConfig.mk`)

It unsets `PLATFORM_SECURITY_PATCH` before lunch so a shell override cannot move the patch level. Those two dates, plus the release keys, are what make an inactive-slot flash able to share `/data` with the current Scout install. The fingerprint is different on purpose. Do not publish the zip, and do not sideload it as a Scout OTA.

Gitignored Taku inputs are not in `Taku-OS/taku-os`: Codex and Magpie downloads, the audio-engine prebuilt, and `system/audio-engine/models/rom-files.mk` (written by `system/audio-engine/prepare-rom.py`). Core includes that makefile on arm64, so product configuration fails until it exists.

## What a real build or a phone has to prove

- `repo sync` of the five `taku-on-scout` branches, including Lane 2's `frameworks/base` series tree.
- Soong for Launcher3, Settings, Updater, and Taku's `Android.bp` with the overlays from the device branch.
- One `lineage.updater.uri` in `product/etc/build.prop`, and it is the localhost URL.
- Stock `lineage_scout` from the release tree is unchanged. This tree is not that build.
- Inactive-slot boot against the current install: same keys, same patch levels, encrypted `/data` still unlocks.
- On device: IMS/VoLTE, Moto camera, Dolby, ScoutDrop, 90 Hz, `SCOUT_CSOT_HDR` still opt-in, and the gated Launcher and Settings behavior with `ro.scout.taku=true`.
