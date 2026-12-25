"""The stages an assembly job goes through, written by the worker as it reaches them and read by the parent.

The worker appends one JSON line per stage to STAGES.jsonl in its job folder. After the job the parent turns the lines
into {"stage", "seconds"} entries for the reply, or names the last stage reached when the job failed or timed out.
While the job runs, a client that sent a progress token gets one notifications/progress message per new stage.

A stage name is only accepted when it is listed in STAGES, so nothing else from the file reaches a reply.
Python 2.7 (worker) and 3 (parent), no Houdini imports.
"""
import json
import os
import threading
import time
from contextlib import contextmanager

FILE = 'STAGES.jsonl'
MAX_BYTES = 65536
POLL_SECONDS = .25
STAGES = (
    ('input_check', 'copying the inputs and checking their hashes, weights and bones'),
    ('assembly', 'building the parts, bones and variants, measuring them and saving the HIP'),
    ('reopen', 'reopening the saved HIP and comparing every part with the saved scene'),
    ('export', 'writing the export files and reading them back'),
    ('report', 'writing the worker report'),
    ('final_check', 'comparing the finished files with the report, outside Houdini'),
)
MEANING = dict(STAGES)


def mark(folder, stage, clock=time.time):
    """A stage begins now."""
    if stage not in MEANING:
        raise ValueError('unknown stage')
    with open(os.path.join(folder, FILE), 'a') as handle:
        handle.write(json.dumps({'stage': stage, 'at': clock()}) + '\n')


def reached(folder):
    """[(stage, start time)] in the order written; a missing file or a torn last line gives what is readable."""
    try:
        with open(os.path.join(folder, FILE), 'rb') as handle:
            raw = handle.read(MAX_BYTES).decode('ascii', 'replace')
    except (IOError, OSError):
        return []
    found = []
    for line in raw.split('\n')[:-1]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get('stage') in MEANING and type(item.get('at')) in (int, float):
            found.append((item['stage'], item['at']))
    return found


def summary(folder, end):
    """[{"stage", "seconds"}]: each stage lasts until the next one begins, the last one until end."""
    marks = reached(folder)
    ends = [at for _, at in marks[1:]] + [end]
    return [{'stage': stage, 'seconds': round(max(0., stop - at), 3)} for (stage, at), stop in zip(marks, ends)]


def failure_note(stage):
    """One sentence for the error text of a job that stopped in this stage."""
    return ' Failed stage: %s (%s).' % (stage, MEANING[stage]) if stage in MEANING else ''


# ---- live progress (parent) --------------------------------------------------------------------------------------

_listener = []


@contextmanager
def listening(callback):
    """Jobs run inside this block report each new stage to callback(stage)."""
    _listener.append(callback)
    try:
        yield
    finally:
        _listener.pop()


def announce(stage):
    """Report a stage the parent itself begins, after the worker ended, to the current listener."""
    if stage not in MEANING:
        raise ValueError('unknown stage')
    if _listener:
        _listener[-1](stage)


@contextmanager
def watching(folder, poll=POLL_SECONDS):
    """Report new stages of the job in folder to the current listener until the block ends; nothing without one."""
    if not _listener:
        yield
        return
    callback, stop, seen = _listener[-1], threading.Event(), [0]

    def look():
        marks = reached(folder)
        for stage, _ in marks[seen[0]:]:
            callback(stage)
        seen[0] = max(seen[0], len(marks))

    def run():
        while not stop.wait(poll):
            look()
    thread = threading.Thread(target=run)
    thread.daemon = True
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        look()
