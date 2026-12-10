"""Install Studio into its own virtual environment; never changes global Python."""
from __future__ import annotations

import argparse
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import venv


def main():
    parser = argparse.ArgumentParser(description="Pasang AutoTab Studio")
    parser.add_argument("--light", action="store_true", help="Tanpa Demucs; untuk rekaman gitar yang sudah terpisah")
    parser.add_argument("--dev", action="store_true", help="Pasang alat pengujian")
    args = parser.parse_args()
    if sys.version_info[:2] not in ((3, 11), (3, 12)):
        parser.error("Gunakan Python 3.11 atau 3.12 untuk paket versi ini.")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        parser.error("Pasang FFmpeg dahulu. Ubuntu/Debian: sudo apt install ffmpeg. macOS: brew install ffmpeg.")
    if platform.system() == "Darwin" and platform.machine() == "x86_64" and not args.light:
        parser.error("Paket pemisahan versi ini ditargetkan ke Linux/Apple Silicon. Untuk Mac Intel gunakan --light, atau jalankan versi lengkap di Linux.")
    studio = Path(__file__).resolve().parents[1]
    environment = studio / ".venv"
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    requirements = studio / ("requirements-dev.txt" if args.dev else "requirements.txt")

    def run(*arguments):
        subprocess.run([str(python), "-m", "pip", "--disable-pip-version-check", *arguments], check=True)

    run("install", "-r", str(requirements))
    if not args.light:
        torch_args = ["install", "torch==2.8.0", "torchaudio==2.8.0"]
        if platform.system() == "Linux":
            torch_args.extend(["--index-url", "https://download.pytorch.org/whl/cpu"])
        run(*torch_args)
        run("install", "demucs==4.0.1")
    run("install", "--no-deps", "basic-pitch==0.4.0")
    subprocess.run([str(python), "-c", "import onnxruntime, librosa, basic_pitch; print('Mesin transkripsi tersedia.')"], check=True)
    print("\nPemasangan selesai. Dari direktori repositori, jalankan:")
    print(f"  {python} -m studio")
    print("Buka http://127.0.0.1:8799 di browser perangkat tersebut.")
    print("Data latihan disimpan di direktori pengguna, terpisah dari repositori.")


if __name__ == "__main__":
    main()
