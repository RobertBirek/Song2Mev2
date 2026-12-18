"""Stream unmodified WAVs as a ZIP without staging an archive on disk."""
from contextlib import ExitStack
from zipfile import ZipFile

from .audio_validation import frame_count


class ZipBuffer:
    """Non-seekable output makes zipfile emit sizes after each entry."""

    def __init__(self):
        self.data = bytearray()

    def write(self, data):
        self.data.extend(data)
        return len(data)

    def flush(self):
        pass

    def drain(self):
        chunk = bytes(self.data)
        self.data.clear()
        return chunk


def archive_chunks(files, handles):
    buffer = ZipBuffer()
    with handles:
        with ZipFile(buffer, "w") as archive:
            for name, stream in files.items():
                with archive.open(f"{name}.wav", "w") as entry:
                    while chunk := stream.read(256 * 1024):
                        entry.write(chunk)
                        yield buffer.drain()
        yield buffer.drain()


def open_archive(paths):
    # Hold the exact files checked here even if the project is deleted during download.
    with ExitStack() as stack:
        files = {name: stack.enter_context(path.open("rb")) for name, path in paths.items()}
        if len({frame_count(stream) for stream in files.values()}) != 1:
            raise ValueError("Niezsynchronizowane ścieżki.")
        for stream in files.values():
            stream.seek(0)
        return archive_chunks(files, stack.pop_all())
