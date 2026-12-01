"""Verify the four immutable reference images using only Python's standard library."""
from pathlib import Path
import hashlib
import json
import sys


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / 'REFERENCE_MANIFEST.json').read_text(encoding='utf-8'))
    failed = False
    for pair in manifest['pairs']:
        for role in ['input', 'target']:
            entry = pair[role]
            file = root / entry['path']
            if not file.is_file():
                print('FAIL missing:', entry['path'])
                failed = True
                continue
            actual = hashlib.sha256(file.read_bytes()).hexdigest()
            if actual != entry['sha256']:
                print('FAIL hash mismatch:', entry['path'])
                failed = True
            else:
                print('OK', pair['id'], role, entry['path'])
    if failed:
        return 1
    print('All four original reference images verified. This does not measure rendering accuracy.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
