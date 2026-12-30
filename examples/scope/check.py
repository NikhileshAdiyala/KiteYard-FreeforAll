"""Demonstrate which files reach a job using a synthetic API contract."""
import json
import os
from pathlib import Path

source = Path("/agent")
contract = source / "contract.json"
print(json.dumps({
    "operation": json.loads(contract.read_text())["operation"],
    "visible_files": sorted(path.name for path in source.iterdir()),
    "implementation_visible": (source / "internal.py").exists(),
    "contract_writable": os.access(contract, os.W_OK),
}, indent=2))
