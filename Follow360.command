#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo 'Run Setup.command first.'
  exit 1
fi
exec .venv/bin/python -m follow360.mac
