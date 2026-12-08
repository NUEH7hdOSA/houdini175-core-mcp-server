"""Bounded private copies of the outer worker pipes, independent of geometry I/O."""
from hashlib import sha256
from pathlib import Path

from file_security import SecurityError, check_path
from worker_boundary import OBJ_CHECKPOINT, SOP_OBJ_READBACK_FAILED

HEAD = 512 * 1024
TAIL = 32 * 1024
MARKERS = (OBJ_CHECKPOINT.encode('ascii'), SOP_OBJ_READBACK_FAILED.encode('ascii'))


class MarkerLines:
    """Keep only ASCII checkpoint candidates for the existing ordered-sequence validator."""
    def __init__(self):
        self.partial = b''
        self.lines = []

    def feed(self, block):
        # The worker emits ASCII indicators. CR, LF and CRLF all delimit lines.
        parts = block.replace(b'\r', b'\n').split(b'\n')
        for fragment in parts[:-1]:
            self._append(fragment)
            if (self.partial.startswith(MARKERS[0]) or self.partial == MARKERS[1]) and len(self.lines) < 4:
                self.lines.append(self.partial + b'\n')
            self.partial = b''
        self._append(parts[-1])

    def _append(self, fragment):
        # 256 exceeds every valid marker. Keep a prefix so overlong/foreign markers still invalidate a sequence.
        self.partial += fragment[:256-len(self.partial)]

    def text(self):
        tail = self.partial if self.partial.startswith(MARKERS) else b''
        return (b''.join(self.lines) + tail).decode('ascii', 'replace')


class StreamCapture:
    def __init__(self, markers=None):
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0
        self.digest = sha256()
        self.markers = markers

    def drain(self, stream):
        while True:
            block = stream.read(65536)
            if not block:
                return
            self.total += len(block)
            self.digest.update(block)
            if self.markers is not None:
                self.markers.feed(block)
            first = min(len(block), HEAD - len(self.head))
            self.head.extend(block[:first])
            if first != len(block):
                self.tail.extend(block[first:])
                if len(self.tail) > TAIL:
                    del self.tail[:-TAIL]

    @property
    def omitted(self):
        return self.total - len(self.head) - len(self.tail)

    def preview(self):
        gap = b'\n[worker log bytes omitted]\n' if self.omitted else b''
        return bytes(self.head) + gap + bytes(self.tail)

    def describe(self):
        return {'observed_bytes': self.total, 'observed_sha256': self.digest.hexdigest(),
                'omitted_bytes': self.omitted, 'segments': []}

    def segments(self, name):
        if not self.omitted:
            yield name + '.bin', 0, bytes(self.head) + bytes(self.tail)
        else:
            yield name + '-head.bin', 0, self.head
            yield name + '-tail.bin', self.total - len(self.tail), self.tail


class WorkerLogs:
    def __init__(self):
        self.markers = MarkerLines()
        self.streams = [StreamCapture(self.markers), StreamCapture()]

    def save(self, job, pid):
        job = Path(job)
        folder = job / 'worker-io'
        names = ('stdout', 'stderr')
        result = {name: stream.describe() for name, stream in zip(names, self.streams)}
        result.update(scope='outer_worker_pipes', root_pid=pid, job=job.name, saved=False)
        try:
            check_path(str(job), str(job))
            folder.mkdir()
            check_path(str(job), str(folder))
            for name, capture in zip(names, self.streams):
                for filename, offset, data in capture.segments(name):
                    with (folder / filename).open('xb') as out:
                        if out.write(data) != len(data):
                            raise OSError('Incomplete diagnostic log write')
                    result[name]['segments'].append({'file': 'worker-io/' + filename, 'offset': offset,
                                                     'bytes': len(data), 'sha256': sha256(data).hexdigest()})
        except (OSError, SecurityError) as exc:
            result['save_error'] = type(exc).__name__
        else:
            result['saved'] = True
        return result
