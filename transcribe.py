#!/usr/bin/env python3
"""
YouTube to Transcript — powered by OpenAI Whisper
Usage:
    python transcribe.py <youtube_url> [options]
"""

import os
import sys
import argparse
import tempfile
import math
from pathlib import Path
from dotenv import load_dotenv
from tqdm import tqdm

load_dotenv()

# ---------------------------------------------------------------------------
# Lazy imports so missing packages give a clear message
# ---------------------------------------------------------------------------

def _require(pkg, install_name=None):
    import importlib
    try:
        return importlib.import_module(pkg)
    except ImportError:
        name = install_name or pkg
        print(f"[ERROR] Missing package '{name}'. Run: pip install {name}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WHISPER_MAX_BYTES = 24 * 1024 * 1024   # 24 MB — safe margin under API 25 MB limit
CHUNK_MINUTES = 10                       # Split audio into 10-minute chunks
SUPPORTED_FORMATS = ["txt", "srt", "vtt", "json"]

# Map CLI format names → Whisper API format names
FORMAT_API_MAP = {
    "txt":  "text",
    "srt":  "srt",
    "vtt":  "vtt",
    "json": "verbose_json",
}


# ---------------------------------------------------------------------------
# Step 1: Download audio from YouTube
# ---------------------------------------------------------------------------

def download_audio(url: str, output_dir: str) -> str:
    """Download best audio from YouTube; returns path to the downloaded file."""
    yt_dlp = _require("yt_dlp", "yt-dlp")

    output_template = os.path.join(output_dir, "audio.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "64",   # 64 kbps — good balance: quality vs. file size
        }],
        "quiet": True,
        "no_warnings": True,
    }

    print(f"[1/3] Downloading audio from: {url}")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        title = info.get("title", "video")
        duration_sec = info.get("duration", 0)

    audio_path = os.path.join(output_dir, "audio.mp3")
    if not os.path.exists(audio_path):
        raise FileNotFoundError("Audio download failed — file not found.")

    size_mb = os.path.getsize(audio_path) / (1024 * 1024)
    duration_min = duration_sec / 60 if duration_sec else "?"
    print(f"    Title   : {title}")
    print(f"    Duration: {duration_min:.1f} min" if isinstance(duration_min, float) else f"    Duration: {duration_min} min")
    print(f"    Size    : {size_mb:.1f} MB")
    return audio_path, title


# ---------------------------------------------------------------------------
# Step 2: Split audio into chunks if needed
# ---------------------------------------------------------------------------

def split_audio(audio_path: str, output_dir: str) -> list[str]:
    """Split audio into chunks that fit within Whisper's 25 MB limit."""
    pydub = _require("pydub")
    AudioSegment = pydub.AudioSegment

    file_size = os.path.getsize(audio_path)
    if file_size <= WHISPER_MAX_BYTES:
        return [audio_path]

    print(f"[2/3] File is {file_size / 1024 / 1024:.1f} MB — splitting into {CHUNK_MINUTES}-min chunks ...")
    audio = AudioSegment.from_mp3(audio_path)

    chunk_ms = CHUNK_MINUTES * 60 * 1000
    total_chunks = math.ceil(len(audio) / chunk_ms)
    chunk_paths = []

    for i in tqdm(range(total_chunks), desc="    Splitting", unit="chunk"):
        start = i * chunk_ms
        end = min((i + 1) * chunk_ms, len(audio))
        chunk = audio[start:end]
        chunk_path = os.path.join(output_dir, f"chunk_{i:03d}.mp3")
        chunk.export(chunk_path, format="mp3", bitrate="64k")
        chunk_paths.append(chunk_path)

    return chunk_paths


# ---------------------------------------------------------------------------
# Step 3: Transcribe via OpenAI Whisper API
# ---------------------------------------------------------------------------

def transcribe_chunks(
    chunk_paths: list[str],
    api_key: str,
    language: str | None,
    response_format: str,
) -> list:
    """Send each chunk to Whisper and collect results."""
    import openai

    client = openai.OpenAI(api_key=api_key)
    results = []
    total = len(chunk_paths)

    label = "[2/3]" if total == 1 else "[3/3]"
    print(f"{label} Transcribing {total} chunk(s) with Whisper ...")

    for i, path in enumerate(tqdm(chunk_paths, desc="    Transcribing", unit="chunk")):
        kwargs = {
            "model": "whisper-1",
            "response_format": FORMAT_API_MAP.get(response_format, response_format),
        }
        if language:
            kwargs["language"] = language

        with open(path, "rb") as f:
            response = client.audio.transcriptions.create(file=f, **kwargs)

        # response is a string for txt/srt/vtt, an object for json
        results.append(response)

    return results


# ---------------------------------------------------------------------------
# Step 4: Merge and save output
# ---------------------------------------------------------------------------

