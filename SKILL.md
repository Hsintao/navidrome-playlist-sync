---
name: navidrome-playlist-sync
description: >-
  Parse music playlist or album links (NetEase Cloud Music, QQ Music, Kugou,
  Spotify, Apple Music, etc.) via go-music-dl, download missing tracks with
  3-layer deduplication, trigger Navidrome library scan, and create or
  incrementally append tracks into a matching Navidrome playlist. Clean
  non-standard embedded and sidecar lyrics locally or directly on NAS Debian
  over SSH. Trigger whenever the user shares a playlist link/share-text, asks
  to download or sync a Navidrome playlist, or asks to clean lyrics or remove
  inline [mm:ss.xx] timestamps, even without mentioning CLI.
---

# Navidrome Playlist Sync

Sync external music playlists into Navidrome via `go-music-dl` without keeping
a browser open. Uses 3-layer deduplication:

1. **Pre-match Navidrome library**: Existing tracks are matched first and never
   sent to `go-music-dl`.
2. **Pre-download inspect & cross-source fallback**: Missing tracks are checked
   with `/inspect`; invalid, copyright-blocked, or `preview_only` tracks are
   automatically switched via `/switch_source` to another working platform
   (QQ / Kuwo / Kugou / etc.) before enqueueing.
3. **go-music-dl download queue**: Only downloadable missing tracks are
   enqueued (and `go-music-dl` applies its own persistent dedup index).
4. **Navidrome playlist dedup**: Existing playlist items are skipped when
   appending.

## Prerequisites

Configuration is read in order: CLI flags > env vars (`MUSIC_DL_URL`,
`NAVIDROME_URL`, `NAVIDROME_USER`, `NAVIDROME_PASSWORD`) > `--config` >
`~/.config/navidrome-playlist-sync/config.json` > `./config.json`.

If not configured yet, ask the user for `music_dl_url`, `navidrome_url`,
`navidrome_user`, and `navidrome_password` (never store secrets inside the
skill folder or git repo), then initialize with:

```bash
python3 scripts/sync_playlist.py init \
  --music-dl-url "http://HOST:8078/music" \
  --navidrome-url "http://HOST:4533" \
  --navidrome-user "USERNAME" \
  --navidrome-password "PASSWORD"
```

## Workflow

Run commands from the skill directory (or pass the absolute path to
`scripts/sync_playlist.py`).

### 1. Check Service Status (Optional)

```bash
python3 scripts/sync_playlist.py status
```

### 2. Sync a Playlist Link or Share Text

Pass the raw playlist URL or the entire copied share text (e.g. from NetEase /
QQ Music). Keep the control plane with the agent: the local script handles all
Navidrome/go-music-dl API calls, playlist updates, and scans. Debian is only an
SSH file-cleaning worker with a directly mounted library and ffmpeg/ffprobe.

When a sync may add new tracks, preserve the clean-before-scan order with this
split workflow:

```bash
# 1. Agent locally: parse, match, enqueue, and wait, but reserve the scan
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" \
  --switch-workers 6 --no-scan --json

# 2. Debian only: clean files; no service credentials or --scan
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics \
  "/opt/data/歌曲库2" --workers 4 --json'

# 3. Agent locally: call the Navidrome scan API, rematch, and append tracks
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" \
  --no-download --json
```

Run steps 2–3 only after the relevant download queue has completed. If step 1
reports backlog or an incomplete queue, defer them as described in section 5.
Confirm the remote cleaning counts, then the final local `navidrome_scanned`
and playlist counts before reporting completion.

Keep `sync --clean-lyrics` for an environment where one host intentionally owns
both API access and file cleaning. It does not delegate cleaning to Debian and
is not part of this split workflow.

Useful flags:
- `--name "Custom Name"`: Override the parsed playlist title.
- `--mode append|replace`: Default `append` (incrementally add new tracks).
- `--dry-run`: Parse and match against Navidrome without downloading or modifying playlists.
- `--no-download`: Only match existing Navidrome tracks and update the playlist.
- `--no-scan`: Reserve the Navidrome scan during the first pass so remote cleaning can run first.
- `--no-wait`: Enqueue missing tracks and immediately sync currently available tracks without waiting.
- `--force-wait`: Wait even if `go-music-dl` already has a large queue backlog (`> --max-backlog`, default 200).
- `--no-embed`: Skip embedding cover/lyrics on download.
- `--no-auto-switch`: Skip pre-download `/inspect` and cross-source `/switch_source`.
- `--switch-workers 4`: Concurrent inspect/switch workers (default 4; this installation uses 6).
- `--clean-lyrics`: Clean locally configured `music_dir`; only for a single-host workflow, not the Debian split workflow.
- `--wait-timeout 600`: Max seconds to wait for queue completion.

### 3. Clean Non-Standard Inline Karaoke Lyrics (Optional)

If songs display inline `[00:01.23]` timestamps inside lyric lines, losslessly
rewrite the audio `lyrics` tags and `.lrc` sidecars. `ffmpeg` and `ffprobe`
must be installed on the machine executing the script, not necessarily on the
Mac used to launch SSH.

#### NAS Debian direct mode (preferred on this installation)

Use the `nas-root` SSH alias. The script is `/opt/scripts/sync_playlist.py` and
the directly mounted library is `/opt/data/歌曲库2`. Direct ZFS access avoids
macOS SMB case-collision, long-path, bandwidth, and timeout problems.

Check the execution environment before cleaning:

```bash
ssh nas-root 'command -v python3 && command -v ffmpeg && command -v ffprobe && \
  test -w /opt/data/歌曲库2 && test -f /opt/scripts/sync_playlist.py'
```

