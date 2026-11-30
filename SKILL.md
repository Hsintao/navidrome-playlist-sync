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
QQ Music). The agent's local script handles all Navidrome/go-music-dl API calls,
playlist updates, and scans:

```bash
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" \
  --switch-workers 6 --json
```

Routine sync does not invoke lyrics cleaning. Debian runs that independently on
a daily schedule; see section 3 only when the user explicitly asks to clean,
inspect cleaning logs, or troubleshoot the schedule.

Useful flags:
- `--name "Custom Name"`: Override the parsed playlist title.
- `--mode append|replace`: Default `append` (incrementally add new tracks).
- `--dry-run`: Parse and match against Navidrome without downloading or modifying playlists.
- `--no-download`: Only match existing Navidrome tracks and update the playlist.
- `--no-scan`: Skip the normal Navidrome scan when explicitly requested; routine sync keeps scanning enabled.
- `--no-wait`: Enqueue missing tracks and immediately sync currently available tracks without waiting.
- `--force-wait`: Wait even if `go-music-dl` already has a large queue backlog (`> --max-backlog`, default 200).
- `--no-embed`: Skip embedding cover/lyrics on download.
- `--no-auto-switch`: Skip pre-download `/inspect` and cross-source `/switch_source`.
- `--switch-workers 4`: Concurrent inspect/switch workers (default 4; this installation uses 6).
- `--clean-lyrics`: A separate single-host option, unused in routine sync or the Debian scheduled setup.
- `--wait-timeout 600`: Max seconds to wait for queue completion.

### 3. Scheduled Lyrics Cleaning and Logs (Only When Explicitly Requested)

Debian runs two independent jobs:

- **Daily at 03:23 Asia/Shanghai**: `/opt/scripts/clean_lyrics_daily.sh`
  calculates local midnight and calls `clean-lyrics --since`, content-checking
  only files created or changed that day.
- **Monthly on the 10th at 04:17 Asia/Shanghai**:
  `/opt/scripts/clean_lyrics_daily.sh --full` checks the entire library without
  `--since` as a periodic integrity sweep.

Old files in daily mode require only directory metadata traversal. Selected
files in both modes retain the content-based `already_clean` check, and a
selected audio file's `.lrc` sidecar is included even when older.

Logs persist on the mounted scripts volume:

```text
/opt/scripts/logs/clean-lyrics-YYYY-MM-DD.log
/opt/scripts/logs/clean-lyrics-full-YYYY-MM-DD.log
```

Check the scheduler or inspect the current day's log when asked:

```bash
ssh nas-root 'service cron status'
ssh nas-root 'tail -n 100 "/opt/scripts/logs/clean-lyrics-$(date +%F).log"'
```

To run today's incremental job or a manual full sweep:

```bash
ssh nas-root '/opt/scripts/clean_lyrics_daily.sh'
ssh nas-root '/opt/scripts/clean_lyrics_daily.sh --full'
```

Both jobs use the same `flock` lock to prevent overlap and log start time,
selection mode, JSON counts, errors, and exit code. They do not call
Navidrome/go-music-dl APIs. If a Navidrome refresh is explicitly needed, the
agent handles it locally after cleaning.

The active cron file is `/etc/cron.d/navidrome-clean-lyrics`. Reuse the existing
Docker Compose `command` for restart persistence: install `cron` and `ffmpeg`
alongside sshd/Python, restore the mounted cron file, run `service cron start`,
and finally exec sshd. Also restore `/root/.ssh/authorized_keys` from a dedicated
`ROOT_SSH_PUBLIC_KEY`; it differs from the dev key in this installation. No
separate entrypoint is needed.

For a custom manual incremental boundary, pass a Unix timestamp to `--since`.
The `--full` wrapper omits it automatically; a full sweep can take several
minutes on a large library. Keep `--scan` off Debian commands.
Use `--lrc-mode enhanced` only when the user specifically wants Enhanced LRC.

Before reporting manual cleaning completion, inspect `selection`,
`changed_since`, `scanned`, `cleaned`/`would_clean`, `already_clean`, `errors`,
and `error_details`. In incremental mode, `scanned` is the number of
content-checked files, not the number of directory entries visited.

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
and the missing tracks remain queued. Once the queue finishes, run locally:

```bash
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" \
  --no-download --json
```

This triggers the Navidrome scan, rematches, and appends tracks. Lyrics
cleaning remains independent on the Debian daily schedule.

### 6. Report Summary

Always present a concise summary with:
- Playlist name and source platform
- Total parsed tracks
- Already in Navidrome (skipped download)
- Auto-switched tracks (`from_source -> to_source`) and any unavailable tracks across all platforms
- Newly queued for download in `go-music-dl`
- Added to Navidrome playlist (and total tracks now in playlist)
- `navidrome_scanned` outcome
- Scheduled cleaning health: **normal / abnormal / unverified**, with the latest available run result
- Any unmatched tracks (so the user knows what is still downloading or needs manual check)

For the scheduler status, use read-only checks of `service cron status`, both cron
entries, the cleaning script's executable bit, and available logs. Normal means
cron is running, both schedules are present, and the latest completed run has
`errors: 0` plus `exit_code=0`. A missing monthly log before its first scheduled
run means `not yet run`, not failure. If these checks were not completed, report
`unverified`. Do not start cleaning merely to produce this report.
