"""Live NVIDIA memory telemetry; no cached or estimated free memory."""
import csv
import os
import shutil
import subprocess


def parse_memory(output: str) -> dict[str, int]:
    result = {}
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        if not row:
            continue
        if len(row) != 3:
            raise ValueError("Invalid GPU telemetry row")
        uuid, total, free = (part.strip() for part in row)
        total, free = int(total), int(free)
        if not uuid.startswith("GPU-") or uuid in result or total <= 0 or not 0 <= free <= total:
            raise ValueError("Invalid GPU telemetry values")
        result[uuid] = free
    return result


def nvidia_free_memory() -> dict[str, int]:
    executable = shutil.which("nvidia-smi")
    if not executable:
        raise OSError("nvidia-smi unavailable")
    completed = subprocess.run(
        [executable, "--query-gpu=uuid,memory.total,memory.free", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=5, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    return parse_memory(completed.stdout)
