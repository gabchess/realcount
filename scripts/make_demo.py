"""Run after installing the package: python scripts/make_demo.py [options]."""

import sys

from realcount.cli import app

if __name__ == "__main__":
    app(["demo", *sys.argv[1:]])
