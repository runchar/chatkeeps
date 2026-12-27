"""Frozen desktop entry point, including the local stdio server."""

from multiprocessing import freeze_support

from chatkeeps.cli import main

if __name__ == "__main__":
    freeze_support()
    main()
