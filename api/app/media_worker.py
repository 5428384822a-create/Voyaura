"""Standalone durable media worker."""
from app.durable_worker import run


def main():
    return run("media")


if __name__ == "__main__":
    raise SystemExit(main())
