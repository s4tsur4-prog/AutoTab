"""Read local audio, bounded YouTube sections, and pitch-shifted playback."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".mp4", ".webm", ".aiff", ".aif"}


class SourceError(ValueError):
    pass


def youtube_url(value: str) -> str:
    """Canonicalize an explicit YouTube video ID; reject arbitrary network targets."""
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("https", "http") or parsed.username or parsed.password or parsed.port:
        raise SourceError("Masukkan tautan video YouTube yang valid.")
    host = (parsed.hostname or "").lower()
    video_id = ""
    if host in ("youtu.be", "www.youtu.be"):
        video_id = parsed.path.strip("/")
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        else:
            match = re.fullmatch(r"/(?:shorts|embed|live)/([A-Za-z0-9_-]{11})/?", parsed.path)
            if match:
                video_id = match.group(1)
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise SourceError("Gunakan tautan satu video YouTube, bukan playlist atau alamat situs lain.")
    return "https://www.youtube.com/watch?v=" + video_id


def run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise SourceError("FFmpeg belum tersedia. Jalankan pemasangan sesuai README.") from None
    except subprocess.TimeoutExpired:
        raise SourceError("Pemrosesan audio melewati batas waktu. Coba bagian yang lebih pendek.") from None
    if result.returncode:
        # Do not expose server paths or arbitrary external command output to the client.
        raise SourceError("Audio tidak dapat dibaca atau diproses. Coba WAV, MP3, M4A, atau FLAC yang valid.")
    return result


def prepare_clip(source: Path, output: Path, start: float, duration: float) -> float:
    if not math.isfinite(start) or not math.isfinite(duration) or start < 0 or duration <= 0:
        raise SourceError("Waktu mulai dan durasi tidak valid.")
    info = json.loads(run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
        "format=duration:stream=codec_type", "-of", "json", str(source),
    ], 30).stdout)
    if not any(stream.get("codec_type") == "audio" for stream in info.get("streams", [])):
        raise SourceError("File tersebut tidak mempunyai trek audio.")
    try:
        available = float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        available = start + duration
    if start >= available:
        raise SourceError("Waktu mulai melewati akhir audio.")
    output.parent.mkdir(parents=True, exist_ok=True)
    run([
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-protocol_whitelist", "file,pipe", "-ss", str(start), "-i", str(source),
        "-t", str(duration), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "44100",
        "-c:a", "pcm_s16le", "-threads", "1", str(output),
    ], max(120, int(duration * 2)))
    return min(duration, available - start)


def download_youtube(url: str, folder: Path, start: float, duration: float) -> Path:
    canonical = youtube_url(url)
    args = [
        sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--no-warnings",
        "--socket-timeout", "20", "--retries", "1", "--fragment-retries", "1",
        "--extractor-retries", "1", "--max-filesize", "200M", "--restrict-filenames",
        "--format", "bestaudio/best", "--match-filter", "!is_live & duration <= 3600",
        "--output", str(folder / "youtube.%(ext)s"), "--print", "after_move:filepath",
    ]
    if shutil.which("node"):
        args.extend(["--js-runtimes", "node"])
    if os.environ.get("STUDIO_YTDLP_SYSTEM_CA") == "1":
        # Use the operating system's trusted CA store on managed networks.
        # TLS certificate and hostname validation remain enabled.
        args.extend(["--compat-options", "no-certifi"])
    args.append(canonical)
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=max(180, int(duration * 3)))
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise SourceError("Pengambilan YouTube gagal atau terlalu lama. Coba ulang, atau unggah file lagu utuh lalu pilih bagiannya di aplikasi.") from None
    (folder / "download.log").write_text(result.stdout + "\n" + result.stderr, encoding="utf-8")
    if result.returncode:
        raise SourceError("YouTube belum mengizinkan audio ini diambil dari koneksi ini. Unggah file lagu utuh; aplikasi dapat memotong bagian yang dipilih.")
    candidates = [path for path in folder.glob("youtube.*") if path.suffix.lower() in EXTENSIONS]
    if len(candidates) != 1:
        raise SourceError("Audio YouTube tidak berhasil disiapkan. Unggah file audio untuk melanjutkan.")
    return candidates[0]


def shifted_audio(source: Path, destination: Path, semitones: int) -> Path:
    if not -12 <= semitones <= 12:
        raise SourceError("Transpose audio dibatasi satu oktaf ke atas atau bawah per versi.")
    if semitones == 0:
        return source
    if destination.exists():
        return destination
    destination.parent.mkdir(exist_ok=True, parents=True)
    filters = run(["ffmpeg", "-hide_banner", "-filters"], 15).stdout
    temp = destination.with_name(destination.stem + ".tmp.wav")
    if " rubberband " in filters:
        factor = 2 ** (semitones / 12)
        run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(source),
             "-af", f"rubberband=pitch={factor:.10f}:pitchq=quality:channels=together", "-c:a", "pcm_s16le", "-threads", "1", str(temp)], 240)
    else:
        import librosa
        import soundfile as sf
        samples, sample_rate = sf.read(str(source), always_2d=True)
        shifted = librosa.effects.pitch_shift(samples.T, sr=sample_rate, n_steps=semitones)
        sf.write(str(temp), shifted.T, sample_rate, subtype="PCM_16")
    temp.replace(destination)
    return destination
