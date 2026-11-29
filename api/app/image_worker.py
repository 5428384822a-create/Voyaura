"""Standalone durable image worker."""
from app.durable_worker import run


def main():
    return run("image")


if __name__ == "__main__":
    raise SystemExit(main())
