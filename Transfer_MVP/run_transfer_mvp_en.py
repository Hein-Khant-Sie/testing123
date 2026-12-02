#!/usr/bin/env python3
"""Start the current English transfer matching questionnaire in the terminal."""
from transfer_matcher.mvp_cli import main


if __name__ == "__main__":
    raise SystemExit(main(default_language="en"))
