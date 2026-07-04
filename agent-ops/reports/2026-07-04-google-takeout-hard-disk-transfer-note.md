# Google Takeout Hard Disk Transfer Note - 2026-07-04

Status checked: 2026-07-04 17:08:57 IST.

## Current State

- Local source manifest: `/Users/p/Downloads/Takeout/archive_browser.html`
- Takeout archive id: `2fff9a35-d2e5-4011-bf45-946baab5ab35`
- Account shown by archive browser: `ps41066@gmail.com`
- Export generated: 2026-07-03 22:14:44 PDT
- Archive browser size on local disk: 9,492,751 bytes
- Total export shown by archive browser: 746.71 GB
- Products in archive: 2
- Google Photos: 58,436 files, 746.36 GB
- YouTube and YouTube Music: 58 files, 363.6 MB
- Live Takeout manage URL was provided by the user, but the session token is not recorded here.

## Mounted Disk State

- Mounted disk path: `/Volumes/pratik_data`
- Device: WD Elements 1048
- Physical disk: `disk4`
- Volume: `disk4s2`
- Format: ExFAT
- Writable: yes
- Volume size: 999.99 GB
- Free space before Takeout transfer setup: 964.9 GB
- Existing used space: about 35.1 GB
- USB link: USB 3.1, up to 5 Gb/s
- USB bus power: 896 mA required of 900 mA available
- SMART: `system_profiler` reports verified for the physical USB device; `diskutil info /Volumes/pratik_data` reports SMART not supported for the mounted ExFAT partition.

## First Package Setup

- Raw archive root:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35`
- First package download folder:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/zip/package-01`
- Manifest copy on disk:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/manifest/archive_browser.html`
- Transfer manifest:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/manifest/transfer-manifest.tsv`
- Live monitor TSV:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/package-01-download-monitor.tsv`
- Live monitor status:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/package-01-status.txt`
- Live monitor PID:
  `89269`
- Local dashboard:
  `http://127.0.0.1:8796/`
- Local dashboard PID:
  `91841`
