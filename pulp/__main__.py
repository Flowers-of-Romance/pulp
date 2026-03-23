"""Allow running as: python -m pulp"""
import sys
import io

_original_stderr = sys.stderr

def main_quiet():
    from pulp.cli import main
    sys.stderr = io.StringIO()
    try:
        main()
    finally:
        sys.stderr = _original_stderr

if __name__ == "__main__":
    main_quiet()
