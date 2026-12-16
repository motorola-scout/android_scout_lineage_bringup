# Scout documentation

Motorola Edge 60 Fusion (XT2503-2, RETIN) · LineageOS 24.0 · Android 17

| Task | Start here |
|---|---|
| Investigate the running ROM | [December 14 findings, priorities and reproduction steps](evidence/scout-investigations-20261214.md) |
| Decide what goes into the next build | [Release checklist and open issues](release.md) |
| Sync, prepare, build and sign | [Build guide](../README.md#building-lineageos-240) · [Pinned inputs](../manifest/scout.xml) |
| Taku-on-Scout, isolated, do not merge | [Variant manifest, lanes, and build entry](taku-on-scout.md) |
| Install or update a released build | [Installation guide](../INSTALL-lineage-24.0.md) |
| Verify kernel and modules | [r33, CMDQ and module compatibility](reference/scout-gki-r33.md) |
| Work on ScoutDrop | [Component map](../airdrop/README.md) · [Driver build](../airdrop/BUILDING.md) |
| Trace earlier fixes | [Bug catalogue](reference/BUGS.md) · [Upstream submission notes](reference/UPSTREAMING.md) |

## Test evidence

These records describe the hardware and software present at the time of each test.
Use the release checklist above for current decisions.

- December 14 · [r33 first boot](evidence/scout-r33-live-20261214.md) and [kernel and UX review](evidence/scout-review-20261214.md)
- December 13 · [Dolby and head tracking](evidence/dolby-headtracking-20261213.md) and [UX experiments](evidence/scout-ux-20261213.md)

## History

[Archived plans and infrastructure](archive/README.md) preserve old assumptions for debugging.
Keep one active checklist. Add dated results to evidence, keep repeatable procedures in
reference, and move retired plans to the archive. Keep device logs and signing keys out of Git.