- Local dashboard URL file:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/package-01-dashboard.url`
- Network signal TSV:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/package-01-network-monitor.tsv`
- Network signal status:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/package-01-network-status.txt`
- Network signal PID:
  `96219`
- Monitor expected target is currently the full archive total from the archive browser: 746,710,000,000 bytes. This gives an overall archive ETA projection once bytes start arriving. The exact first-package ETA needs the package size from the Takeout page or Chrome download UI.

## Disk Baseline Before Download

Recorded in:
`/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/logs/disk-baseline.txt`

512 MiB baseline:

- Write: 536,870,912 bytes in 5.262778 seconds = 102,012,837 bytes/sec.
- Read: 536,870,912 bytes in 4.131562 seconds = 129,943,811 bytes/sec.

## Package 01 Start Diagnostic

Checked at 2026-07-04 17:39:52 IST:

- Monitor process `89269` was running.
- Package folder was still empty.
- Monitor TSV still showed `total_bytes=0`.
- No recent Takeout/ZIP/TGZ/partial-download file was found under `~/Downloads`.
- No recent Takeout/ZIP/TGZ/partial-download file was found under `/Volumes/pratik_data`.
- Conclusion: the download had not reached the filesystem yet. Most likely causes are that the Takeout download was not clicked, Chrome is waiting for a save-location prompt, authentication/confirmation is blocking the click, or Chrome is still pointed at another tab/page.

## Package 01 Active Transfer Diagnostic

Checked at about 2026-07-04 18:03 IST:

- Active file:
  `/Volumes/pratik_data/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/zip/package-01/takeout-20260704T040128Z-4-001.zip.crdownload`
- Chrome history reported package size:
  53,687,536,048 bytes.
- Live bytes seen around the check:
  about 1.87 GB.
- Recent sample speeds were roughly 4.7-10.3 MB/s.
- Active average speed after bytes began landing was about 10.3 MB/s.
- Disk baseline write speed was about 102.0 MB/s, so the current transfer is not disk-write limited. The bottleneck is upstream/network/browser/Google delivery.
- The dashboard was corrected to use the first package target instead of the full 746.71 GB archive target, and to compute average speed from active transfer time instead of including the earlier zero-byte wait.
- The earlier 200+ hour ETA was therefore not a valid first-package ETA. It came from full-archive target math plus idle wait time.
- The dashboard now shows two ETAs separately:
  - current package ETA for the 53,687,536,048 byte file;
  - full archive ETA for the 746.71 GB export at the current active pace.
- Apple `networkQuality -s` run while the transfer was active reported:
  - downlink capacity: 38.111 Mbps, about 4.76 MB/s;
  - uplink capacity: 60.750 Mbps;
  - idle latency: 112.667 ms;
  - uplink responsiveness: low;
  - downlink responsiveness: low.
- Interpretation: the hard disk is not the bottleneck. The observed Takeout pace is close to the independently measured active downlink capacity, so the current bottleneck is on the network/Google/browser delivery side. This does not by itself prove Google-specific throttling, because the general network test was also low while the transfer was running.
- Added lightweight network sampler on interface `en0`:
  - records receive/transmit byte counters every 5 seconds;
  - records one ping to `8.8.8.8` every 5 seconds;
  - records input/output interface errors;
  - avoids repeated full bandwidth tests so the measurement does not fight the Takeout download.
- Added dashboard charts:
  - Chrome file-write speed over time;
  - network RX versus Chrome file-write speed;
  - ping latency over time;
  - package progress over time.
- Example later live status:
  - bytes seen: about 5.18 GB;
  - file active average: about 7.59 MB/s;
  - instant file speed: about 3.86 MB/s;
  - network RX: about 11.19 MB/s;
  - ping: about 47 ms;
  - package progress: about 9.64%.

## Blockers Before Transfer

- External hard disk was not mounted on the first pass. It is now mounted as `/Volumes/pratik_data`.
- Internal Mac free space is about 22.62 GB, so this 746.71 GB export must not be staged on the internal disk.
- Chrome bridge is not available to Codex in this session, so the live Takeout page part list was not inspected. Diagnostics showed Chrome is installed/running, the Codex Chrome Extension is installed/enabled, and the native host manifest is correct, but no browser backend was exposed.

## Direct Web To Hard Disk

This is possible once the disk mounts.

Preferred safe path:

1. Mount the hard disk and verify its path under `/Volumes/<disk-name>`.
2. Create a raw immutable destination:
   `/Volumes/<disk-name>/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/zip/`
3. Set the browser download location to that `zip/` folder before clicking any Takeout download part.
4. Download each Google Takeout archive part directly into that folder.
5. After each part finishes, record filename, byte size, modified time, and SHA-256.
6. Do not extract or edit the raw archive in place.

Avoid:

- Downloading to `~/Downloads` first. There is not enough local free space.
- Moving partial browser downloads manually.
- Extracting into the same folder as the raw archive parts.
- Treating Google Photos API or YouTube API pulls as replacements for Takeout.

## Proposed Disk Layout

```text
/Volumes/<disk-name>/
  google_takeout_raw/
    2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35/
      zip/
      manifest/
        archive_browser.html
        transfer-manifest.tsv
        sha256sums.txt
        source-overlap-note.md
      reports/
        extracted-folder-inventory.md
  photo_working_library/
    extracted/
    normalized/
    annotations/
    checksums/
    reports/
  existing_imports/
    amaatra/
    gopro/
    timelapse/
