# YoutubeVideo2Clip

下載 YouTube 影片 (或使用本機影片), 一邊播放一邊標記精華片段, 幫片段加上不同顏色的標籤,
最後一鍵剪成一支精華影片, 並附上 YouTube 章節與字幕。適合整理球賽, 比賽, 直播的精華。

---

## 直接下載使用 (Windows, 免安裝)

1. 到 [Releases](../../releases) 下載最新的 `YoutubeVideo2Clip-vX.Y.Z-windows-x64.zip`
2. 解壓縮到任意資料夾 (整個資料夾要放在一起)
3. 雙擊 `YoutubeVideo2Clip.exe`

程式已內建 FFmpeg, yt-dlp 與 deno, 不需要另外安裝任何東西。

> 第一次開啟時 Windows SmartScreen 可能會顯示「Windows 已保護您的電腦」,
> 按「其他資訊」→「仍要執行」即可 (因為程式沒有數位簽章)。

---

## 操作步驟

| 步驟 | 說明 |
| --- | --- |
| **① 影片來源** | 貼上 YouTube 網址按「下載」, 或按「選擇本機影片…」。下載過的影片會重複使用, 不會再下載一次 |
| **② 輸出資料夾** | 選擇一個資料夾, 標記檔與剪好的影片都會存在這裡 |
| **③ 播放與標記** | 播放影片, 按 **Clip 開始** 記下開始時間 (例如 `16:55~`), 再按 **Clip 結束** 完成片段 (`16:55~17:40`)。在右邊幫片段選標籤 (例如「我方隊伍進攻」) 並填寫說明 |
| **④ 剪輯** | 選擇順序: **照時間順序** (預設) 或 **照標籤順序** (依標籤清單由上到下, 例如先標籤 1 再標籤 3 再標籤 2, 用「上移 / 下移」調整), 按「開始剪輯」 |

- 標記會**自動存檔** (`<影片名稱>.clips.json`), 下次選同一部影片與同一個輸出資料夾會自動載入
- 標籤可以新增, 改名 (雙擊), 改顏色, 刪除; 新的片段會套用目前選取的標籤
- 片段的開始 / 結束時間可以在表格中雙擊修改, 或選取後按「開始 = 目前時間」微調
- 時間軸上會用標籤顏色顯示所有片段, 點一下可以跳轉
- 可匯入舊版 `clips.txt` 清單 (每個「隊名 + 防守 / 進攻」會變成一個標籤)

### 快捷鍵

| 按鍵 | 功能 |
| --- | --- |
| `空白鍵` | 播放 / 暫停 |
| `←` / `→` | 倒退 / 快轉 5 秒 (`Shift` 1 秒, `Ctrl` 30 秒) |
| `,` / `.` | 逐格倒退 / 前進 |
| `I` | Clip 開始 |
| `O` | Clip 結束 |
| `1` ~ `9` | 把選取的片段設成第 N 個標籤 (沒選片段時: 切換新片段要用的標籤) |
| `0` | 取消選取片段的標籤 |
| `Delete` | 刪除選取的片段 |

### 輸出檔案

| 檔案 | 內容 |
| --- | --- |
| `<名稱>.mp4` | 精華影片 (每段開頭與結尾 0.3 秒淡入淡出, 可調整) |
| `<名稱>_chapters.txt` | YouTube 章節, 貼到影片說明欄即可 (YouTube 規定每個章節至少 10 秒) |
| `<名稱>.srt` | 字幕, 每段開頭 4 秒顯示說明文字 (也可以勾選「在畫面上顯示說明文字」直接燒進影片) |
| `<影片名稱>.clips.json` / `.clips.txt` | 標記檔 (自動存檔) / 方便閱讀的片段清單 |

> 有 NVIDIA 顯卡會自動用 NVENC 加速編碼, 沒有則用 CPU。

---

## 從原始碼執行 (開發者)

需要先安裝 [uv](https://docs.astral.sh/uv/):

```powershell
winget install astral-sh.uv
git clone https://github.com/YiLongSun/YoutubeVideo2Clip.git
cd YoutubeVideo2Clip
```

- **雙擊** `YTV2C.bat` 開啟介面 (第一次會自動建立環境, 約需數分鐘)
- 想要桌面捷徑: 對 `create_shortcut.ps1` 按右鍵 → **用 PowerShell 執行**
- YouTube 下載失敗時: 雙擊 `update_ytdlp.bat` 更新下載元件

FFmpeg 由 `imageio-ffmpeg` 套件提供, deno 由 `deno` 套件提供, 都會被 `uv sync` 自動安裝。

### 專案結構

```
YTV2C.bat            啟動圖形介面
ytv2c_gui.py         圖形介面 (PySide6)
ytv2c/
  config.py          常數與預設值
  tools.py           找 FFmpeg / deno, 設定檔位置
  youtube.py         下載 YouTube 影片 (yt-dlp)
  project.py         片段 / 標籤資料結構, 存檔與剪輯順序
  render.py          用 FFmpeg 剪輯, 串接, 輸出章節與字幕
build_exe.py / .bat  打包成 exe
update_ytdlp.bat     更新 yt-dlp
```

### 打包成 exe

雙擊 `build_exe.bat`, 完成後在 `dist/` 會有:

- `dist/YoutubeVideo2Clip/YoutubeVideo2Clip.exe` (整個資料夾一起才能執行)
- `dist/YoutubeVideo2Clip-vX.Y.Z-windows-x64.zip` (上傳到 GitHub Releases 給別人下載)

### 發佈新版本

方法 1 (自動): 修改 `ytv2c/__init__.py` 與 `pyproject.toml` 的版本號, 推送標籤:

```powershell
git tag v0.1.0
git push origin v0.1.0
```

GitHub Actions 會在 Windows 上打包, 並把 zip 附加到同名的 Release。

方法 2 (手動): 本機執行 `build_exe.bat`, 到 GitHub 的 Releases → Draft a new release, 上傳 `dist/` 裡的 zip。

---

## 常見問題

**下載失敗, 出現 `Sign in to confirm you're not a bot`?**

短時間下載太多部會被 YouTube 暫時限制。可以等一段時間再試, 或在「Cookies」選擇已登入 YouTube 的瀏覽器
(建議用小帳號, 並先完全關閉該瀏覽器)。

**下載一直失敗, 說找不到格式?**

YouTube 常常改版, 需要新版的 yt-dlp。exe 版請下載最新的 Release; 原始碼版請執行 `update_ytdlp.bat`。

**影片無法播放?**

建議使用 mp4 (H.264) 影片。從 YouTube 下載的影片預設就是這個格式。
