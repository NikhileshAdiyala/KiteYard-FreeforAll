"""Route a JSON batch by local rules. No external actions."""
import json
from pathlib import Path
import sys

routes = json.loads(Path("/agent/routes.json").read_text())
state = Path("seen.json")
seen = set(json.loads(state.read_text())) if state.exists() else set()
result = []
for ticket in json.load(sys.stdin):
    if ticket["id"] in seen:
        continue
    subject = ticket["subject"].casefold()
    queue = next((q for q, terms in routes.items() if any(t in subject for t in terms)), "general")
    result.append({"id": ticket["id"], "queue": queue})
    seen.add(ticket["id"])

temp = state.with_suffix(".tmp")
temp.write_text(json.dumps(sorted(seen)))
temp.replace(state)
print(json.dumps(result, indent=2))
