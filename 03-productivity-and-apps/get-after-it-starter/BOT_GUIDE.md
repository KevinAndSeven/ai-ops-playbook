# Connect a local assistant

Start with the [setup guide](README.md). The server listens on `127.0.0.1:8787`. A hosted chat cannot reach that address on your computer. For Grok Bot or another assistant, use a tool runner on the same machine. Give it a narrow action such as “add a confirmed task” and let the runner supply the token. Keep the token out of prompts, URLs, and logs.

## Try one confirmed task

Start the server and run this example once in another terminal in the starter directory. It adds one sample task, reads it back, and prints only its ID. Use the same runtime and default port settings in both terminals.

```python
import http.client
import json
import db

settings = json.loads((db.runtime_home() / "config.json").read_text())
headers = {"Authorization": "Bearer " + settings["local_token"]}

def request(path, payload=None):
    client = http.client.HTTPConnection("127.0.0.1", settings["port"], timeout=5)
    try:
        if payload is None:
            client.request("GET", path, headers=headers)
        else:
            write = {**headers, "Content-Type": "application/json", "X-GAIL": "1"}
            client.request("POST", path, json.dumps(payload).encode(), write)
        response = client.getresponse()
        result = json.loads(response.read())
        if response.status not in (200, 201):
            raise RuntimeError(f"HTTP {response.status}. Check Today before retrying.")
        return result
    finally:
        client.close()

task = request("/api/tasks", {"title": "Try the assistant connection"})["task"]
today = request("/api/today")
if not any(row["id"] == task["id"] for row in today["other_today"]):
    raise RuntimeError("Task could not be verified")
print("Verified task", task["id"])
```

## Choose the right action

| Request | Use |
| --- | --- |
| `GET /health` | Check that the server is running without reading private data |
| `GET /api/today` | Read must-dos, other tasks, and today's completions |
| `POST /api/tasks` | Send a title and optional `must_do`, `notes`, `due_date` (YYYY-MM-DD), or `later` |
| `POST /api/tasks/{id}/complete` | Send `{}` after confirmation and verify the ID in `closed_today` |
| `POST /api/intake` | Queue a note with `{"text":"Sample note","source":"assistant"}` |
| `GET /api/unparsed` | Find queued notes that need manual review after processing |
| `GET /api/planner` | Read the current plan when enabled |

A **409 on task creation** means the priority cap was reached. The returned task already exists as ordinary work. Keep its ID and tell the user. After a timeout, read Today before retrying to avoid duplicates. A 401 means check the bearer token. A 403 means check the host, origin, JSON content type, and write header.

A **201 from intake** confirms receipt only. The watcher checks about every 30 seconds. By default, open Unparsed notes in Today and enter one task title per line. For optional local extraction, set `models` in your private settings to an array containing an object like this, substituting an installed Ollama model name, then restart.

```json
{"provider":"ollama","url":"http://127.0.0.1:11434/api/chat","model":"your-local-model","timeout_s":60}
```

A configured model can create tasks automatically. Only queue notes approved for that use. External extraction is disabled by default. Enabling a cloud provider can send the full note off the machine.
