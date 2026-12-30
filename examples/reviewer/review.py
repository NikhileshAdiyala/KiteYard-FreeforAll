"""Draft an editorial review through a user-selected chat completions endpoint."""
from http.client import HTTPSConnection
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit


def setting(name):
    path = Path("/run/secrets") / name
    if not path.is_file():
        sys.exit(f"Pass --secret {name} with the corresponding environment value.")
    return path.read_text().strip()


def main():
    url = urlsplit(setting("MODEL_URL"))
    if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
        sys.exit("Use a full HTTPS chat completions URL without credentials, query or fragment.")
    draft = sys.stdin.read().strip()
    if not draft:
        sys.exit("Pipe a draft into this agent.")
    body = json.dumps({
        "model": setting("MODEL_ID"),
        "messages": [
            {"role": "system", "content": "Review the draft. Flag unsupported claims and suggest three concrete edits."},
            {"role": "user", "content": draft},
        ],
    })
    conn = HTTPSConnection(url.hostname, url.port, timeout=90)
    try:
        conn.request("POST", url.path, body, {"Content-Type": "application/json",
                                            "Authorization": "Bearer " + setting("MODEL_KEY")})
        response = conn.getresponse()
        if response.status != 200:
            sys.exit(f"Provider returned HTTP {response.status}. Check the endpoint, model and key.")
        print(json.loads(response.read(1024 * 1024))["choices"][0]["message"]["content"])
    finally:
        conn.close()


if __name__ == "__main__":
    main()
