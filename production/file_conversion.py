"""Offline fixed-sample component. The calling trial supplies the trusted command and path check."""
from bgeo_preload import inspect_output
import hashlib
import json
import os
import subprocess
import time


MAX_OBJ_BYTES = 32768
CLOCK = getattr(time, "monotonic", None) or time.clock


def exclusive_binary(path):
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(path, flags, 0o600), "wb")


def write_receipt(path, receipt):
    with exclusive_binary(path) as stream:
        stream.write((json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("ascii"))


def wait_for_converter(child, timeout):
    deadline = CLOCK() + timeout
    while child.poll() is None and CLOCK() < deadline:
        time.sleep(0.025)
    code = child.poll()
    if code is not None:
        return code, False

    try:
        child.kill()
    except OSError:
        if child.poll() is None:
            raise
    return child.wait(), True


def prepare_converted_geometry(job, converter_command, verify_path, expected_size, expected_sha256, timeout=8.0):
    """Convert job/artifacts/geometry.obj once and return a receipt, without opening it in HOM."""
    job = os.path.abspath(job)
    source = os.path.join(job, "artifacts", "geometry.obj")
    verify_path(source)
    if not 1 <= expected_size <= MAX_OBJ_BYTES or timeout <= 0:
        raise ValueError("Invalid diagnostic input size or timeout")
    with open(source, "rb") as stream:
        data = stream.read(expected_size + 1)
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != expected_size or digest != expected_sha256:
        raise ValueError("Emitted OBJ no longer matches the export receipt")

    scratch = os.path.join(job, "obj-conversion")
    os.mkdir(scratch)
    verify_path(scratch)
    dest = os.path.join(scratch, "converted.bgeo")
    argv = list(converter_command) + [source, dest]
    receipt = {
        "schema": 1, "state": "start_failed", "argv": argv, "source_sha256": digest, "source_bytes": len(data),
        "output_path": dest, "started": False, "exit": None,
        "load_attempted": False, "topology_checked": False,
    }
    try:
        with open(os.devnull, "rb") as stdin, \
                exclusive_binary(os.path.join(scratch, "converter.stdout.bin")) as stdout, \
                exclusive_binary(os.path.join(scratch, "converter.stderr.bin")) as stderr:
            child = subprocess.Popen(argv, stdin=stdin, stdout=stdout, stderr=stderr,
                                     cwd=scratch, shell=False)
            receipt.update(state="process_status_unverified", started=True, pid=child.pid)
            code, timed_out = wait_for_converter(child, timeout)
        receipt["exit"] = code
        if timed_out:
            receipt["state"] = "timeout"
        elif code != 0:
            receipt["state"] = "nonzero_exit"
        elif not os.path.isfile(dest):
            receipt["state"] = "missing_output"
        else:
            receipt["state"] = "inspect_output"
            verify_path(dest)
            with open(dest, "rb") as stream:
                payload = stream.read(8193)
            receipt.update(output_bytes=len(payload), output_sha256=hashlib.sha256(payload).hexdigest())
            framing = inspect_output(payload, data)
            receipt["preload"] = framing
            if framing["state"] == "verified_polygon_document":
                receipt["state"] = "ready_for_hom"
            else:
                receipt["state"] = "invalid_output"
    except (OSError, IOError) as error:
        receipt["error"] = str(error)
    finally:
        write_receipt(os.path.join(scratch, "conversion.json"), receipt)
    return receipt
