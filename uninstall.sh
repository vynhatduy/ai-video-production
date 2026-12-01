#!/bin/sh
# Go cai dat theo .install-manifest.json (v1.7.0).
# Goi: ./uninstall.sh
exec python3 scripts/setup_env.py --uninstall "$@"
