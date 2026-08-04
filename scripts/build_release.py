#!/usr/bin/env python3
"""Build a wheel and a metadata-normalized reproducible source distribution."""

from __future__ import annotations

import gzip
import os
import shutil
import subprocess  # nosec B404
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

DEFAULT_SOURCE_DATE_EPOCH = 1_704_067_200

# Security note: subprocess is limited to fixed argv lists without a shell.


def _safe_member(member: tarfile.TarInfo) -> None:
    path = PurePosixPath(member.name)
    if path.is_absolute() or ".." in path.parts:
        raise RuntimeError(f"Unsafe path in generated source distribution: {member.name!r}")
    if not member.isfile() and not member.isdir():
        raise RuntimeError(f"Unsupported entry in generated source distribution: {member.name!r}")


def normalize_sdist(source: Path, epoch: int) -> None:
    """Normalize tar and gzip metadata while preserving generated file bytes."""

    temporary = source.with_name(f".{source.name}.normalized.tmp")
    try:
        with tempfile.TemporaryDirectory(prefix="prepayguard-sdist-") as directory:
            raw_tar = Path(directory) / "normalized.tar"
            with (
                tarfile.open(source, mode="r:gz") as input_archive,
                tarfile.open(raw_tar, mode="w", format=tarfile.PAX_FORMAT) as output_archive,
            ):
                members = sorted(input_archive.getmembers(), key=lambda item: item.name)
                names = [member.name for member in members]
                if len(names) != len(set(names)):
                    raise RuntimeError("Generated source distribution contains duplicate members")
                for member in members:
                    _safe_member(member)
                    member.uid = 0
                    member.gid = 0
                    member.uname = ""
                    member.gname = ""
                    member.mtime = epoch
                    member.pax_headers = {}
                    if member.isfile():
                        member.mode = 0o644
                        file_object = input_archive.extractfile(member)
                        if file_object is None:
                            raise RuntimeError(f"Cannot read generated sdist member: {member.name}")
                        with file_object:
                            output_archive.addfile(member, file_object)
                    else:
                        member.mode = 0o755
                        output_archive.addfile(member)
            with (
                raw_tar.open("rb") as input_file,
                temporary.open("wb") as output_file,
                gzip.GzipFile(
                    filename="",
                    mode="wb",
                    compresslevel=9,
                    fileobj=output_file,
                    mtime=epoch,
                ) as compressed,
            ):
                shutil.copyfileobj(input_file, compressed)
        os.replace(temporary, source)
    finally:
        temporary.unlink(missing_ok=True)


def extract_sdist(source: Path, destination: Path) -> Path:
    """Safely extract a normalized sdist and return its single project root."""

    with tarfile.open(source, mode="r:gz") as archive:
        members = archive.getmembers()
        names = [member.name for member in members]
        if len(names) != len(set(names)):
            raise RuntimeError("Source distribution contains duplicate members")
        roots: set[str] = set()
        for member in members:
            _safe_member(member)
            path = PurePosixPath(member.name)
            if not path.parts:
                raise RuntimeError("Source distribution contains an empty member name")
            roots.add(path.parts[0])
            target = destination.joinpath(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                target.chmod(0o755)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            file_object = archive.extractfile(member)
            if file_object is None:
                raise RuntimeError(f"Cannot read source distribution member: {member.name}")
            with file_object, target.open("wb") as output:
                shutil.copyfileobj(file_object, output)
            target.chmod(0o644)
    if len(roots) != 1:
        raise RuntimeError("Source distribution must contain exactly one project root")
    root = destination / next(iter(roots))
    if not root.is_dir():
        raise RuntimeError("Source distribution project root must be a directory")
    return root


def main() -> int:
    repository = Path(__file__).resolve().parents[1]
    output = repository / "dist"
    if output.exists() and any(output.iterdir()):
        raise SystemExit("dist must be empty before a reproducible release build")
    output.mkdir(parents=True, exist_ok=True)
    epoch_text = os.environ.get("SOURCE_DATE_EPOCH", str(DEFAULT_SOURCE_DATE_EPOCH))
    try:
        epoch = int(epoch_text)
    except ValueError as exc:
        raise SystemExit("SOURCE_DATE_EPOCH must be an integer") from exc
    if epoch < 315_532_800:
        raise SystemExit("SOURCE_DATE_EPOCH must be at least 1980-01-01 for wheel compatibility")
    environment = os.environ.copy()
    environment["SOURCE_DATE_EPOCH"] = str(epoch)
    # The executable and every argv element are locally constructed.
    subprocess.run(  # nosec B603
        [sys.executable, "-m", "build", "--sdist", "--outdir", str(output)],
        cwd=repository,
        env=environment,
        check=True,
    )
    source_distributions = sorted(output.glob("*.tar.gz"))
    if len(source_distributions) != 1 or list(output.glob("*.whl")):
        raise SystemExit("Source build must create exactly one .tar.gz distribution")
    normalize_sdist(source_distributions[0], epoch)
    with tempfile.TemporaryDirectory(prefix="prepayguard-wheel-source-") as directory:
        build_root = extract_sdist(source_distributions[0], Path(directory))
        subprocess.run(  # nosec B603
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--outdir",
                str(output),
                str(build_root),
            ],
            cwd=repository,
            env=environment,
            check=True,
        )
    wheels = sorted(output.glob("*.whl"))
    if len(wheels) != 1 or len(list(output.iterdir())) != 2:
        raise SystemExit("Build must create exactly one wheel and one .tar.gz source distribution")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
