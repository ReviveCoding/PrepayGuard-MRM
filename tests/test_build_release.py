import io
import os
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts.build_release import extract_sdist, normalize_sdist


class ReproducibleBuildTests(unittest.TestCase):
    @staticmethod
    def _archive(
        path: Path, *, mtime: int, name: str = "package/file.txt", mode: int = 0o644
    ) -> None:
        payload = b"same source bytes\n"
        member = tarfile.TarInfo(name)
        member.size = len(payload)
        member.mtime = mtime
        member.uid = mtime % 100
        member.gid = mtime % 50
        member.mode = mode
        with tarfile.open(path, mode="w:gz") as archive:
            archive.addfile(member, io.BytesIO(payload))

    def test_sdist_normalization_is_byte_reproducible(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.tar.gz"
            second = Path(directory) / "second.tar.gz"
            self._archive(first, mtime=1_700_000_001)
            self._archive(second, mtime=1_700_000_999, mode=0o600)
            normalize_sdist(first, 1_704_067_200)
            normalize_sdist(second, 1_704_067_200)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_sdist_normalization_rejects_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "unsafe.tar.gz"
            self._archive(archive, mtime=1_700_000_001, name="../escape.txt")
            with self.assertRaisesRegex(RuntimeError, "Unsafe path"):
                normalize_sdist(archive, 1_704_067_200)

    def test_sdist_normalization_rejects_duplicate_members(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "duplicate.tar.gz"
            payload = b"same\n"
            with tarfile.open(archive, mode="w:gz") as output:
                for _ in range(2):
                    member = tarfile.TarInfo("package/file.txt")
                    member.size = len(payload)
                    output.addfile(member, io.BytesIO(payload))
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                normalize_sdist(archive, 1_704_067_200)

    def test_normalized_sdist_extracts_to_one_safe_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "package.tar.gz"
            self._archive(archive, mtime=1_700_000_001)
            normalize_sdist(archive, 1_704_067_200)

            with tarfile.open(archive, mode="r:gz") as input_archive:
                archive_mode = input_archive.getmember("package/file.txt").mode & 0o777
            self.assertEqual(archive_mode, 0o644)

            destination = Path(directory) / "extracted"
            root = extract_sdist(archive, destination)
            extracted = root / "file.txt"

            self.assertEqual(root, destination / "package")
            self.assertEqual(
                extracted.read_bytes(),
                b"same source bytes\n",
            )
            self.assertTrue(os.access(extracted, os.W_OK))

            filesystem_mode = stat.S_IMODE(extracted.stat().st_mode)
            if os.name == "posix":
                self.assertEqual(filesystem_mode, 0o644)
            else:
                executable_bits = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
                self.assertEqual(
                    filesystem_mode & executable_bits,
                    0,
                )


if __name__ == "__main__":
    unittest.main()
