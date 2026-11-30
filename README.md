# Navidrome Playlist Sync

一个开箱即用的 **Agent Skill + 零依赖 Python CLI**：把歌单链接（或整段分享文本）丢给它，自动通过 [`go-music-dl`](https://github.com/guohuiyuan/go-music-dl) 解析歌单、跳过曲库已有歌曲并推送下载缺失曲目，再在 **Navidrome** 中创建或增量更新同名歌单。

**全程纯后台 HTTP API 调用，无需一直开着浏览器。**

> An Agent Skill & zero-dependency Python CLI to parse external music playlists via `go-music-dl`, download only missing tracks (with 3-layer deduplication), trigger Navidrome scanning, and create/append matching playlists in Navidrome.

---

## 核心特性

- **无需开浏览器**：直接调用 `go-music-dl` 与 Navidrome（OpenSubsonic）HTTP 接口，NAS / 电脑随时运行。
- **三层去重，不重复下载**：
  1. **Navidrome 曲库预匹配**：支持简繁体归一化、去括号后缀、多歌手拆分、无损优先，曲库里已有的歌直接复用 `songId`，压根不推送下载。
  2. **跨平台自动检测与换源**：对缺失曲目先调用 `/inspect` 检测原平台是否有效或仅限试听；若无版权或仅试听片段，自动通过 `/switch_source` 切换到 QQ / 酷我 / 酷狗等其他可用平台后再推入下载队列。
  3. **`go-music-dl` 持久化去重**：仅推送可下载的缺失歌曲，同时利用 `go-music-dl` 内置的下载去重索引兜底。
  4. **歌单内去重**：多次运行默认采用 `append` 增量追加模式，自动跳过歌单里已存在的歌曲。
- **失败任务换源重试**：支持拉取 `go-music-dl` 下载队列中所有失败任务，自动切换可用平台并校验后重新入队。
- **防阻塞智能队列检测**：当 `go-music-dl` 后台已有大量积压任务时，自动跳过长时间阻塞等待，先把已有歌曲同步进 Navidrome 歌单；等后续下载完再补跑一次即可增量补齐。
- **零第三方依赖**：纯 Python 3.9+ 标准库实现，无须 `pip install`。

---

## 前置要求

1. 已部署 **`go-music-dl`**（Web 模式，建议 `>= 1.1.7`）。
2. 已部署 **`Navidrome`**，且 `go-music-dl` 的下载目录位于 Navidrome 扫描的音乐库路径内。
3. 本机已安装 **Python 3.9+**。

---

## 安装为 Agent Skill

将本仓库克隆到你的 Agent Skills 目录（兼容 Antigravity / Claude Code / Codex）：

```bash
git clone https://github.com/Hsintao/navidrome-playlist-sync.git ~/.agents/skills/navidrome-playlist-sync
```

---

## 配置（凭据仅存本机）

不要把个人密码写进仓库或 Skill 目录。推荐将配置文件保存在 `~/.config/navidrome-playlist-sync/config.json`：

```bash
python3 ~/.agents/skills/navidrome-playlist-sync/scripts/sync_playlist.py init \
  --music-dl-url "http://192.168.1.100:8078/music" \
  --navidrome-url "http://192.168.1.100:4533" \
  --navidrome-user "your-username" \
  --navidrome-password "your-password"
```

也可以参考 [config.example.json](./config.example.json) 手动编写，或通过环境变量 `MUSIC_DL_URL`、`NAVIDROME_URL`、`NAVIDROME_USER`、`NAVIDROME_PASSWORD` 传入。

---

## 命令行用法

```bash
SCRIPT=~/.agents/skills/navidrome-playlist-sync/scripts/sync_playlist.py

# 1. 检查两个服务的连通性与队列/曲库状态（agent 本地访问 API）
python3 "$SCRIPT" status

# 2. 仅解析歌单（支持直接粘贴平台分享文案）
python3 "$SCRIPT" parse "分享歌单: 经典粤语金曲 https://music.163.com/m/playlist?id=..."

# 3. 预演匹配结果（不下载、不改歌单）
python3 "$SCRIPT" sync "https://music.163.com/m/playlist?id=..." --dry-run

# 4. 新增歌曲完整同步：agent 负责 API，Debian 只负责歌词清洗
# 第一步暂不扫库，为远端清洗保留顺序
python3 "$SCRIPT" sync "https://music.163.com/m/playlist?id=..." --switch-workers 6 --no-scan --json
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics "/opt/data/歌曲库2" --workers 4 --json'
# 第三步由 agent 本地调用 Navidrome API 扫库并更新歌单
python3 "$SCRIPT" sync "https://music.163.com/m/playlist?id=..." --no-download --json

# 5. 积压队列的新歌下载完成后，同样先远端清洗，再由 agent 本地扫库补歌单
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics "/opt/data/歌曲库2" --workers 4 --json'
python3 "$SCRIPT" sync "https://music.163.com/m/playlist?id=..." --no-download --json

# 6. 无损清洗音频内嵌歌词与 .lrc 中多余的逐字 [mm:ss.xx] 时间戳
# ffmpeg/ffprobe 只需安装在运行脚本的机器上；Debian 不需要任何服务凭据
python3 "$SCRIPT" clean-lyrics "/path/to/music_or_file" --dry-run
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics "/opt/data/歌曲库2" --dry-run --workers 8 --json'
ssh nas-root 'python3 /opt/scripts/sync_playlist.py clean-lyrics "/opt/data/歌曲库2" --workers 4 --json'
# 清洗后如需扫库，由 agent 在本地通过 Navidrome API 触发

# 7. 将队列中下载失败的任务自动换源、校验可用性并重新入队
python3 "$SCRIPT" retry-failed --dry-run --workers 6
python3 "$SCRIPT" retry-failed --workers 6
```

### 常用参数

| 参数 | 说明 |
| :--- | :--- |
| `--name "歌单名"` | 自定义在 Navidrome 中创建的歌单名 |
| `--mode append \| replace` | `append`（默认）增量追加；`replace` 清空重建 |
| `--no-download` | 不推送新下载，仅扫库并同步现有匹配曲目 |
| `--no-wait` | 推送下载后立即结束等待，先把已有歌曲写入歌单 |
| `--no-scan` | 首次同步暂不扫库，供 agent 先调用 Debian 清洗新增文件 |
| `--no-auto-switch` | 关闭缺失曲目的音源检测与自动跨平台换源 |
| `--clean-lyrics` | 仅在同一主机同时负责 API 与本地文件清洗时使用；NAS 分工模式不使用 |
| `--switch-workers 4` | 并发检测/换源线程数（默认 `4`） |
| `--force-wait` | 即使 `go-music-dl` 队列已有大量积压也强制等待完成 |
| `--max-backlog 200` | 触发跳过阻塞等待的队列积压阈值（默认 `200`） |
| `--dry-run` | 只分析匹配和缺失数量，不做实际修改 |
| `--json` | 输出结构化 JSON（便于 Agent 调用解析） |
