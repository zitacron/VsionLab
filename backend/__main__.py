"""Run Studio locally with python -m backend."""

import argparse

import uvicorn

from backend import __version__


def main():
    parser = argparse.ArgumentParser(description="Start Vsion Lab Studio on loopback.")
    parser.add_argument("--port", type=int, default=8176)
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    uvicorn.run("backend.studio:app", host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
