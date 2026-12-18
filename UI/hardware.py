"""Local capacity readings and conservative estimates for short-context inference."""
import platform
import re
import shutil
import subprocess
from pathlib import Path

GIB = 1024 ** 3
FITS = ("Excellent fit", "Good fit", "Limited memory", "Incompatible")


def capacity(directory):
    disk = directory
    while not disk.exists() and disk != disk.parent:
        disk = disk.parent
    total = available = 0
    chip = platform.machine()
    try:
        if platform.system() == "Darwin":
            def read(*args):
                return subprocess.check_output(args, text=True, timeout=2).strip()
            chip = read("sysctl", "-n", "machdep.cpu.brand_string")
            total = int(read("sysctl", "-n", "hw.memsize"))
            stats = read("vm_stat")
            page_size = int(re.search(r"page size of (\d+)", stats)[1])
            available = page_size * sum(int(n) for n in re.findall(
                r"Pages (?:free|inactive|speculative):\s+(\d+)", stats))
        elif Path("/proc/meminfo").exists():
            stats = Path("/proc/meminfo").read_text()
            total = int(re.search(r"MemTotal:\s+(\d+)", stats)[1]) * 1024
            available = int(re.search(r"MemAvailable:\s+(\d+)", stats)[1]) * 1024
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        pass
    return dict(chip=chip, total=total, available=min(total, available),
                free=shutil.disk_usage(disk).free, mac=platform.system() == "Darwin")


def estimate(size, hardware):
    memory = int(size * 1.15) + GIB
    if size > hardware["free"]:
        return memory, FITS[3], "Insufficient disk space for the file."
    if hardware["total"] and memory > hardware["total"]:
        return memory, FITS[3], "Estimated memory exceeds physical memory."
    if memory > hardware["available"]:
        return memory, FITS[2], "Available memory is low or unknown. Close other apps before loading."
    if memory > hardware["available"] * .65:
        return memory, FITS[1], "Fits current available memory with less room for a long context."
    return memory, FITS[0], "Leaves at least 35% of currently available memory for other work."
