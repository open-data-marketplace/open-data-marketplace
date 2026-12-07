#!/usr/bin/env python3
"""Run isolated Unity Catalog scan simulation batch 1 of 5 (dry run by default)."""

from simulate_unity_catalog import main

# Share the resume, ownership and safety checks across every ordered batch.
if __name__ == "__main__":
    main(1)
