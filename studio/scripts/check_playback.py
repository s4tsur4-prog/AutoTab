"""Inspect existing playback files without changing audio or running models.

Run on the server as an operator who can read the application environment file:
  python3 studio/scripts/check_playback.py --project PROJECT_ID
  python3 studio/scripts/check_playback.py --project PROJECT_ID \
      --base-url https://your-studio.example

The optional URL check logs in with a session cookie, then requests small byte
ranges from original/guitar. Credentials, cookies and raw responses are never
printed. No network request is made unless --base-url is supplied. HTTPS is
required for external addresses. Output measurements do not identify a cause
until they have been collected from the affected project's actual files.
"""
from __future__ import annotations

import argparse
from array import array
import http.cookiejar
import json
import math
from pathlib import Path
import re
import shlex
import sys
import urllib.error
import urllib.parse
import urllib.request
import wave


def emit(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), flush=True)


def environment(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and not key.startswith("#"):
            parts = shlex.split(value, comments=True)
            if len(parts) == 1:
                result[key] = parts[0]
    return result


def dbfs(value: float):
    return round(20 * math.log10(value), 2) if value > 0 else "-inf"


def pcm_samples(block: bytes, width: int):
    if width == 1:
        return [value - 128 for value in block]
    if width in (2, 4):
        values = array("h" if width == 2 else "i", block)
        if sys.byteorder != "little":
            values.byteswap()
        return values
    if width == 3:
        return [int.from_bytes(block[i:i + 3], "little", signed=True) for i in range(0, len(block), 3)]
    raise ValueError("Unsupported PCM width")


def measure(name: str, path: Path) -> dict:
    report = {"media": name, "file": str(path), "exists": path.is_file()}
    if not report["exists"]:
        return report
    try:
        with wave.open(str(path), "rb") as handle:
            channels, rate, width = handle.getnchannels(), handle.getframerate(), handle.getsampwidth()
            if channels < 1 or rate < 1:
                raise ValueError("Invalid WAV channel count or sample rate")
            declared_frames = handle.getnframes()
            report.update(format="PCM WAV", compression=handle.getcomptype(), channels=channels,
                          sample_rate=rate, bits=width * 8, duration_seconds=round(declared_frames / rate, 5))
            squares, peaks, sums = [0] * channels, [0] * channels, [0] * channels
            frames_read = 0
            mono_square = mono_peak = cross = 0.0
            while block := handle.readframes(rate):
                values = pcm_samples(block, width)
                parts = [values[channel::channels] for channel in range(channels)]
                frames_read += len(parts[0])
                for channel, samples in enumerate(parts):
                    squares[channel] += sum(value * value for value in samples)
                    sums[channel] += sum(samples)
                    peaks[channel] = max(peaks[channel], max((abs(value) for value in samples), default=0))
                for frame in zip(*parts):
                    mono = sum(frame) / channels
                    mono_square += mono * mono
                    mono_peak = max(mono_peak, abs(mono))
                    if channels == 2:
                        cross += frame[0] * frame[1]
            full_scale = float(2 ** (8 * width - 1))
            divisor = max(1, frames_read)
            rms = math.sqrt(sum(squares) / (divisor * channels)) / full_scale
            report.update(
                complete=frames_read == declared_frames,
                digital_silence=not any(peaks),
                rms_dbfs=dbfs(rms), peak_dbfs=dbfs(max(peaks, default=0) / full_scale),
                channel_rms_dbfs=[dbfs(math.sqrt(value / divisor) / full_scale) for value in squares],
                channel_peak_dbfs=[dbfs(value / full_scale) for value in peaks],
                mono_rms_dbfs=dbfs(math.sqrt(mono_square / divisor) / full_scale),
                mono_peak_dbfs=dbfs(mono_peak / full_scale),
            )
            if channels == 2:
                variances = [max(0.0, squares[i] - sums[i] ** 2 / divisor) for i in range(2)]
                denominator = math.sqrt(variances[0] * variances[1])
                correlation = (cross - sums[0] * sums[1] / divisor) / denominator if denominator else None
                report["left_right_correlation"] = round(max(-1.0, min(1.0, correlation)), 5) if correlation is not None else None
    except (OSError, ValueError, wave.Error, EOFError) as error:
        report["file_error"] = type(error).__name__
    return report


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_http(base: str, token: str, media: list[dict]) -> bool:
    parsed = urllib.parse.urlparse(base)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise ValueError("Use the application hostname root without credentials or a path prefix")
    if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("External checks require HTTPS")
    if not token:
        raise ValueError("Application access token is missing")
    base = base.rstrip("/")
    jar = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                        urllib.request.HTTPCookieProcessor(jar), NoRedirect())
    phase = "session"
    try:
        request = urllib.request.Request(
            base + "/api/session", data=json.dumps({"token": token}).encode(), method="POST",
            headers={"Content-Type": "application/json", "Origin": base},
        )
        with client.open(request, timeout=30) as response:
            response.read(1024)
            cookies = [cookie for cookie in jar if cookie.name == "studio_session"]
            emit({"check": "session", "status": response.status, "cookie_present": bool(cookies),
                  "cookie_secure": all(cookie.secure for cookie in cookies) if cookies else None,
                  "cookie_http_only": all(cookie.has_nonstandard_attr("HttpOnly") for cookie in cookies) if cookies else None})
            if not cookies:
                return False
        success = True
        for item in media:
            if item["name"] not in ("original", "guitar"):
                continue
            phase = "range_" + item["name"]
            url = urllib.parse.urlparse(item["url"])
            if url.scheme or url.netloc or not url.path.startswith("/api/projects/"):
                raise ValueError("Unexpected media URL")
            # Offset zero deliberately avoids rendering or modifying cached audio.
            request = urllib.request.Request(base + url.path + "?semitones=0", headers={"Range": "bytes=0-255"})
            try:
                response = client.open(request, timeout=30)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                prefix = response.read(256)
                result = {"check": "cookie_range", "media": item["name"], "status": response.status,
                          "content_type": response.headers.get("Content-Type"),
                          "content_range": response.headers.get("Content-Range"),
                          "accept_ranges": response.headers.get("Accept-Ranges"),
                          "content_encoding": response.headers.get("Content-Encoding"),
                          "content_disposition": response.headers.get("Content-Disposition"),
                          "riff": prefix[:4] == b"RIFF", "authorization_header_used": False}
                emit(result)
                success &= response.status == 206 and result["riff"]
        return success
    except (urllib.error.URLError, OSError) as error:
        # Do not print request bodies, token values, cookies or response headers.
        emit({"check": phase, "error": type(error).__name__, "status": getattr(error, "code", None)})
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, default=Path("/etc/autotab-studio.env"))
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--base-url", help="Optional cookie/Range check. No network requests when omitted.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}", args.project):
        parser.error("Project ID must be 32 lowercase hexadecimal characters")
    config = environment(args.env_file)
    root = args.data_dir or Path(config.get("STUDIO_DATA_DIR", "/var/lib/autotab-studio"))
    folder = (root / args.project).resolve()
    project = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    offset = int(project.get("transposition", 0))
    emit({"project": args.project, "status": project["status"], "transposition": offset})
    for item in project.get("media", []):
        path = Path(item["path"]).resolve()
        if not path.is_relative_to(folder):
            emit({"media": item["name"], "file_error": "path_outside_project"})
            continue
        emit(measure(item["name"], path))
        if offset:
            emit(measure(item["name"] + " shifted", folder / "cache" / f"{item['name']}_{offset:+d}_hq1.wav"))
    if args.base_url:
        return 0 if check_http(args.base_url, config.get("STUDIO_ACCESS_TOKEN", ""), project.get("media", [])) else 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        emit({"check": "operator_input", "error": type(error).__name__})
        sys.exit(1)
