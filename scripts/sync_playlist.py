#!/usr/bin/env python3
"""
navidrome-playlist-sync:
Parse external music playlists via go-music-dl, download missing tracks with
3-layer deduplication, trigger a Navidrome library scan, and create or
incrementally update a matching playlist in Navidrome.

Zero third-party dependencies (Python 3.9+ standard library only).
"""

from __future__ import annotations

import argparse
import concurrent.futures
from dataclasses import dataclass, field, asdict
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any


DEFAULT_CONFIG_PATH = Path.home() / ".config" / "navidrome-playlist-sync" / "config.json"
DEFAULT_SUBSONIC_VERSION = "1.16.1"
DEFAULT_CLIENT_NAME = "navidrome-playlist-sync"
BATCH_SIZE = 40

# Compact Traditional -> Simplified mapping focused on CJK music titles & artists.
_TRAD = (
    "愛戀夢風雲淚聽話說誰這個來時間開關門問紅藍綠黃無與為變動總結終經過還對錯點線"
    "飛機車馬鳥魚龍鳳國華東見親觀覺記億許願讓給別離難舊樂聲響調韻詩詞書畫寫讀學歸轉"
    "輪輕長遠淺實虛滿獨單雙兩萬億裡裏邊頭臉腳傷藥煙銀鐵銅寶貝錢買賣緣運氣會該應當將"
    "從後內極嗎囉麼樣卻雖異殘補換選擇決計數幾壞醜鹹熱涼溫濕乾淨髒飄搖擺彈灑溼癡瘋聰"
    "曉勝敗贏輸戰爭鬥靜寧穩亂煩惱憂歡謝義禮剛強軟銳禍災險護衛棄撿擁牽隱滅燒飲聞觸體"
    "驗試尋視張陳劉吳鄭馮楊呂嚴鄒蘇魯韋鮑費賀湯羅畢鄔齊顧蕭談龐紀項閔賈婁顏鍾駱盧"
    "繆鄧鈕龔陸榮儲烏宮欒厲葉薊懷賴藺喬陰鬱蒼黨譚貢勞酈農莊閻連習陽廣闕歐師鞏聶簡"
    "饒養豐權蓋孫軒轅鮮顓穀塗欽帥況譙歲晝霧電閃塵網闋輝駒詠學陳榮艷憶蓮鄭傑許羅鳳"
    "葉盧關楊兒謝蘇漢嫻達極溫黃衛側軒詩鄧強華伊健智鎮濤蔡區瑞韶振麥潔啟賢鄺松寶吳"
    "繼續闊歲真幾許順鐵灘萬憑來滾麗當講見愛霧傳說遙遠陽蘭會廳藍飛衝擊禱誇損單時無限"
    "輪龍傾約湧曖傷飄館歸處機諾聲夢兩滄親鐘兒漢記做選擇誠殺痛邊緣終麗舞共歲間戀過"
    "萬歲對靜開來傾楓葉現識顆變們鍾櫻樹斷點艷絕習驕號只"
)
_SIMP = (
    "爱恋梦风云泪听话说谁这个来时间开关门问红蓝绿黄无与为变动总结终经过还对错点线"
    "飞机车马鸟鱼龙凤国华东见亲观觉记亿许愿让给别离难旧乐声响调韵诗词书画写读学归转"
    "轮轻长远浅实虚满独单双两万亿里里边头脸脚伤药烟银铁铜宝贝钱买卖缘运气会该应当将"
    "从后内极吗啰么样却虽异残补换选择决计数几坏丑咸热凉温湿干净脏飘摇摆弹洒湿痴疯聪"
    "晓胜败赢输战争斗静宁稳乱烦恼忧欢谢义礼刚强软锐祸灾险护卫弃捡拥牵隐灭烧饮闻触体"
    "验试寻视张陈刘吴郑冯杨吕严邹苏鲁韦鲍费贺湯罗毕邬齐顾萧谈庞纪项闵贾娄颜钟骆卢"
    "缪邓钮龚陆荣储乌宫栾厉叶蓟怀赖蔺乔阴郁苍党谭贡劳郦农庄阎连习阳广阙欧师巩聂简"
    "饶养丰权盖孙轩辕鲜颛谷涂钦帅况谯岁昼雾电闪尘网阕辉驹咏学陈荣艳忆莲郑杰许罗凤"
    "叶卢关杨儿谢苏汉娴达极温黄卫侧轩诗邓强华伊健智镇涛蔡区瑞韶振麦洁启贤邝松宝吴"
    "继续阔岁真几许顺铁滩万凭来滚丽当讲见爱雾传说遥远阳兰会厅蓝飞冲击祷夸损单时无限"
    "轮龙倾约涌暧伤飘馆归处机诺声梦两沧亲钟儿汉记做选择诚杀痛边缘终丽舞共岁间恋过"
    "万岁对静开来倾枫叶现识颗变们钟樱树断点艳绝习骄号只"
)
_TRAD_TO_SIMP = {ord(t): ord(s) for t, s in zip(_TRAD, _SIMP) if t != s}
# Ensure 湯 -> 汤 is explicitly fixed (avoid typo above)
_TRAD_TO_SIMP[ord("湯")] = ord("汤")

_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_BRACKET_RE = re.compile(r"\s*[\(\[（【][^\)\]）】]*[\)\]）】]")
_ARTIST_SPLIT_RE = re.compile(r"\s*(?:/|、|,|，|&|;|；|\bfeat\.?\b|\bft\.?\b|×| x )\s*", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^\w\u4e00-\u9fff]+")
_VARIANT_KEYWORDS = ("live", "remix", "dj", "伴奏", "纯音乐", "instrumental", "ktv", "翻唱", "cover", "demo", "acoustic")
_LOSSLESS_SUFFIXES = {"flac", "alac", "wav", "ape", "dsf", "dff", "aiff"}
_AUDIO_EXTENSIONS = {".flac", ".mp3", ".m4a", ".ogg", ".opus", ".wma", ".wav"}
_LRC_TIMING_TOKEN_RE = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")
_LRC_LEADING_TIMING_RE = re.compile(r"^(?:\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\])+")
_LRC_META_LINE_RE = re.compile(r"^\[[A-Za-z][A-Za-z0-9_-]*:[^\]]*\]$")


@dataclass
class PlaylistTrack:
    id: str
    source: str
    name: str
    artist: str
    album: str = ""
    duration: int = 0
    cover: str = ""
    extra: str = ""


@dataclass
class ParsedPlaylist:
    title: str
    source: str
    external_id: str
    link: str
    creator: str = ""
    kind: str = "playlist"
    tracks: list[PlaylistTrack] = field(default_factory=list)


@dataclass
class NavidromeSong:
    id: str
    title: str
    artist: str
    album: str = ""
    duration: int = 0
    suffix: str = ""
    path: str = ""


def extract_url(raw_input: str) -> str:
    match = _URL_RE.search(raw_input.strip())
    if not match:
        raise ValueError("未在输入中找到有效链接 (http:// 或 https://)")
    return match.group(0).rstrip(".,;:!?，。；：！？)）】」』\"'")


def to_simplified(text: str) -> str:
    return text.translate(_TRAD_TO_SIMP)


def normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").strip().lower()
    s = to_simplified(s)
    return _SPACE_RE.sub(" ", s)


def strip_brackets(text: str) -> str:
    return _SPACE_RE.sub(" ", _BRACKET_RE.sub("", text)).strip()


def compact_key(text: str) -> str:
    return _NON_ALNUM_RE.sub("", normalize_text(text))


