"""Verify or restore a published research snapshot without models or network calls."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import tarfile


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


class PartsReader(io.RawIOBase):
    def __init__(self, paths):
        super().__init__()
        self.paths = iter(paths)
        self.stream = None

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            if self.stream is None:
                path = next(self.paths, None)
                if path is None:
                    return 0
                self.stream = path.open('rb')
            count = self.stream.readinto(buffer)
            if count:
                return count
            self.stream.close()
            self.stream = None

    def close(self):
        if self.stream is not None:
            self.stream.close()
        super().close()


def safe_path(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name
            or not path.parts or path.parts[0] != 'data'):
        raise ValueError('Unsafe snapshot path: ' + name)
    return path


def verify(release, destination=None):
    release = release.resolve()
    manifest = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
    inventory = release / 'files.jsonl'
    if sha256(inventory) != manifest['inventory_sha256']:
        raise ValueError('Inventory checksum mismatch')
    entries = {}
    for line in inventory.read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        safe_path(row['path'])
        if row['path'] in entries:
            raise ValueError('Duplicate inventory path')
        entries[row['path']] = row
    paths = []
    for row in manifest['parts']:
        if Path(row['path']).name != row['path'] or '\\' in row['path']:
            raise ValueError('Unsafe archive part path')
        path = release / row['path']
        if path.stat().st_size != row['bytes'] or sha256(path) != row['sha256']:
            raise ValueError('Archive part checksum mismatch: ' + row['path'])
        paths.append(path)
    if destination is not None:
        destination = destination.resolve()
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            raise ValueError('Restore destination must be an empty directory; existing data is never overwritten')
        destination.mkdir(parents=True, exist_ok=True)
    seen = set()
    total = 0
    with io.BufferedReader(PartsReader(paths)) as joined:
        with tarfile.open(fileobj=joined, mode='r|gz') as archive:
            for member in archive:
                name = member.name
                rel = safe_path(name)
                if not member.isfile() or name not in entries or name in seen:
                    raise ValueError('Unexpected or duplicate archive member: ' + name)
                expected = entries[name]
                if member.size != expected['bytes']:
                    raise ValueError('Archive member size mismatch: ' + name)
                h = hashlib.sha256()
                source = archive.extractfile(member)
                output = None
                try:
                    if destination is not None:
                        target = destination.joinpath(*rel.parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        output = target.open('xb')
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        h.update(block)
                        if output is not None:
                            output.write(block)
                finally:
                    source.close()
                    if output is not None:
                        output.close()
                if h.hexdigest() != expected['sha256']:
                    raise ValueError('Archive member checksum mismatch: ' + name)
                seen.add(name)
                total += member.size
    if seen != set(entries) or len(seen) != manifest['file_count'] or total != manifest['total_bytes']:
        raise ValueError('Snapshot inventory is incomplete')
    return {'status': 'verified', 'files': len(seen), 'bytes': total,
            'restored_to': str(destination) if destination is not None else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path,
                        default=Path(__file__).resolve().parents[1] / 'research-data/vanh0-v001')
    parser.add_argument('--destination', type=Path,
                        help='Optional empty destination directory; omit to verify without restoring')
    args = parser.parse_args()
    print(json.dumps(verify(args.release, args.destination), ensure_ascii=False))


if __name__ == '__main__':
    main()
