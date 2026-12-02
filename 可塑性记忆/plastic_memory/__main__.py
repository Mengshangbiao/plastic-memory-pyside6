"""Support ``python -m plastic_memory`` with the original CLI arguments."""

from plastic_memory.entrypoint import main


if __name__ == "__main__":
    raise SystemExit(main())