def split_artists(artist: str) -> set[str]:
    norm = normalize_text(artist)
    if not norm:
        return set()
    parts = [p.strip() for p in _ARTIST_SPLIT_RE.split(norm) if p.strip()]
    tokens = set()
    for part in parts:
        cleaned = _NON_ALNUM_RE.sub("", part)
        if cleaned:
            tokens.add(cleaned)
    full = _NON_ALNUM_RE.sub("", norm)
    if full:
        tokens.add(full)
    return tokens


def contains_variant_keyword(text: str) -> bool:
    low = normalize_text(text)
    return any(kw in low for kw in _VARIANT_KEYWORDS)


class _MusicDLHTMLParser(HTMLParser):
    """Parse playlist metadata and song-card items from go-music-dl /search HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.tracks: list[PlaylistTrack] = []
        self.total_pages: int = 1
        self._page_title: str = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
            return

        if tag == "div" and attr_map.get("id") == "batch-toolbar":
            try:
                self.total_pages = max(1, int(attr_map.get("data-total-pages") or "1"))
            except ValueError:
                self.total_pages = 1

        if tag == "button":
            onclick = attr_map.get("onclick", "")
            if "importCollectionFromButton" in onclick or attr_map.get("data-content-type"):
                for key in ("data-name", "data-source", "data-external-id", "data-link", "data-creator", "data-content-type"):
                    if attr_map.get(key):
                        self.meta.setdefault(key, attr_map[key])
            if "downloadWholeCollection" in onclick or attr_map.get("data-container-id"):
                mapping = {
                    "data-container-kind": "data-content-type",
                    "data-container-id": "data-external-id",
                    "data-container-source": "data-source",
                    "data-container-link": "data-link",
                    "data-creator": "data-creator",
                }
                for src_k, dst_k in mapping.items():
                    if attr_map.get(src_k):
                        self.meta.setdefault(dst_k, attr_map[src_k])

        if tag == "li":
            classes = set(attr_map.get("class", "").split())
            if "song-card" in classes and attr_map.get("data-id") and attr_map.get("data-source"):
                try:
                    duration = int(attr_map.get("data-duration") or "0")
                except ValueError:
                    duration = 0
                self.tracks.append(
                    PlaylistTrack(
                        id=attr_map.get("data-id", "").strip(),
                        source=attr_map.get("data-source", "").strip(),
                        name=attr_map.get("data-name", "").strip(),
                        artist=attr_map.get("data-artist", "").strip(),
                        album=attr_map.get("data-album", "").strip(),
                        duration=duration,
                        cover=attr_map.get("data-cover", "").strip(),
                        extra=attr_map.get("data-extra", "").strip(),
                    )
                )

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._page_title += data


class MusicDLClient:
    def __init__(self, base_url: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(
        self,
        path: str,
        method: str = "GET",
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> bytes:
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json, text/html;q=0.9"}
        if extra_headers:
            headers.update(extra_headers)
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"go-music-dl HTTP {exc.code} ({path}): {body[:300]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接 go-music-dl ({url}): {exc.reason}") from exc

    def healthz(self) -> dict[str, Any]:
        raw = self._request("/healthz")
        return json.loads(raw.decode("utf-8"))

    def get_queue(self, page: int = 1, status: str = "") -> dict[str, Any]:
        params = {"page": str(page)}
        if status:
            params["status"] = status
        raw = self._request(f"/api/downloads/queue?{urllib.parse.urlencode(params)}")
        return json.loads(raw.decode("utf-8"))

    def list_queue_by_status(self, status: str) -> list[dict[str, Any]]:
        tasks: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        page = 1
        total_pages = 1
        while page <= total_pages:
            res = self.get_queue(page=page, status=status)
            total_pages = max(1, int(res.get("total_pages") or 1))
            batch = res.get("tasks") or []
            if not batch:
                break
            for item in batch:
                tid = item.get("ID")
                if isinstance(tid, int) and tid not in seen_ids:
                    seen_ids.add(tid)
                    tasks.append(item)
            page += 1
        return tasks

    def remove_queue_task(self, task_id: int) -> bool:
        try:
            self._request(
                f"/api/downloads/queue/{task_id}",
                method="DELETE",
                extra_headers={"X-Requested-With": "XMLHttpRequest"},
            )
            return True
        except Exception:
            return False

    def inspect_song(self, track: PlaylistTrack) -> dict[str, Any]:
        params: dict[str, str] = {
            "id": track.id,
            "source": track.source,
            "duration": str(track.duration or 0),
        }
        if track.extra:
            params["extra"] = track.extra
        path = f"/inspect?{urllib.parse.urlencode(params)}"
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {"valid": False, "preview_only": False, "status": "error", "error": str(exc)}

    def switch_source(self, track: PlaylistTrack) -> PlaylistTrack | None:
        params: dict[str, str] = {
            "name": track.name,
            "artist": track.artist,
            "source": track.source,
            "duration": str(track.duration or 0),
        }
        path = f"/switch_source?{urllib.parse.urlencode(params)}"
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            return None
        except Exception:
            return None

        new_id = str(data.get("id", "")).strip()
        new_source = str(data.get("source", "")).strip()
        if not new_id or not new_source:
            return None

        raw_extra = data.get("extra", "")
        if isinstance(raw_extra, dict):
            extra_str = json.dumps(raw_extra, ensure_ascii=False)
        elif raw_extra is None:
            extra_str = ""
        else:
            extra_str = str(raw_extra)

        try:
            duration = int(data.get("duration") or track.duration or 0)
        except (TypeError, ValueError):
            duration = track.duration

        return PlaylistTrack(
            id=new_id,
            source=new_source,
            name=str(data.get("name") or track.name).strip(),
            artist=str(data.get("artist") or track.artist).strip(),
            album=str(data.get("album") or track.album).strip(),
            duration=duration,
            cover=str(data.get("cover") or track.cover).strip(),
            extra=extra_str,
        )

    def parse_playlist(self, playlist_url: str) -> ParsedPlaylist:
        all_tracks: list[PlaylistTrack] = []
        seen_keys: set[tuple[str, str]] = set()
        meta: dict[str, str] = {}
        page = 1
        total_pages = 1

        while page <= total_pages:
            qs = urllib.parse.urlencode({"q": playlist_url, "page": str(page)})
            html_text = self._request(f"/search?{qs}").decode("utf-8", errors="replace")
            parser = _MusicDLHTMLParser()
            parser.feed(html_text)
            if page == 1:
                meta = parser.meta
                total_pages = parser.total_pages
            for track in parser.tracks:
                key = (track.source, track.id)
                if key not in seen_keys:
                    seen_keys.add(key)
                    all_tracks.append(track)
            if not parser.tracks:
                break
            page += 1

        if not all_tracks:
            raise RuntimeError("未能从该链接解析到任何歌曲，请确认链接有效且平台 Cookie（如需要）已配置。")

        source = meta.get("data-source") or all_tracks[0].source
        external_id = meta.get("data-external-id", "")
        title = meta.get("data-name") or (f"{source}-{external_id}" if external_id else "导入歌单")
        return ParsedPlaylist(
            title=title.strip(),
            source=source.strip(),
            external_id=external_id.strip(),
            link=meta.get("data-link") or playlist_url,
            creator=meta.get("data-creator", "").strip(),
            kind=meta.get("data-content-type") or "playlist",
            tracks=all_tracks,
        )

    def enqueue_songs(self, tracks: list[PlaylistTrack], embed: bool = True) -> dict[str, int]:
        if not tracks:
            return {"added": 0, "existing": 0}
        total_added = 0
        total_existing = 0
        chunk_size = 2000
        for idx in range(0, len(tracks), chunk_size):
            batch = tracks[idx : idx + chunk_size]
            payload = {
                "request_id": f"nps-{uuid.uuid4().hex[:16]}",
                "songs": [
                    {
                        "id": t.id,
                        "source": t.source,
                        "name": t.name,
                        "artist": t.artist,
                        "album": t.album,
                        "cover": t.cover,
                        "extra": t.extra,
                        "embed": embed,
                    }
                    for t in batch
                ],
            }
            raw = self._request(
                "/api/downloads/queue",
                method="POST",
                json_body=payload,
                extra_headers={"X-Requested-With": "XMLHttpRequest"},
            )
            res = json.loads(raw.decode("utf-8"))
            total_added += int(res.get("added", 0))
            total_existing += int(res.get("existing", 0))
        return {"added": total_added, "existing": total_existing}


class NavidromeClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout

    def call(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        salt = secrets.token_hex(6)
        token = hashlib.md5((self.password + salt).encode("utf-8")).hexdigest()
        query_items: list[tuple[str, str]] = [
            ("u", self.username),
            ("t", token),
            ("s", salt),
            ("v", DEFAULT_SUBSONIC_VERSION),
            ("c", DEFAULT_CLIENT_NAME),
            ("f", "json"),
        ]
        if params:
            for k, v in params.items():
                if isinstance(v, (list, tuple)):
                    for item in v:
                        query_items.append((k, str(item)))
                elif v is not None:
                    query_items.append((k, str(v)))

        url = f"{self.base_url}/rest/{endpoint}?{urllib.parse.urlencode(query_items)}"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Navidrome HTTP {exc.code} ({endpoint}): {body[:300]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接 Navidrome ({self.base_url}): {exc.reason}") from exc

        sub = data.get("subsonic-response", {})
        if sub.get("status") != "ok":
            err = sub.get("error", {})
            raise RuntimeError(f"Navidrome API 错误 ({endpoint}): {err.get('message', sub)}")
        return sub

    def ping(self) -> dict[str, Any]:
        return self.call("ping")

    def get_scan_status(self) -> dict[str, Any]:
        return self.call("getScanStatus").get("scanStatus", {})

    def trigger_scan_and_wait(self, timeout: int = 180, poll_interval: float = 3.0) -> dict[str, Any]:
        self.call("startScan")
        deadline = time.monotonic() + timeout
        while True:
            status = self.get_scan_status()
            if not status.get("scanning", False):
                return status
            if time.monotonic() >= deadline:
                return status
            time.sleep(poll_interval)

    def load_library(self, max_full_load: int = 50000) -> list[NavidromeSong] | None:
        status = self.get_scan_status()
        total_count = int(status.get("count", 0))
        if total_count > max_full_load:
            return None
        songs: list[NavidromeSong] = []
        offset = 0
        page_size = 500
        while True:
            res = self.call(
                "search3",
                {"query": "", "songCount": page_size, "songOffset": offset, "artistCount": 0, "albumCount": 0},
            )
            batch = res.get("searchResult3", {}).get("song", [])
            if not batch:
                break
            for item in batch:
                songs.append(
                    NavidromeSong(
                        id=item["id"],
                        title=item.get("title", ""),
                        artist=item.get("artist", ""),
                        album=item.get("album", ""),
                        duration=int(item.get("duration") or 0),
                        suffix=str(item.get("suffix", "")).lower(),
                        path=item.get("path", ""),
                    )
                )
            if len(batch) < page_size:
                break
            offset += page_size
        return songs

    def search_songs_remote(self, query: str, count: int = 25) -> list[NavidromeSong]:
        res = self.call("search3", {"query": query, "songCount": count, "artistCount": 0, "albumCount": 0})
        return [
            NavidromeSong(
                id=item["id"],
                title=item.get("title", ""),
                artist=item.get("artist", ""),
                album=item.get("album", ""),
                duration=int(item.get("duration") or 0),
                suffix=str(item.get("suffix", "")).lower(),
                path=item.get("path", ""),
            )
            for item in res.get("searchResult3", {}).get("song", [])
        ]

    def get_playlists(self) -> list[dict[str, Any]]:
        res = self.call("getPlaylists")
        return res.get("playlists", {}).get("playlist", [])

    def get_playlist_entries(self, playlist_id: str) -> list[dict[str, Any]]:
        res = self.call("getPlaylist", {"id": playlist_id})
        return res.get("playlist", {}).get("entry", [])

    def sync_playlist(self, name: str, song_ids: list[str], mode: str = "append") -> dict[str, Any]:
        existing = next((p for p in self.get_playlists() if p.get("name") == name), None)

        if existing and mode == "replace":
            self.call("deletePlaylist", {"id": existing["id"]})
            existing = None

        if existing is None:
            first_batch = song_ids[:BATCH_SIZE]
            created = self.call("createPlaylist", {"name": name, "songId": first_batch} if first_batch else {"name": name})
            playlist_id = created.get("playlist", {}).get("id")
            if not playlist_id:
                created_pl = next((p for p in self.get_playlists() if p.get("name") == name), None)
                if not created_pl:
                    raise RuntimeError(f"创建歌单 '{name}' 后未找到歌单 ID")
                playlist_id = created_pl["id"]

            for idx in range(BATCH_SIZE, len(song_ids), BATCH_SIZE):
                self.call("updatePlaylist", {"playlistId": playlist_id, "songIdToAdd": song_ids[idx : idx + BATCH_SIZE]})
            return {
                "playlist_id": playlist_id,
                "playlist_name": name,
                "action": "created",
                "added_count": len(song_ids),
                "already_in_playlist": 0,
                "total_in_playlist": len(song_ids),
            }

        playlist_id = existing["id"]
        current_entries = self.get_playlist_entries(playlist_id)
        existing_ids = {e["id"] for e in current_entries}
        to_add: list[str] = []
        seen_new: set[str] = set()
        for sid in song_ids:
            if sid not in existing_ids and sid not in seen_new:
                seen_new.add(sid)
                to_add.append(sid)

        for idx in range(0, len(to_add), BATCH_SIZE):
            self.call("updatePlaylist", {"playlistId": playlist_id, "songIdToAdd": to_add[idx : idx + BATCH_SIZE]})

        return {
            "playlist_id": playlist_id,
            "playlist_name": name,
            "action": "updated",
            "added_count": len(to_add),
            "already_in_playlist": len(existing_ids),
            "total_in_playlist": len(existing_ids) + len(to_add),
        }


class TrackMatcher:
    """Match external playlist tracks against Navidrome songs."""

    def __init__(self, library: list[NavidromeSong] | None, client: NavidromeClient | None = None) -> None:
        self.library = library
        self.client = client
        self._by_compact_title: dict[str, list[NavidromeSong]] = {}
        self._by_base_compact_title: dict[str, list[NavidromeSong]] = {}
        if library is not None:
            for song in library:
                ck = compact_key(song.title)
                bk = compact_key(strip_brackets(song.title))
                if ck:
                    self._by_compact_title.setdefault(ck, []).append(song)
                if bk:
                    self._by_base_compact_title.setdefault(bk, []).append(song)

    def _score_candidate(self, target: PlaylistTrack, cand: NavidromeSong) -> float:
        t_full = compact_key(target.name)
        c_full = compact_key(cand.title)
        t_base = compact_key(strip_brackets(target.name))
        c_base = compact_key(strip_brackets(cand.title))
        if not t_base or not c_base:
            return -1.0

        title_score = 0.0
        if t_full == c_full:
            title_score = 100.0
        elif t_base == c_base:
            title_score = 88.0
        elif len(t_base) >= 2 and (t_base in c_base or c_base in t_base):
            # Guard against short-word false positives unless artist also strongly matches
            ratio = min(len(t_base), len(c_base)) / max(len(t_base), len(c_base))
            if ratio >= 0.45:
                title_score = 62.0 + 18.0 * ratio
            else:
                return -1.0
        else:
            return -1.0

        t_artists = split_artists(target.artist)
        c_artists = split_artists(cand.artist)
        artist_score = 0.0
        if t_artists and c_artists:
            if t_artists & c_artists:
                artist_score = 50.0
            elif any(ta in ca or ca in ta for ta in t_artists for ca in c_artists if len(ta) >= 2 and len(ca) >= 2):
                artist_score = 38.0
            else:
                return -1.0
        elif not t_artists and not c_artists:
            artist_score = 20.0
        else:
            return -1.0

        # Penalize live/remix/instrumental mismatches when original title isn't a variant
        variant_penalty = 0.0
        if contains_variant_keyword(cand.title) and not contains_variant_keyword(target.name):
            variant_penalty = -18.0

        duration_bonus = 0.0
        if target.duration > 0 and cand.duration > 0:
            diff = abs(target.duration - cand.duration)
            if diff <= 3:
                duration_bonus = 8.0
            elif diff <= 10:
                duration_bonus = 4.0
            elif diff > 45 and title_score < 95:
                duration_bonus = -10.0

        quality_bonus = 3.0 if cand.suffix in _LOSSLESS_SUFFIXES else 0.0
        return title_score + artist_score + variant_penalty + duration_bonus + quality_bonus

    def match(self, track: PlaylistTrack) -> NavidromeSong | None:
        candidates: list[NavidromeSong] = []
        if self.library is not None:
            t_full = compact_key(track.name)
            t_base = compact_key(strip_brackets(track.name))
            seen_ids: set[str] = set()
            for bucket in (self._by_compact_title.get(t_full, []), self._by_base_compact_title.get(t_base, [])):
                for s in bucket:
                    if s.id not in seen_ids:
                        seen_ids.add(s.id)
                        candidates.append(s)
            if not candidates and t_base:
                for song in self.library:
                    c_base = compact_key(strip_brackets(song.title))
                    if c_base and (t_base in c_base or c_base in t_base):
                        if song.id not in seen_ids:
                            seen_ids.add(song.id)
                            candidates.append(song)
        elif self.client is not None:
            q_base = to_simplified(strip_brackets(track.name)).strip() or track.name
            candidates = self.client.search_songs_remote(q_base, count=25)

        best_song: NavidromeSong | None = None
        best_score = 0.0
        for cand in candidates:
            score = self._score_candidate(track, cand)
            if score > best_score:
                best_score = score
                best_song = cand

        # Minimum threshold: strong title + valid artist match
        return best_song if best_score >= 90.0 else None


def resolve_config(args: argparse.Namespace) -> dict[str, Any]:
    config: dict[str, Any] = {
        "music_dl_url": "",
        "navidrome_url": "",
        "navidrome_user": "",
        "navidrome_password": "",
        "music_dir": "",
        "embed": True,
        "auto_switch": True,
        "duplicate_policy": "append",
    }
    candidates = []
    if getattr(args, "config", None):
        candidates.append(Path(args.config).expanduser())
    else:
        candidates.extend([Path.cwd() / "config.json", DEFAULT_CONFIG_PATH])

    for path in candidates:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            config.update({k: v for k, v in loaded.items() if v is not None})
            break

    env_map = {
        "MUSIC_DL_URL": "music_dl_url",
        "NAVIDROME_URL": "navidrome_url",
        "NAVIDROME_USER": "navidrome_user",
        "NAVIDROME_PASSWORD": "navidrome_password",
    }
    for env_key, cfg_key in env_map.items():
        if os.environ.get(env_key):
            config[cfg_key] = os.environ[env_key]

    for arg_key in ("music_dl_url", "navidrome_url", "navidrome_user", "navidrome_password"):
        val = getattr(args, arg_key, None)
        if val:
            config[arg_key] = val

    return config


def require_config_fields(config: dict[str, Any], fields: list[str]) -> None:
    missing = [f for f in fields if not str(config.get(f, "")).strip()]
    if missing:
        raise RuntimeError(
            f"缺少配置项: {', '.join(missing)}。请先运行 `sync_playlist.py init ...` 或配置 {DEFAULT_CONFIG_PATH}"
        )


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config).expanduser() if args.config else DEFAULT_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "music_dl_url": args.music_dl_url.rstrip("/"),
        "navidrome_url": args.navidrome_url.rstrip("/"),
        "navidrome_user": args.navidrome_user,
        "navidrome_password": args.navidrome_password,
        "music_dir": args.music_dir or "",
        "embed": not args.no_embed,
        "auto_switch": not args.no_auto_switch,
        "duplicate_policy": args.mode,
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(target, 0o600)
    print(f"已保存配置到 {target} (权限 600)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    require_config_fields(cfg, ["music_dl_url", "navidrome_url", "navidrome_user", "navidrome_password"])
    mdl = MusicDLClient(cfg["music_dl_url"])
    nd = NavidromeClient(cfg["navidrome_url"], cfg["navidrome_user"], cfg["navidrome_password"])

    health = mdl.healthz()
    queue = mdl.get_queue(page=1)
    nd.ping()
    scan = nd.get_scan_status()
    playlists = nd.get_playlists()

    report = {
        "go_music_dl": {
            "url": cfg["music_dl_url"],
            "health": health,
            "queue_counts": queue.get("counts", {}),
        },
        "navidrome": {
            "url": cfg["navidrome_url"],
            "scanning": scan.get("scanning", False),
            "song_count": scan.get("count", 0),
            "playlist_count": len(playlists),
            "playlists": [{"id": p["id"], "name": p["name"], "songCount": p.get("songCount", 0)} for p in playlists],
        },
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        qc = report["go_music_dl"]["queue_counts"]
        print(f"go-music-dl: OK ({cfg['music_dl_url']})")
        print(f"  下载队列: waiting={qc.get('waiting', 0)}, downloading={qc.get('downloading', 0)}, success={qc.get('success', 0)}, failed={qc.get('failed', 0)}")
        print(f"Navidrome:   OK ({cfg['navidrome_url']})")
        print(f"  曲库歌曲数: {scan.get('count', 0)}, 现有歌单数: {len(playlists)}")
    return 0


def cmd_parse(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    require_config_fields(cfg, ["music_dl_url"])
    url = extract_url(args.input)
    mdl = MusicDLClient(cfg["music_dl_url"])
    playlist = mdl.parse_playlist(url)

    if args.json:
        print(json.dumps(asdict(playlist), ensure_ascii=False, indent=2))
    else:
        print(f"歌单名称: {playlist.title}")
        print(f"来源平台: {playlist.source} (ID: {playlist.external_id or 'N/A'})")
        print(f"歌曲数量: {len(playlist.tracks)}")
        for i, t in enumerate(playlist.tracks, 1):
            print(f"  {i:3d}. {t.name} - {t.artist}")
    return 0


def wait_for_download_queue(mdl: MusicDLClient, timeout: int, poll_interval: float = 5.0) -> tuple[bool, dict[str, int]]:
    deadline = time.monotonic() + timeout
    while True:
        q = mdl.get_queue(page=1)
        counts = q.get("counts", {})
        active = int(counts.get("waiting", 0)) + int(counts.get("downloading", 0))
        if active == 0:
            return True, counts
        if time.monotonic() >= deadline:
            return False, counts
        time.sleep(poll_interval)


def resolve_missing_tracks(
    mdl: MusicDLClient,
    tracks: list[PlaylistTrack],
    workers: int = 4,
) -> tuple[list[PlaylistTrack], list[dict[str, Any]], list[dict[str, Any]]]:
    """Inspect missing tracks and switch invalid/preview-only ones to another source."""
    if not tracks:
        return [], [], []

    def _inspect_and_switch(index: int, track: PlaylistTrack) -> tuple[int, PlaylistTrack | None, dict[str, Any] | None, dict[str, Any] | None]:
        info = mdl.inspect_song(track)
        if info.get("valid") is True and not info.get("preview_only"):
            return index, track, None, None

        reason = "preview_only" if info.get("preview_only") else str(info.get("status") or "invalid")
        replacement = mdl.switch_source(track)
        if replacement is not None:
            switch_info = {
                "name": track.name,
                "artist": track.artist,
                "from_source": track.source,
                "to_source": replacement.source,
                "new_id": replacement.id,
                "new_name": replacement.name,
                "new_artist": replacement.artist,
                "reason": reason,
            }
            return index, replacement, switch_info, None

        unavailable_info = {
            "name": track.name,
            "artist": track.artist,
            "source": track.source,
            "reason": reason,
        }
        return index, None, None, unavailable_info

    results: list[tuple[int, PlaylistTrack | None, dict[str, Any] | None, dict[str, Any] | None]] = []
    max_workers = max(1, min(workers, len(tracks)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_inspect_and_switch, i, t) for i, t in enumerate(tracks)]
        for fut in concurrent.futures.as_completed(futures):
            results.append(fut.result())

    results.sort(key=lambda r: r[0])
    downloadable: list[PlaylistTrack] = []
    switched: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    for _, resolved_track, sw, unavail in results:
        if resolved_track is not None:
            downloadable.append(resolved_track)
        if sw is not None:
            switched.append(sw)
        if unavail is not None:
            unavailable.append(unavail)
    return downloadable, switched, unavailable


def clean_lrc_text(raw: str, lrc_mode: str = "standard") -> tuple[str, bool]:
    """Clean inline [mm:ss.xx] karaoke timestamps from LRC text."""
    text = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return raw, False

    changed = False
    out_lines: list[str] = []
    for raw_line in text.split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            out_lines.append("")
            continue
        if _LRC_META_LINE_RE.match(stripped):
            out_lines.append(stripped)
            continue

        lead = _LRC_LEADING_TIMING_RE.match(stripped)
        if not lead:
            out_lines.append(stripped)
            continue

        rest = stripped[lead.end() :]
        if _LRC_TIMING_TOKEN_RE.search(rest):
            changed = True
            if lrc_mode == "enhanced":
                cleaned_rest = _LRC_TIMING_TOKEN_RE.sub(
                    lambda m: f"<{m.group(0)[1:-1]}>",
                    rest,
                ).strip()
            else:
                cleaned_rest = _LRC_TIMING_TOKEN_RE.sub("", rest).strip()
            out_lines.append(f"{lead.group(0)}{cleaned_rest}")
        else:
            out_lines.append(stripped)

    if not changed:
        return raw, False
    return "\n".join(out_lines), True


def _is_lyric_tag_key(key: str) -> bool:
    low = key.strip().lower()
    return low in {"lyrics", "unsyncedlyrics"} or low.startswith("lyrics-")


def probe_audio_info(path: Path) -> tuple[dict[str, str], int]:
    """Return matching embedded lyric tags and total stream count via ffprobe."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {proc.stderr.strip() or proc.returncode}")
    data = json.loads(proc.stdout or "{}")
    lyric_tags: dict[str, str] = {}
    for src_tags in [data.get("format", {}).get("tags", {})] + [s.get("tags", {}) for s in data.get("streams", [])]:
        if not isinstance(src_tags, dict):
            continue
        for k, v in src_tags.items():
            if _is_lyric_tag_key(k) and isinstance(v, str) and k not in lyric_tags:
                lyric_tags[k] = v
    stream_count = len(data.get("streams", []))
    return lyric_tags, stream_count


