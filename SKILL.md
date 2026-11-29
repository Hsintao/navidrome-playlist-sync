---
name: navidrome-playlist-sync
description: >-
  Parse music playlist or album links (NetEase Cloud Music, QQ Music, Kugou,
  Spotify, Apple Music, etc.) via go-music-dl, download missing tracks with
  3-layer deduplication, trigger Navidrome library scan, and create or
  incrementally append tracks into a matching Navidrome playlist. Trigger
  whenever the user shares a music playlist link/share-text or asks to download
  a playlist and sync/create it in Navidrome, even without mentioning CLI.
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
QQ Music):

```bash
python3 scripts/sync_playlist.py sync "<playlist-url-or-share-text>" --json
```

Useful flags:
- `--name "Custom Name"`: Override the parsed playlist title.
- `--mode append|replace`: Default `append` (incrementally add new tracks).
- `--dry-run`: Parse and match against Navidrome without downloading or modifying playlists.
- `--no-download`: Only match existing Navidrome tracks and update the playlist.
- `--no-wait`: Enqueue missing tracks and immediately sync currently available tracks without waiting.
- `--force-wait`: Wait even if `go-music-dl` already has a large queue backlog (`> --max-backlog`, default 200).
- `--no-embed`: Skip embedding cover/lyrics on download.
- `--no-auto-switch`: Skip pre-download `/inspect` and cross-source `/switch_source`.
- `--switch-workers 4`: Concurrent inspect/switch workers (default 4).
- `--clean-lyrics`: Clean inline `[mm:ss.xx]` karaoke tags in configured `music_dir` before scanning Navidrome.
- `--wait-timeout 600`: Max seconds to wait for queue completion.

### 3. Clean Non-Standard Inline Karaoke Lyrics (Optional)

If songs downloaded with embedded lyrics display inline `[00:01.23]` timestamps inside lines in Navidrome players, losslessly rewrite their embedded `lyrics` tag (and `.lrc` sidecars) via `ffmpeg`/`ffprobe`:

```bash
# Dry-run check on a single file or music library directory
python3 scripts/sync_playlist.py clean-lyrics "/path/to/music" --dry-run --json

# Clean and trigger Navidrome rescan
python3 scripts/sync_playlist.py clean-lyrics "/path/to/music" --scan --json
```

Use `--lrc-mode enhanced` only if the user specifically wants `<mm:ss.xx>` word-by-word Enhanced LRC instead of universal standard line-based LRC (`standard`, default).

### 4. Retry Failed Queue Tasks Across Sources (`retry-failed`)

When `go-music-dl` has `failed` tasks in its download queue (e.g. copyright/VIP errors), fetch all failed tasks, skip any already present in Navidrome, find & inspect working alternatives via `/switch_source` + `/inspect`, re-enqueue them, and remove the superseded failed records:

```bash
# Dry-run preview
python3 scripts/sync_playlist.py retry-failed --dry-run --workers 6 --json

# Switch sources, re-enqueue, and clean old failed tasks
python3 scripts/sync_playlist.py retry-failed --workers 6 --json
```

Use `--keep-failed` to keep old failed queue entries instead of removing them.

### 5. Handle Queue Backlog Gracefully

If `go-music-dl` has a large existing queue backlog (`wait_skipped_due_to_backlog: true`
in the JSON output), do **not** block waiting for hours:
- Explain to the user that missing tracks were queued in `go-music-dl`, and all
  already-available tracks have already been added to the Navidrome playlist.
- Tell the user they can re-run with `--no-download` (or full `sync`) once the
  queue finishes to incrementally append the newly downloaded tracks.

### 6. Report Summary

Always present a concise summary with:
- Playlist name and source platform
- Total parsed tracks
- Already in Navidrome (skipped download)
- Auto-switched tracks (`from_source -> to_source`) and any unavailable tracks across all platforms
- Newly queued for download in `go-music-dl`
- Added to Navidrome playlist (and total tracks now in playlist)
- Any unmatched tracks (so the user knows what is still downloading or needs manual check)
