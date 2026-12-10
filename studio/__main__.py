"""Run with: python -m studio [--host 127.0.0.1] [--port 8799]."""
import argparse
import os


def main():
    parser = argparse.ArgumentParser(description="AutoTab Studio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--data-dir")
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("STUDIO_ACCESS_TOKEN"):
        parser.error("Atur STUDIO_ACCESS_TOKEN sebelum membuka akses dari perangkat lain.")
    if args.data_dir:
        os.environ["STUDIO_DATA_DIR"] = args.data_dir
    for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        os.environ.setdefault(variable, "1")
    import uvicorn
    uvicorn.run("studio.app:app", host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
