"""Checkout entry point for evaluating labels or the offline rule fixtures."""
from sys import argv

from sitegate.cli import main

if __name__ == '__main__':
    argv.insert(1, 'eval')
    raise SystemExit(main())
