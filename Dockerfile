FROM python:3.12-slim

# Install FFmpeg (required by yt-dlp and pydub)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY transcribe.py .

# Output directory (mount a host volume here to retrieve transcripts)
RUN mkdir /output

ENTRYPOINT ["python", "transcribe.py"]
