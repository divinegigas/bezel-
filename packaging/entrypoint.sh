#! /bin/bash
# No arguments: GUI. Any arguments: the CLI (e.g. ./Bezel_Builder.AppImage apply --dry-run).
"{{ python-executable }}" -s -m bezel_builder "$@"
