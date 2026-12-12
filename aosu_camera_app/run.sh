#!/bin/bash
set -eu

python3 /app/install_component.py
exec python3 /app/server.py