def merge_and_save(
    results: list,
    output_path: str,
    response_format: str,
    chunk_minutes: int,
) -> None:
    """Merge chunk transcripts and write to output file."""

    if response_format == "json":
        import json
        # Each result is a Transcription object; combine all segments
        merged_segments = []
        offset_sec = 0.0
        for i, res in enumerate(results):
            data = res if isinstance(res, dict) else res.model_dump()
            for seg in data.get("segments", []):
                seg = dict(seg)
                seg["start"] += offset_sec
                seg["end"] += offset_sec
                merged_segments.append(seg)
            # Advance offset by chunk length (last segment end or chunk_minutes)
            if data.get("segments"):
                offset_sec = merged_segments[-1]["end"]
            else:
                offset_sec += chunk_minutes * 60
        merged = {"text": " ".join(r.text if hasattr(r, "text") else r["text"] for r in results),
                  "segments": merged_segments}
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)

    elif response_format == "srt":
        # Re-number SRT blocks and offset timestamps
        import re
        combined_lines = []
        block_counter = 1
        offset_sec = 0.0

        def offset_ts(ts: str, offset: float) -> str:
            """Add offset (seconds) to an SRT timestamp string."""
            h, m, rest = ts.split(":")
            s, ms = rest.split(",")
            total = int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000 + offset
            h2 = int(total // 3600)
            m2 = int((total % 3600) // 60)
            s2 = int(total % 60)
            ms2 = int(round((total - int(total)) * 1000))
            return f"{h2:02d}:{m2:02d}:{s2:02d},{ms2:03d}"

        time_pattern = re.compile(
            r"(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})"
        )
        last_end_sec = 0.0

        for chunk_text in results:
            text = chunk_text if isinstance(chunk_text, str) else chunk_text.text
            blocks = text.strip().split("\n\n")
            for block in blocks:
                if not block.strip():
                    continue
                lines = block.strip().splitlines()
                new_lines = [str(block_counter)]
                block_last_end = 0.0
                for line in lines[1:]:  # skip original block number
                    m = time_pattern.match(line)
                    if m:
                        new_start = offset_ts(m.group(1), offset_sec)
                        new_end = offset_ts(m.group(2), offset_sec)
                        # Track end time for next chunk offset
                        h, mi, rest = m.group(2).split(":")
                        s, ms = rest.split(",")
                        block_last_end = int(h)*3600 + int(mi)*60 + int(s) + int(ms)/1000
                        new_lines.append(f"{new_start} --> {new_end}")
                    else:
                        new_lines.append(line)
                combined_lines.append("\n".join(new_lines))
                block_counter += 1
                last_end_sec = max(last_end_sec, block_last_end + offset_sec)
            offset_sec = last_end_sec

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(combined_lines))

    else:
        # txt, vtt, tsv — simple concatenation
        parts = []
        for res in results:
            parts.append(res if isinstance(res, str) else res.text)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(parts))

    size_kb = os.path.getsize(output_path) / 1024
    print(f"\n[Done] Transcript saved → {output_path}  ({size_kb:.1f} KB)")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Transcribe a YouTube video using OpenAI Whisper.",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument(
        "-o", "--output",
        help="Output file path (default: <video_title>.<format>)",
    )
    parser.add_argument(
        "-f", "--format",
        choices=SUPPORTED_FORMATS,
        default="txt",
        help="Output format (default: txt)\n"
             "  txt  — plain text\n"
             "  srt  — subtitles with timestamps\n"
             "  vtt  — WebVTT subtitles\n"
             "  json — full JSON with segments\n"
             "  tsv  — tab-separated with timestamps",
    )
    parser.add_argument(
        "-l", "--language",
        help="Audio language code, e.g. zh, en, ja (auto-detect if omitted)",
    )
    parser.add_argument(
        "-k", "--api-key",
        help="OpenAI API key (or set OPENAI_API_KEY env var / .env file)",
    )
    args = parser.parse_args()

    # Resolve API key
    api_key = args.api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("[ERROR] OpenAI API key required. Use -k <key> or set OPENAI_API_KEY in .env")
        sys.exit(1)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # 1. Download
        audio_path, title = download_audio(args.url, tmp_dir)

        # 2. Split if needed
        chunk_paths = split_audio(audio_path, tmp_dir)

        # 3. Transcribe
        results = transcribe_chunks(chunk_paths, api_key, args.language, args.format)

    # 4. Save
    if args.output:
        output_path = args.output
    else:
        safe_title = "".join(c if c.isalnum() or c in " -_()" else "_" for c in title).strip()
        filename = f"{safe_title}.{args.format}"
        # If running inside Docker (/output exists), default output there
        output_dir = "/output" if os.path.isdir("/output") else "."
        output_path = os.path.join(output_dir, filename)

    merge_and_save(results, output_path, args.format, CHUNK_MINUTES)


if __name__ == "__main__":
    main()
