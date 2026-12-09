#!/usr/bin/env python3
"""Codebase dashboard: point it at a folder and get stats and telemetry in the browser.

    python dashboard.py                  start the dashboard (http://127.0.0.1:8765) and open it
    python dashboard.py G:\\some\\repo     same, opening straight on that folder

Standard library only. Uses git when the folder is a repository (file list, activity, churn).
"""
from __future__ import annotations

from codestats.cli import main

if __name__ == "__main__":
    main()
