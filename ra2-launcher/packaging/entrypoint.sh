#! /bin/bash
# No arguments: GUI. Any arguments: the CLI (e.g. ./RA2_Launcher.AppImage detect).
"{{ python-executable }}" -s -m ra2_launcher "$@"
