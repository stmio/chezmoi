# A kernel for each ~/Developer project whose .venv has ipykernel, synced on every jupyter
# command and kernel listing.
import json
import os
import re
import shutil
from pathlib import Path

from jupyter_core.paths import jupyter_data_dir

ROOT = Path.home() / "Developer"
KERNELS = Path(jupyter_data_dir()) / "kernels"
TAG = "developer_project"  # marks kernels made here, so only these get deleted
SKIP = {"node_modules", "__pycache__", "site-packages", "build", "dist", "target", "data", "datasets"}

# Sync .venv to uv.lock (if any), then exec the project's Python so interrupts reach it directly.
LAUNCH = """
[ -f "$1/uv.lock" ] && /opt/homebrew/bin/uv sync --quiet --frozen --inexact --project "$1"
export VIRTUAL_ENV="$1/.venv" PATH="$1/.venv/bin:$PATH"
exec "$1/.venv/bin/python" -m ipykernel_launcher -f "$2"
"""


def find_venvs(path=ROOT, depth=3):
    """Project .venvs up to `depth` levels down, not looking in hidden, SKIP or project folders."""
    try:
        with os.scandir(path) as entries:
            dirs = [
                e.path
                for e in entries
                if e.is_dir(follow_symlinks=False) and e.name[0] != "." and e.name not in SKIP
            ]
    except OSError:
        return
    for d in dirs:
        venv = Path(d, ".venv")
        if venv.is_dir():
            yield venv
        elif depth > 1:
            yield from find_venvs(d, depth - 1)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):  # missing or corrupt
        return None


def sync_project_kernels():
    wanted = {}
    for venv in find_venvs():
        stock = venv / "share/jupyter/kernels/python3"  # ipykernel's own kernelspec
        base = read_json(stock / "kernel.json")
        project = str(venv.parent.relative_to(ROOT))
        name = re.sub(r"[^a-z0-9._-]+", "-", project.lower()).strip("-")
        if isinstance(base, dict) and name and name != "python3":
            spec = {
                **base,  # keeps what this ipykernel supports, e.g. encryption
                "argv": ["/bin/sh", "-c", LAUNCH, "kernel", str(venv.parent), "{connection_file}"],
                "display_name": project,
                "metadata": {**base.get("metadata", {}), TAG: True},
            }
            wanted[name] = (spec, stock)

    for spec_file in KERNELS.glob("*/kernel.json"):
        data = read_json(spec_file)
        if spec_file.parent.name not in wanted and isinstance(data, dict) and TAG in data.get("metadata", {}):
            shutil.rmtree(spec_file.parent, ignore_errors=True)

    for name, (spec, stock) in wanted.items():
        spec_file = KERNELS / name / "kernel.json"
        if read_json(spec_file) != spec:
            spec_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = spec_file.with_suffix(f".{os.getpid()}.tmp")  # atomic write
            tmp.write_text(json.dumps(spec, indent=2))
            tmp.replace(spec_file)
            for logo in stock.glob("logo-*"):
                shutil.copy(logo, spec_file.parent)


sync_project_kernels()

try:
    from jupyter_client.kernelspec import KernelSpecManager
except ImportError:  # only the server needs this
    pass
else:

    class ProjectKernelSpecManager(KernelSpecManager):
        """Re-syncs on each listing and hides Jupyter's own python3 kernel."""

        def find_kernel_specs(self):
            sync_project_kernels()
            specs = super().find_kernel_specs()
            if len(specs) > 1:  # the page breaks with no kernels at all
                specs.pop("python3", None)
            return specs

    c = get_config()  # noqa: F821
    c.ServerApp.kernel_spec_manager_class = ProjectKernelSpecManager
