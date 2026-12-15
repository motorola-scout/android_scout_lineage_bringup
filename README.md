# Motorola Edge 60 Fusion (`scout`) — LineageOS bring-up hub

Everything needed to build a custom ROM for the **Motorola Edge 60 Fusion** (codename `scout`, XT2503,
MediaTek Dimensity 7400 / `mt6878`) on stock firmware **A171VCH.41-15**.

> **Branches:** `main` (this branch) is the working LineageOS 24.0 (Android 17) bring-up.
> `23.2` keeps the earlier LineageOS 23.2 / FusionDroid / Kleaf-kernel experiments.

[Documentation](docs/README.md) · [Next release](docs/release.md) · [Installation and updates](INSTALL-lineage-24.0.md)

## Repositories

| Repository | Path in the source tree | Visibility | What |
|---|---|---|---|
| [android_device_motorola_scout](https://github.com/motorola-scout/android_device_motorola_scout) | `device/motorola/scout` | public | Device tree: board/product config, sepolicy, init, overlays, VINTF, blob lists, extract-utils scripts |
| [android_device_motorola_scout-kernel](https://github.com/motorola-scout/android_device_motorola_scout-kernel) | `device/motorola/scout-kernel` | private | Certified r33 GKI kernel, `boot.img`, DTB, DTBO, modules, `vendor_dlkm`/`system_dlkm` images |
| [proprietary_vendor_motorola_scout](https://github.com/motorola-scout/proprietary_vendor_motorola_scout) | `vendor/motorola/scout` | private | Vendor blobs + A/B firmware images (Git LFS for files over 95 MB) |
| [android_frameworks_base](https://github.com/motorola-scout/android_frameworks_base) | `frameworks/base` | public fork | Optical UDFPS (Moto panel illumination, pointer events, zero-tap wake), Moto Dolby AudioService methods |
| [android_frameworks_av](https://github.com/motorola-scout/android_frameworks_av) | `frameworks/av` | public fork | Dolby DAP / spatializer handling, A2DP spatializer handoff, head pose forwarding |
| [android_packages_apps_Launcher3](https://github.com/motorola-scout/android_packages_apps_Launcher3) | `packages/apps/Launcher3` | public fork | Home settings scrolling fix |
| [android_packages_apps_ScoutDrop](https://github.com/motorola-scout/android_packages_apps_ScoutDrop) | `packages/apps/ScoutDrop` | public | Privileged sharing app enabled by default |
| this repo | — | public | Local manifest, patch series, tools, build scripts, docs, install guide |

The [release manifest](manifest/scout.xml) and [patch selection](tools/prepare_scout.py)
on `main` define the Scout build. They pin the Scout inputs, including the MediaTek,
Settings, system, sepolicy and vendor forks, ScoutDrop and MindTheGapps. The other
LineageOS projects follow lineage-24.0. See the [release checklist](docs/release.md)
and [kernel notes](docs/reference/scout-gki-r33.md).

## Building LineageOS 24.0

Run from this hub checkout on a build host with repo, Git LFS, ccache and Android
build dependencies. Use a dedicated Android tree. Sync detaches projects at their
manifest revisions. Keep development work on named branches before syncing.
Set an absolute SRC if the Android root differs from ~/android/lineage.

```bash
gh auth setup-git
export SRC="$HOME/android/lineage"
bash tools/server_fetch_all.sh
python3 tools/prepare_scout.py "$SRC"        # verify without applying
python3 tools/test_scout_ux.py "$SRC"
# Once the existing signing keys are provisioned:
bash tools/build_server/release.sh
```

The sync and build scripts use the same preparation step. It validates the
vendor LFS files and ScoutDrop checksums, then applies the selected patches.
They cover Noto 3D Emoji, DAP prediction, Photos, display and HDR, USB, lights,
charging, LiveDisplay, Dialer, Updater and Bluetooth. It compares the resulting Git
trees on repeat runs. A bare repo sync alone does not apply these patches.
After updating any project, review its SHA and upstream in the manifest
and recheck the series. Never run the full porting series over the Scout forks.

Scout ships Noto 3D Emoji 3.054 through the two standard Android system
font modules. The artwork and OFL license live in `vendor/motorola/scout/emoji`.
The pair adds about 215 MiB before compression. Apps with their own artwork
can still display a different style.

Every Scout build includes the same MindTheGapps selection alongside Lineage
Dialer and Messaging. Sync the pinned `vendor/gapps` project before building.
Product configuration stops if the required Google app sources are missing.

The release script enables ScoutDrop, checks the assembled product
and saves the resolved repo manifest alongside the release. Reproduce the
Scout patch commits using the same hub revision and pinned inputs. The
resolved manifest includes local patch commits and is an audit record.
Inspect the final OTA and test it on hardware before publication.

Release builds are signed with your own keys in `vendor/lineage-priv/keys` (never committed;
see the LineageOS "Signing builds" wiki). Keep the same keys for every build, or OTA updates over an
existing install fail. `tools/build_server/release.sh` stages the Scout user OTA, matching
fastboot images and `SHA256SUMS`.

## Porting to another ROM

- **LineageOS-based ROMs:** use the same manifest. If the ROM ships its own `frameworks/base`, `frameworks/av`
  or Launcher, drop the matching `remove-project`/`project` pair and apply the series instead:
  `tools/apply_patches.sh <source-tree>` (runs `git am -3` on `patches/lineage-24.0/<repo>/`).
- Rename `lineage_scout.mk` / `AndroidProducts.mk` and the `vendor/lineage` includes to the ROM's product
  makefile conventions.
- No blob access? The stock fastboot zip supplies a fallback only. It lacks the r33, CMDQ and ScoutDrop changes:
  - kernel: `tools/extract_stock_prebuilts.sh <stock.zip> device/motorola/scout` (writes `prebuilts/`, which
    the device tree uses when `device/motorola/scout-kernel` is missing)
  - vendor: `(cd device/motorola/scout && ./extract-files.py /path/to/dump-copy)`. extract-files rearranges
    the dump in place, so use a throwaway copy.
  - after a firmware update, regenerate the blob list with `tools/gen_blobs.py` and check it with
    `tools/validate_blobs.py`.

## Layout of this repo

| Path | What |
|---|---|
| `manifest/scout.xml` | Local manifest for all repos above |
| `patches/lineage-24.0/` | `git format-patch` series for platform ports and Scout preparation |
| `patches/*.patch` | Kernel changes including the MT6878 CMDQ source diff |
| `tools/build_server/` | `build.sh` (user OTA), `release.sh` (signed user OTA and images), `images.sh` (images only) |
| `tools/` | Prebuilt/blob extraction, blob-list generator, flashing helpers, AWS build server access |
| [Documentation](docs/README.md) | Release checklist, engineering references, test evidence and archive |
| `INSTALL-lineage-24.0.md` | End-user install guide |

## Never committed

SSH keys (`*.pem`), signing keys (`vendor/lineage-priv`), `*.img` in this repo, logs, and personal device data.

## Target

- **ROM:** LineageOS 24.0 (`lineage_scout-user`)
- **Stock firmware:** `A171VCH.41-15` (`XT2503-2`, RETIN); vendor is an Android 14 HAL build (board API 34)
- **Platform:** MediaTek mt6878, 64-bit only, GKI 6.1, Virtual A/B, dynamic partitions (erofs)

## License

Device tree and scripts: Apache-2.0 (see file headers). Blobs and kernel prebuilts belong to Motorola,
MediaTek and their licensors.