def clean_audio_file(path: Path, lrc_mode: str = "standard", dry_run: bool = False) -> dict[str, Any]:
    lyric_tags, orig_streams = probe_audio_info(path)
    updated: dict[str, str] = {}
    for key, val in lyric_tags.items():
        cleaned, changed = clean_lrc_text(val, lrc_mode=lrc_mode)
        if changed:
            updated[key] = cleaned

    if not updated:
        return {"path": str(path), "status": "already_clean"}
    if dry_run:
        return {"path": str(path), "status": "would_clean", "tags": list(updated.keys())}

    tmp_path = path.with_name(f".nps_tmp_{uuid.uuid4().hex[:12]}{path.suffix}")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "0", "-map_metadata", "0", "-c", "copy"]
    if path.suffix.lower() == ".mp3":
        cmd.extend(["-id3v2_version", "3"])
    for key, val in updated.items():
        cmd.extend(["-metadata", f"{key}={val}"])
    cmd.append(str(tmp_path))

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg 写入失败: {proc.stderr.strip() or proc.returncode}")
        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise RuntimeError("ffmpeg 输出文件为空")
        _, new_streams = probe_audio_info(tmp_path)
        if orig_streams > 0 and new_streams < orig_streams:
            raise RuntimeError(f"流数量异常 ({new_streams} < {orig_streams})，已中止替换")
        os.replace(tmp_path, path)
        return {"path": str(path), "status": "cleaned", "tags": list(updated.keys())}
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def clean_lrc_file(path: Path, lrc_mode: str = "standard", dry_run: bool = False) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    encoding = "utf-8"
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        encoding = "gb18030"
        raw_text = raw_bytes.decode("gb18030", errors="replace")

    cleaned, changed = clean_lrc_text(raw_text, lrc_mode=lrc_mode)
    if not changed:
        return {"path": str(path), "status": "already_clean"}
    if dry_run:
        return {"path": str(path), "status": "would_clean", "tags": ["lrc_file"]}

    tmp_path = path.with_name(f".nps_tmp_{uuid.uuid4().hex[:12]}{path.suffix}")
    try:
        tmp_path.write_text(cleaned + ("\n" if not cleaned.endswith("\n") else ""), encoding=encoding)
        os.replace(tmp_path, path)
        return {"path": str(path), "status": "cleaned", "tags": ["lrc_file"]}
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def clean_lyrics_target(
    target: Path,
    lrc_mode: str = "standard",
    workers: int = 4,
    dry_run: bool = False,
    changed_since: int | None = None,
) -> dict[str, Any]:
    if not target.exists():
        raise RuntimeError(f"路径不存在: {target}")
    if changed_since is not None and changed_since < 0:
        raise RuntimeError("changed_since 不能为负数")

    audio_files: list[Path] = []
    lrc_files: list[Path] = []
    error_items: list[dict[str, str]] = []

    def add_supported_file(path: Path, modified_at: float) -> None:
        ext = path.suffix.lower()
        if changed_since is not None and modified_at < changed_since:
            return
        if ext == ".lrc":
            lrc_files.append(path)
        elif ext in _AUDIO_EXTENSIONS:
            audio_files.append(path)

    if target.is_file():
        ext = target.suffix.lower()
        if ext != ".lrc" and ext not in _AUDIO_EXTENSIONS:
            raise RuntimeError(f"不支持的文件类型: {target.suffix}")
        add_supported_file(target, target.stat().st_mtime)
    else:
        dir_stack: list[Path] = [target]
        while dir_stack:
            cur_dir = dir_stack.pop()
            try:
                with os.scandir(cur_dir) as it:
                    entries = sorted(it, key=lambda e: e.name)
            except OSError as exc:
                error_items.append({"path": str(cur_dir), "error": str(exc)})
                continue
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    is_file = entry.is_file(follow_symlinks=False)
                    modified_at = entry.stat(follow_symlinks=False).st_mtime if is_file else 0
                except OSError as exc:
                    error_items.append({"path": entry.path, "error": str(exc)})
                    continue
                if is_dir:
                    dir_stack.append(Path(entry.path))
                elif is_file:
                    add_supported_file(Path(entry.path), modified_at)

    if changed_since is not None:
        known_lrc = set(lrc_files)
        for audio_path in audio_files:
            sidecar = audio_path.with_suffix(".lrc")
            if sidecar not in known_lrc and sidecar.is_file():
                lrc_files.append(sidecar)
                known_lrc.add(sidecar)

    if audio_files and (not shutil.which("ffmpeg") or not shutil.which("ffprobe")):
        raise RuntimeError("清洗音频内嵌歌词需要本机安装 ffmpeg 与 ffprobe。")

    tasks: list[tuple[str, Path]] = [("audio", p) for p in audio_files] + [("lrc", p) for p in lrc_files]
    cleaned_items: list[dict[str, Any]] = []
    would_clean_items: list[dict[str, Any]] = []
    already_clean = 0

    def _run_one(kind: str, path: Path) -> dict[str, Any]:
        try:
            if kind == "audio":
                return clean_audio_file(path, lrc_mode=lrc_mode, dry_run=dry_run)
            return clean_lrc_file(path, lrc_mode=lrc_mode, dry_run=dry_run)
        except Exception as exc:
            return {"path": str(path), "status": "error", "error": str(exc)}

    if tasks:
        max_workers = max(1, min(workers, len(tasks)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for res in pool.map(lambda item: _run_one(*item), tasks):
                st = res.get("status")
                if st == "cleaned":
                    cleaned_items.append(res)
                elif st == "would_clean":
                    would_clean_items.append(res)
                elif st == "already_clean":
                    already_clean += 1
                else:
                    error_items.append({"path": res.get("path", ""), "error": res.get("error", "unknown error")})

    return {
        "target": str(target),
        "lrc_mode": lrc_mode,
        "dry_run": dry_run,
        "selection": "full" if changed_since is None else "changed_since",
        "changed_since": changed_since,
        "scanned": len(tasks),
        "audio_files": len(audio_files),
        "lrc_files": len(lrc_files),
        "cleaned": len(cleaned_items),
        "would_clean": len(would_clean_items),
        "already_clean": already_clean,
        "errors": len(error_items),
        "sample_cleaned": (cleaned_items or would_clean_items)[:20],
        "error_details": error_items[:20],
    }


def cmd_clean_lyrics(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    raw_target = args.target or cfg.get("music_dir", "")
    if not str(raw_target).strip():
        raise RuntimeError("请指定要清洗的文件或曲库目录路径，或在配置中设置 music_dir。")

    target = Path(raw_target).expanduser()
    report = clean_lyrics_target(
        target,
        lrc_mode=args.lrc_mode,
        workers=args.workers,
        dry_run=args.dry_run,
        changed_since=args.changed_since,
    )

    scanned_navidrome = False
    if args.scan and not args.dry_run and report["cleaned"] > 0:
        require_config_fields(cfg, ["navidrome_url", "navidrome_user", "navidrome_password"])
        nd = NavidromeClient(cfg["navidrome_url"], cfg["navidrome_user"], cfg["navidrome_password"])
        nd.trigger_scan_and_wait()
        scanned_navidrome = True
    report["navidrome_scanned"] = scanned_navidrome

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"歌词清洗完成 ({report['target']}, 模式: {report['lrc_mode']})")
        print(f"  扫描文件: {report['scanned']} (音频 {report['audio_files']}, LRC {report['lrc_files']})")
        if args.dry_run:
            print(f"  待清洗:   {report['would_clean']}, 已规范: {report['already_clean']}, 错误: {report['errors']}")
        else:
            print(f"  已清洗:   {report['cleaned']}, 已规范: {report['already_clean']}, 错误: {report['errors']}")
        if scanned_navidrome:
            print("  Navidrome: 已触发并完成扫库刷新")
        if report["error_details"]:
            for err in report["error_details"][:5]:
                print(f"  错误详情: {err['path']} -> {err['error']}")
    return 0 if report["errors"] == 0 else 1


def cmd_retry_failed(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    require_config_fields(cfg, ["music_dl_url"])
    mdl = MusicDLClient(cfg["music_dl_url"])

    matcher: TrackMatcher | None = None
    if not args.skip_navidrome_check:
        require_config_fields(cfg, ["navidrome_url", "navidrome_user", "navidrome_password"])
        nd = NavidromeClient(cfg["navidrome_url"], cfg["navidrome_user"], cfg["navidrome_password"])
        library = nd.load_library()
        matcher = TrackMatcher(library, nd)

    failed_tasks = mdl.list_queue_by_status("failed")
    if not failed_tasks:
        empty_report = {
            "total_failed_tasks": 0,
            "unique_failed_songs": 0,
            "already_in_navidrome": 0,
            "switched_count": 0,
            "enqueued_to_music_dl": {"added": 0, "existing": 0},
            "removed_old_failed": 0,
            "still_failed_count": 0,
            "switched_tracks": [],
            "still_failed_tracks": [],
        }
        if args.json:
            print(json.dumps(empty_report, ensure_ascii=False, indent=2))
        else:
            print("go-music-dl 当前没有下载失败的任务。")
        return 0

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for item in failed_tasks:
        name = str(item.get("Name") or "").strip()
        artist = str(item.get("Artist") or "").strip()
        source = str(item.get("Source") or "").strip()
        error_msg = str(item.get("Error") or "").strip()
        tid = item.get("ID")
        key = (compact_key(name) or name.lower(), compact_key(artist) or artist.lower())
        entry = grouped.get(key)
        if entry is None:
            grouped[key] = {
                "track": PlaylistTrack(id="", source=source, name=name, artist=artist),
                "task_ids": [tid] if isinstance(tid, int) else [],
                "error": error_msg,
            }
        else:
            if isinstance(tid, int) and tid not in entry["task_ids"]:
                entry["task_ids"].append(tid)

    already_in_navidrome: list[dict[str, Any]] = []
    to_switch: list[dict[str, Any]] = []
    cleanup_task_ids: list[int] = []

    for entry in grouped.values():
        track: PlaylistTrack = entry["track"]
        if matcher is not None and matcher.match(track) is not None:
            already_in_navidrome.append({"name": track.name, "artist": track.artist, "source": track.source})
            cleanup_task_ids.extend(entry["task_ids"])
        else:
            to_switch.append(entry)

    def _switch_and_verify(idx: int, entry: dict[str, Any]) -> tuple[int, dict[str, Any], PlaylistTrack | None, str]:
        track: PlaylistTrack = entry["track"]
        replacement = mdl.switch_source(track)
        if replacement is None:
            return idx, entry, None, "no_alternative_source"
        if not args.no_verify:
            info = mdl.inspect_song(replacement)
            if not (info.get("valid") is True and not info.get("preview_only")):
                reason = "preview_only" if info.get("preview_only") else str(info.get("status") or "inspect_failed")
                return idx, entry, None, reason
        return idx, entry, replacement, ""

    switched_replacements: list[PlaylistTrack] = []
    switched_tracks: list[dict[str, Any]] = []
    still_failed_tracks: list[dict[str, Any]] = []

    if to_switch:
        switch_results: list[tuple[int, dict[str, Any], PlaylistTrack | None, str]] = []
        max_workers = max(1, min(args.workers, len(to_switch)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_switch_and_verify, i, entry) for i, entry in enumerate(to_switch)]
            for fut in concurrent.futures.as_completed(futures):
                switch_results.append(fut.result())
        switch_results.sort(key=lambda r: r[0])

        for _, entry, replacement, reason in switch_results:
            track = entry["track"]
            if replacement is not None:
                switched_replacements.append(replacement)
                switched_tracks.append(
                    {
                        "name": track.name,
                        "artist": track.artist,
                        "from_source": track.source,
                        "to_source": replacement.source,
                        "new_id": replacement.id,
                        "new_name": replacement.name,
                        "new_artist": replacement.artist,
                    }
                )
                cleanup_task_ids.extend(entry["task_ids"])
            else:
                still_failed_tracks.append(
                    {
                        "name": track.name,
                        "artist": track.artist,
                        "source": track.source,
                        "error": entry["error"],
                        "reason": reason,
                    }
                )

    embed = cfg.get("embed", True) and not args.no_embed
    enqueue_result = {"added": 0, "existing": 0}
    removed_old_failed = 0

    if not args.dry_run:
        if switched_replacements:
            enqueue_result = mdl.enqueue_songs(switched_replacements, embed=embed)
        if not args.keep_failed and cleanup_task_ids:
            for tid in cleanup_task_ids:
                if mdl.remove_queue_task(tid):
                    removed_old_failed += 1

    report = {
        "dry_run": args.dry_run,
        "total_failed_tasks": len(failed_tasks),
        "unique_failed_songs": len(grouped),
        "already_in_navidrome": len(already_in_navidrome),
        "switched_count": len(switched_tracks),
        "enqueued_to_music_dl": enqueue_result,
        "removed_old_failed": removed_old_failed,
        "still_failed_count": len(still_failed_tracks),
        "switched_tracks": switched_tracks,
        "still_failed_tracks": still_failed_tracks,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"失败队列处理完成 (共 {len(failed_tasks)} 条失败记录，去重后 {len(grouped)} 首):")
        print(f"  Navidrome 已有跳过: {len(already_in_navidrome)} 首")
        print(f"  换源成功:           {len(switched_tracks)} 首")
        for sw in switched_tracks[:10]:
            print(f"    - {sw['name']} - {sw['artist']}: {sw['from_source']} -> {sw['to_source']}")
        if not args.dry_run:
            print(f"  重新推入下载队列:   added={enqueue_result['added']}, existing={enqueue_result['existing']}")
            print(f"  清理旧失败记录:     {removed_old_failed} 条")
        print(f"  仍无可用替代源:     {len(still_failed_tracks)} 首")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    require_config_fields(cfg, ["music_dl_url", "navidrome_url", "navidrome_user", "navidrome_password"])

    url = extract_url(args.input)
    mdl = MusicDLClient(cfg["music_dl_url"])
    nd = NavidromeClient(cfg["navidrome_url"], cfg["navidrome_user"], cfg["navidrome_password"])

    playlist = mdl.parse_playlist(url)
    target_name = (args.name or playlist.title).strip()
    mode = args.mode or cfg.get("duplicate_policy", "append")
    embed = cfg.get("embed", True) and not args.no_embed
    auto_switch = cfg.get("auto_switch", True) and not args.no_auto_switch

    # Layer 1: Pre-match against existing Navidrome library
    library = nd.load_library()
    matcher = TrackMatcher(library, nd)
    matched_map: dict[int, NavidromeSong] = {}
    missing_indices: list[int] = []

    for idx, track in enumerate(playlist.tracks):
        found = matcher.match(track)
        if found is not None:
            matched_map[idx] = found
        else:
            missing_indices.append(idx)

    missing_tracks = [playlist.tracks[i] for i in missing_indices]

    downloadable_tracks = missing_tracks
    switched_tracks: list[dict[str, Any]] = []
    unavailable_tracks: list[dict[str, Any]] = []
    if missing_tracks and not args.no_download and auto_switch:
        downloadable_tracks, switched_tracks, unavailable_tracks = resolve_missing_tracks(
            mdl, missing_tracks, workers=args.switch_workers
        )

    enqueue_result = {"added": 0, "existing": 0}
    wait_skipped_due_to_backlog = False
    backlog_count = 0
    queue_completed = False
    scanned = False

    if not args.dry_run:
        # Layer 2: Enqueue only downloadable missing tracks to go-music-dl
        if downloadable_tracks and not args.no_download:
            pre_queue = mdl.get_queue(page=1).get("counts", {})
            backlog_count = int(pre_queue.get("waiting", 0)) + int(pre_queue.get("downloading", 0))
            enqueue_result = mdl.enqueue_songs(downloadable_tracks, embed=embed)

            if not args.no_wait:
                if backlog_count > args.max_backlog and not args.force_wait:
                    wait_skipped_due_to_backlog = True
                else:
                    queue_completed, _ = wait_for_download_queue(mdl, timeout=args.wait_timeout)
                    if args.clean_lyrics and str(cfg.get("music_dir", "")).strip():
                        clean_lyrics_target(Path(cfg["music_dir"]).expanduser(), workers=args.switch_workers)
                    if not args.no_scan:
                        nd.trigger_scan_and_wait()
                        scanned = True
                        library = nd.load_library()
                        matcher = TrackMatcher(library, nd)
                        still_missing: list[int] = []
                        for idx in missing_indices:
                            found = matcher.match(playlist.tracks[idx])
                            if found is not None:
                                matched_map[idx] = found
                            else:
                                still_missing.append(idx)
                        missing_indices = still_missing
        elif not args.no_scan:
            # Even with --no-download, scanning ensures recently finished downloads are indexed
            nd.trigger_scan_and_wait()
            scanned = True
            library = nd.load_library()
            matcher = TrackMatcher(library, nd)
            still_missing = []
            for idx in missing_indices:
                found = matcher.match(playlist.tracks[idx])
                if found is not None:
                    matched_map[idx] = found
                else:
                    still_missing.append(idx)
            missing_indices = still_missing

    ordered_song_ids: list[str] = []
    seen_song_ids: set[str] = set()
    for idx in range(len(playlist.tracks)):
        song = matched_map.get(idx)
        if song and song.id not in seen_song_ids:
            seen_song_ids.add(song.id)
            ordered_song_ids.append(song.id)

    playlist_sync_result: dict[str, Any]
    if args.dry_run:
        playlist_sync_result = {
            "playlist_name": target_name,
            "action": "dry_run",
            "would_add_count": len(ordered_song_ids),
        }
    else:
        playlist_sync_result = nd.sync_playlist(target_name, ordered_song_ids, mode=mode)

    unmatched_tracks = [
        {"name": playlist.tracks[i].name, "artist": playlist.tracks[i].artist}
        for i in missing_indices
    ]

    summary = {
        "playlist_title": playlist.title,
        "target_playlist_name": target_name,
        "source": playlist.source,
        "external_id": playlist.external_id,
        "total_tracks": len(playlist.tracks),
        "matched_in_navidrome": len(matched_map),
        "unique_navidrome_songs": len(ordered_song_ids),
        "missing_before_download": len(missing_tracks),
        "auto_switch_enabled": auto_switch and not args.no_download,
        "switched_count": len(switched_tracks),
        "switched_tracks": switched_tracks,
        "unavailable_count": len(unavailable_tracks),
        "unavailable_tracks": unavailable_tracks,
        "enqueued_to_music_dl": enqueue_result,
        "wait_skipped_due_to_backlog": wait_skipped_due_to_backlog,
        "existing_queue_backlog": backlog_count,
        "queue_completed": queue_completed,
        "navidrome_scanned": scanned,
        "playlist_sync": playlist_sync_result,
        "unmatched_count": len(unmatched_tracks),
        "unmatched_tracks": unmatched_tracks,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"歌单: {target_name} (来源: {playlist.source}, 共 {len(playlist.tracks)} 首)")
        print(f"  Navidrome 已匹配: {len(matched_map)} 首")
        if switched_tracks:
            print(f"  自动换源成功:     {len(switched_tracks)} 首")
            for sw in switched_tracks[:10]:
                print(f"    - {sw['name']} - {sw['artist']}: {sw['from_source']} -> {sw['to_source']} ({sw['reason']})")
        if unavailable_tracks:
            print(f"  全平台暂无完整源: {len(unavailable_tracks)} 首（已跳过推送）")
        print(f"  缺失推送下载:     added={enqueue_result['added']}, existing_in_queue={enqueue_result['existing']}")
        if wait_skipped_due_to_backlog:
            print(f"  提示: go-music-dl 当前队列已有 {backlog_count} 首积压，未阻塞等待；已先将现存曲库匹配歌曲同步进歌单，下载完成后可带 --no-download 重跑追加。")
        print(f"  歌单写入结果:     {playlist_sync_result}")
        if unmatched_tracks:
            preview = ", ".join(f"{t['name']} - {t['artist']}" for t in unmatched_tracks[:10])
            more = f" 等共 {len(unmatched_tracks)} 首" if len(unmatched_tracks) > 10 else ""
            print(f"  暂未入库/未匹配:  {preview}{more}")
    return 0


def add_common_args(target: argparse.ArgumentParser, require_creds: bool = False) -> None:
    target.add_argument("--config", help="配置文件路径 (默认 ~/.config/navidrome-playlist-sync/config.json)")
    target.add_argument("--music-dl-url", required=require_creds, help="go-music-dl 服务地址 (例如 http://192.168.1.100:8078/music)")
    target.add_argument("--navidrome-url", required=require_creds, help="Navidrome 服务地址 (例如 http://192.168.1.100:4533)")
    target.add_argument("--navidrome-user", required=require_creds, help="Navidrome 用户名")
    target.add_argument("--navidrome-password", required=require_creds, help="Navidrome 密码")
    target.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sync_playlist.py",
        description="Parse playlist via go-music-dl, download missing tracks with 3-layer dedup, and sync to Navidrome.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="写入本地配置文件 (chmod 600)")
    add_common_args(p_init, require_creds=True)
    p_init.add_argument("--music-dir", default="", help="本地/挂载曲库目录路径（供 clean-lyrics 默认使用）")
    p_init.add_argument("--no-embed", action="store_true", help="下载时不内嵌封面/歌词")
    p_init.add_argument("--no-auto-switch", action="store_true", help="默认关闭缺失歌曲自动检测与跨平台换源")
    p_init.add_argument("--mode", choices=["append", "replace"], default="append", help="同名歌单默认策略")
    p_init.set_defaults(func=cmd_init)

    p_status = sub.add_parser("status", help="检查 go-music-dl 与 Navidrome 状态")
    add_common_args(p_status)
    p_status.set_defaults(func=cmd_status)

    p_parse = sub.add_parser("parse", help="仅解析歌单链接或分享文本")
    add_common_args(p_parse)
    p_parse.add_argument("input", help="歌单 URL 或完整分享文本")
    p_parse.set_defaults(func=cmd_parse)

    p_clean = sub.add_parser("clean-lyrics", help="无损清洗音频内嵌歌词及 .lrc 中多余的逐字时间戳")
    add_common_args(p_clean)
    p_clean.add_argument("target", nargs="?", help="目标音频文件、.lrc 文件或曲库目录（默认取配置的 music_dir）")
    p_clean.add_argument("--lrc-mode", choices=["standard", "enhanced"], default="standard", help="standard 去掉行内时间戳（默认）；enhanced 转为 <mm:ss.xx>")
    p_clean.add_argument("--since", dest="changed_since", type=int, default=None, metavar="UNIX_SECONDS", help="仅检查修改时间不早于此 Unix 秒时间戳的文件；不传则全量检查")
    p_clean.add_argument("--workers", type=int, default=4, help="并发处理线程数（默认 4）")
    p_clean.add_argument("--scan", action="store_true", help="清洗完成后自动触发 Navidrome 扫库刷新缓存")
    p_clean.add_argument("--dry-run", action="store_true", help="仅检测统计待清洗文件，不修改任何文件")
    p_clean.set_defaults(func=cmd_clean_lyrics)

    p_retry = sub.add_parser("retry-failed", help="将下载队列中失败的任务自动换源并重新入队")
    add_common_args(p_retry)
    p_retry.add_argument("--workers", type=int, default=4, help="并发换源/检测线程数（默认 4）")
    p_retry.add_argument("--no-embed", action="store_true", help="重新入队时不内嵌封面/歌词")
    p_retry.add_argument("--no-verify", action="store_true", help="跳过对新源的 /inspect 可用性校验")
    p_retry.add_argument("--keep-failed", action="store_true", help="换源成功后保留队列中原来的失败记录")
    p_retry.add_argument("--skip-navidrome-check", action="store_true", help="跳过检查 Navidrome 曲库是否已存在")
    p_retry.add_argument("--dry-run", action="store_true", help="仅预演换源结果，不入队也不清理旧记录")
    p_retry.set_defaults(func=cmd_retry_failed)

    p_sync = sub.add_parser("sync", help="解析歌单、去重下载并同步至 Navidrome 歌单")
    add_common_args(p_sync)
    p_sync.add_argument("input", help="歌单 URL 或完整分享文本")
    p_sync.add_argument("--name", help="自定义 Navidrome 歌单名称（默认使用原歌单名）")
    p_sync.add_argument("--mode", choices=["append", "replace"], help="同名歌单策略（默认读取配置 append）")
    p_sync.add_argument("--no-download", action="store_true", help="跳过推送下载，仅用现有曲库匹配并同步歌单")
    p_sync.add_argument("--no-scan", action="store_true", help="不触发 Navidrome 扫库")
    p_sync.add_argument("--no-wait", action="store_true", help="推送下载后不等待队列完成，立即同步现存曲库")
    p_sync.add_argument("--force-wait", action="store_true", help="即使已有大量队列积压也强制等待")
    p_sync.add_argument("--max-backlog", type=int, default=200, help="跳过阻塞等待的队列积压阈值（默认 200）")
    p_sync.add_argument("--wait-timeout", type=int, default=600, help="等待下载队列完成的最大秒数（默认 600）")
    p_sync.add_argument("--no-embed", action="store_true", help="推送下载时不内嵌封面/歌词")
    p_sync.add_argument("--no-auto-switch", action="store_true", help="关闭下载前的音源检测与自动换源")
    p_sync.add_argument("--switch-workers", type=int, default=4, help="并发检测/换源线程数（默认 4）")
    p_sync.add_argument("--clean-lyrics", action="store_true", help="下载完成后先清洗配置的 music_dir 中异常逐字歌词再扫库")
    p_sync.add_argument("--dry-run", action="store_true", help="仅预演匹配结果，不下载也不修改歌单")
    p_sync.set_defaults(func=cmd_sync)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        else:
            print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