```

## Source Overlap Rules

- Takeout is the gold raw archive lane.
- Google Photos API / Picker is a limited live-access lane, not a full historical media export.
- YouTube Data API is a partial/live metadata lane. It does not provide private watch history.
- Existing Suite state from `generated/2026-07-03-google-source-lane-id-setup.md`:
  - `google`: 11 Google API inventory receipt rows.
  - `gmail`: 6,469 Gmail API pulled metadata rows.
  - `youtube`: 8 existing public YouTube child rows.
  - First Google API pull downloaded no Gmail bodies, no Drive files, no Photos media, and no videos.
- Therefore this Takeout archive should be stored as raw source evidence first, then reconciled against API receipts by service, native id, timestamp, filename, and checksum where available.

## Parsed Inventory From Archive Browser

### Google Photos Extension Counts

| Extension | Files |
|---|---:|
| `.json` | 28071 |
| `.jpg` | 14660 |
| `.mp4` | 6384 |
| `.heic` | 3266 |
| `.png` | 2626 |
| `.mov` | 2505 |
| `.jpeg` | 729 |
| `.webp` | 67 |
| `.dng` | 58 |
| `(none)` | 33 |
| `.gif` | 23 |
| `.thm` | 10 |
| `.mkv` | 1 |
| `.3gp` | 1 |
| `.heif` | 1 |
| `.avif` | 1 |

### Google Photos Top-Level Folders

| Folder | Files |
|---|---:|
| Photos from 2020 | 9992 |
| Photos from 2021 | 9990 |
| Photos from 2025 | 6377 |
| Photos from 2022 | 6331 |
| Photos from 2026 | 4458 |
| Trash | 3684 |
| Photos from 2024 | 3510 |
| Photos from 2023 | 2795 |
| Photos from 2019 | 1565 |
| Coorg | 1135 |
| Himachal 22 | 864 |
| Uttrakhand 22 | 828 |
| uttrakhand | 775 |
| Savandurga | 740 |
| Clothing(1) | 473 |
| rashil | 430 |
| Delhi 22 | 388 |
| delhi | 369 |
| Maps | 361 |
| himachal | 360 |
| sissu | 333 |
| Charts | 293 |
| Himachal 2021 | 253 |
| Mushrooms | 205 |
| Ai img and vid | 198 |
| him2021pt1 | 191 |
| Photos from 2016 | 130 |
| football hemu July 2024 | 129 |
| Calisthenics | 127 |
| zanskar | 119 |
| Photos from 2017 | 94 |
| Photos from 2018 | 55 |
| Date me | 52 |
| project himachal | 51 |
| Photos from 2015 | 44 |
| Himachal all | 43 |
| saffron notes | 43 |
| Failed Videos | 40 |
| 360 | 39 |
| Football | 39 |
| him2021pt2 | 39 |
| haryana | 38 |
| Pratik qwen | 37 |
| Waiste | 36 |
| Saffron | 34 |
| farming | 29 |
| Untitled | 27 |
| GoPro | 25 |
| kodai 2k23 | 23 |
| Archive | 22 |
| Footy | 19 |
| Waynad2019all | 19 |
| Cryptic | 17 |
| Go pro all | 17 |
| Amaatra | 15 |
| amaatra training | 15 |
| Photos from 1970 | 12 |
| Pratik | 12 |
| football | 11 |
| Infinite builders. | 11 |
| Gopro | 9 |
| Tarball | 9 |
| Relentless | 8 |
| AP | 7 |
| Back | 7 |
| Locked Folder | 7 |
| Photos from 2002 | 6 |
| Timelapse | 5 |
| Workouts | 5 |
| Clothing | 3 |
| prabdeep | 3 |
| Photos from 2009 | 2 |
| Photos from 2014 | 2 |
| Stickers | 2 |

### YouTube Extension Counts

| Extension | Files |
|---|---:|
| `.csv` | 38 |
| `.mp4` | 17 |
| `.html` | 2 |
| `.jpg` | 1 |

### YouTube Top-Level Folders

| Folder | Files |
|---|---:|
| playlists | 20 |
| videos | 17 |
| channels | 6 |
| posts | 3 |
| video metadata | 3 |
| comments | 2 |
| history | 2 |
| clips | 1 |
| creator-demographics | 1 |
| live chats | 1 |
| music (library and uploads) | 1 |
| subscriptions | 1 |

## Next Verification Commands After Disk Mounts

```bash
ls -la /Volumes
diskutil info /Volumes/<disk-name>
df -h /Volumes/<disk-name>
DEST=/Volumes/<disk-name>/google_takeout_raw/2026-07-03_2fff9a35-d2e5-4011-bf45-946baab5ab35
mkdir -p "$DEST"/{zip,manifest,reports}
cp /Users/p/Downloads/Takeout/archive_browser.html "$DEST"/manifest/
shasum -a 256 "$DEST"/zip/*
```
