"""Package hashes for a locally built RustDesk compatibility executable."""

import argparse
import hashlib
import json
from pathlib import Path

import engine_artifact


def write_manifest(executable: Path, output: Path) -> Path:
    """Write a manifest file with SHA-256 hashes for the executable and sciter.dll.

    Args:
        executable: Path to the native executable (must resolve to an existing file).
        output: Path where the manifest JSON will be written.

    Returns:
        The resolved output path.

    Raises:
        ValueError: If a path or PE file does not match the bundle requirements.
    """
    # Resolve executable strictly
    executable = executable.resolve(strict=True)

    # Require output.parent.resolve(strict=True) to equal executable.parent
    output_parent = output.parent.resolve(strict=True)
    if output_parent != executable.parent:
        raise ValueError('Output must be in the same directory as the executable')
    if not engine_artifact.FILENAME.fullmatch(executable.name) or '..' in executable.name:
        raise ValueError('Invalid executable filename')

    # Require the sibling sciter.dll to resolve inside the same directory
    sciter_path = (executable.parent / 'sciter.dll').resolve(strict=True)
    if sciter_path.parent != executable.parent or not sciter_path.is_file():
        raise ValueError('sciter.dll must exist beside the executable')

    # Calculate SHA-256 for both files
    with executable.open('rb') as stream:
        sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()

    with sciter_path.open('rb') as stream:
        sciter_sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()

    # Validate both before output by calling provided engine_artifact._verified_pe
    directory = executable.parent
    engine_artifact._verified_pe(directory, executable.name, sha256)
    engine_artifact._verified_pe(directory, 'sciter.dll', sciter_sha256)

    # Output keys: executable, sha256, sciter_sha256
    manifest = {
        'executable': executable.name,
        'sha256': sha256,
        'sciter_sha256': sciter_sha256,
        'ui_assets': engine_artifact.ui_hashes(directory),
    }

    # Use output.open('x', ...) to reject overwrites; json.dump with indent=2 and trailing newline
    with output.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, indent=2)
        f.write('\n')

    return output.resolve(strict=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        print(write_manifest(args.executable, args.output))
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
