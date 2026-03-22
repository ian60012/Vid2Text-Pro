# YouTube → Transcript (OpenAI Whisper)

將 YouTube 影片轉換成逐字稿，支援 5 分鐘到 2 小時以上的影片。

## 環境需求

- Python 3.10+
- [FFmpeg](https://ffmpeg.org/download.html) — 必須安裝並加入 PATH

## 安裝

```bash
pip install -r requirements.txt
```

## 設定 API Key

方法一：建立 `.env` 檔（推薦）
```bash
cp .env.example .env
# 編輯 .env，填入你的 OpenAI API Key
```

方法二：每次用 `-k` 參數傳入

## 使用方式

```bash
# 基本用法（輸出 txt）
python transcribe.py "https://www.youtube.com/watch?v=xxxxx"

# 指定輸出格式（支援 txt / srt / vtt / json / tsv）
python transcribe.py "https://www.youtube.com/watch?v=xxxxx" -f srt

# 指定語言（加快辨識速度、提升準確度）
python transcribe.py "https://www.youtube.com/watch?v=xxxxx" -l zh

# 指定輸出檔名
python transcribe.py "https://www.youtube.com/watch?v=xxxxx" -o output.txt

# 直接傳入 API Key
python transcribe.py "https://www.youtube.com/watch?v=xxxxx" -k sk-xxxxxx
```

## 輸出格式說明

| 格式 | 說明 |
|------|------|
| `txt` | 純文字逐字稿（預設） |
| `srt` | 含時間戳的字幕檔（可匯入 Premiere、DaVinci 等） |
| `vtt` | WebVTT 字幕（瀏覽器播放用） |
| `json` | 完整 JSON，含每段文字的開始/結束時間 |
| `tsv` | Tab 分隔，含時間資訊 |

## 處理長影片

- Whisper API 單次上傳上限為 25 MB
- 本工具以 64 kbps MP3 下載，自動將超過限制的音訊切成 **10 分鐘一段**分批送出
- 完成後自動合併所有片段的逐字稿

## 費用估算

OpenAI Whisper API 費率：**$0.006 / 分鐘**

| 影片長度 | 預估費用 |
|---------|---------|
| 5 分鐘 | ~$0.03 |
| 30 分鐘 | ~$0.18 |
| 1 小時 | ~$0.36 |
| 2 小時 | ~$0.72 |