If either media tool is missing, confirm with the user before installing the
`ffmpeg` package on Debian. A successful preflight prints all three executable
paths and exits with status 0.

```bash
# Read-only preview; no files are changed
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics \
  "/opt/data/歌曲库2" --dry-run --workers 8 --json'

# Clean files in Debian; the agent handles any subsequent Navidrome scan locally
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics \
  "/opt/data/歌曲库2" --workers 4 --json'
```

Debian needs no Navidrome or go-music-dl credentials for this role. Keep
`--scan` off the SSH command: after cleaning finishes, the agent uses its local
configuration and Navidrome client to trigger and verify any required scan.

Use `--lrc-mode enhanced` only if the user specifically wants `<mm:ss.xx>`
word-by-word Enhanced LRC instead of universal standard line-based LRC
(`standard`, default).

Before reporting completion, inspect `cleaned`/`would_clean`, `already_clean`,
`errors`, and `error_details`. When a scan was requested, separately confirm
the agent's local Navidrome result; a completed SSH command does not prove that
Navidrome has scanned the cleaned files.

#### Local or other-host fallback

```bash
python3 scripts/sync_playlist.py clean-lyrics "/path/to/music" --dry-run --json
python3 scripts/sync_playlist.py clean-lyrics "/path/to/music" --scan --json
```

The target can be a single supported audio file, a `.lrc` file, or a library
directory.

### 4. Retry Failed Queue Tasks Across Sources (`retry-failed`)

When `go-music-dl` has `failed` tasks in its download queue (e.g. copyright/VIP errors), fetch all failed tasks, skip any already present in Navidrome, find & inspect working alternatives via `/switch_source` + `/inspect`, re-enqueue them, and remove the superseded failed records:

```bash
# Dry-run preview
python3 scripts/sync_playlist.py retry-failed --dry-run --workers 6 --json

# Switch sources, re-enqueue, and clean old failed tasks
python3 scripts/sync_playlist.py retry-failed --workers 6 --json
```

Use `--keep-failed` to keep old failed queue entries instead of removing them.
User convention: when they say 「处理一下失败的下载」 (or `status` shows failed
tasks piling up), run the non-dry-run command above with `--workers 6` directly
and report how many were re-enqueued vs. had no working source.

### 5. Handle Queue Backlog Gracefully

**If tracks stay unmatched after a completed queue**, do not assume they are
simply missing — check the library files themselves. Two recurring causes:

1. **Corrupt downloads**: the source returned a fragment. Verify with
   `ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1 <file>`
   — `moov atom not found` or a suspiciously small size (3-5 MB for a song that
   should be 30 MB+) means it is broken. Delete it, then force a different
   source via `MusicDLClient.switch_source()` and re-enqueue (the netease
   source hands out broken `.m4a` for some tracks; kugou/kuwo usually deliver
   proper FLAC).
2. **Bad or missing tags**: the file plays fine but Navidrome shows an empty
   artist or a garbled title (e.g. `十八号外滩` for `外滩十八号`), so the
   matcher cannot pair it. Rewrite tags with
   `ffmpeg -i in.ogg -c:a copy -map_metadata -1 -metadata title=... -metadata artist=... out.ogg`,
   then trigger a **full** scan (`startScan` with `fullScan=true`) — a quick
   scan will not pick up retagged files reliably.

After fixing, re-run `sync <url> --no-download` to append the now-available
tracks to the playlist incrementally.

**Queue stalls: `qq`-source tasks hang forever.** go-music-dl downloads one
track at a time, and a `qq` task will sit in `downloading` with a frozen
`UpdatedAt` indefinitely, blocking everything behind it (`success` stops
increasing while `waiting` keeps growing). Detect it by polling
`/api/downloads/queue?status=downloading` twice ~30 s apart; if `UpdatedAt`
has not moved for >4 min, the task is dead. Fix: `DELETE /api/downloads/queue/{id}`,
then re-enqueue the same song through `switch_source()` (kugou/kuwo/migu/netease
all work). The worker resumes on its own within ~1 min after the dead task is
removed. During large batch syncs, run a watchdog loop that sweeps for
`qq`-source and stale tasks every couple of minutes.

**Locating the library**: Navidrome's actual root may differ from what the
share names suggest. Confirm by comparing a known track's `path` from
`search3` against candidate directories (here: the flat `歌曲库2` with
`歌名 - 歌手.ext` files, not the artist/album-structured `歌曲库`).

If `go-music-dl` has a large existing queue backlog (`wait_skipped_due_to_backlog: true`
in the JSON output), or new downloads finish after `--no-wait`/`retry-failed`,
do **not** block waiting for hours. Explain that available tracks were synced
and the missing tracks remain queued. Once that queue finishes, clean the new
files before rescanning and appending them:

```bash
# Clean first; no standalone scan is needed here
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics \
  "/opt/data/歌曲库2" --workers 4 --json'

# Agent locally: trigger the Navidrome scan, rematch, and append tracks
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" \
  --no-download --json
```

Run the standalone cleaner first because `--no-download` does not invoke the
`sync --clean-lyrics` branch. Confirm zero or explicitly reviewed cleaning
errors, then confirm `navidrome_scanned: true` and the final playlist counts.

### 6. Report Summary

Always present a concise summary with:
- Playlist name and source platform
- Total parsed tracks
- Already in Navidrome (skipped download)
- Auto-switched tracks (`from_source -> to_source`) and any unavailable tracks across all platforms
- Newly queued for download in `go-music-dl`
- Added to Navidrome playlist (and total tracks now in playlist)
- New-track lyrics cleaning and `navidrome_scanned` outcome; for standalone cleaning, include cleaned/error counts
- Any unmatched tracks (so the user knows what is still downloading or needs manual check)
