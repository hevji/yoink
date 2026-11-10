"""Allow running the project with ``python -m yoink``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
