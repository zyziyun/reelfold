"""Desktop Ollama models. Only installed weights on loopback, without proxies or redirects."""
import http.client
import json
import re


def request(endpoint, body=None, timeout=None):
    # Loading a vision model from cold storage can outlast a minute on a busy Mac.
    # Discovery stays short. The review queue checks for cancellation between frames.
    client = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout or (180 if endpoint == "chat" else 5))
    try:
        client.request("POST" if body else "GET", "/api/" + endpoint,
                       json.dumps(body) if body else None, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise OSError(f"Local Ollama {endpoint} failed ({response.status})")
        result = json.loads(response.read(4_000_000))
        if not isinstance(result, dict) or result.get("error"):
            raise OSError("Invalid local Ollama response")
        return result
    except http.client.HTTPException as exc:
        raise OSError("Local Ollama disconnected") from exc
    finally:
        client.close()


def catalog(fetch=None, allowed=None, selected=None):
    """Expose completion models only. A local alias can still point to a remote model."""
    fetch = fetch or request
    rows = []
    for tag in fetch("tags").get("models") or []:
        if not isinstance(tag, dict):
            continue
        name, size = tag.get("name"), tag.get("size")
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,119}", name)
                or "cloud" in name.lower() or tag.get("remote_host") or tag.get("remote_model")
                or not isinstance(size, int) or size <= 0 or (selected and selected != name)
                or (allowed is not None and (not isinstance(allowed, list) or name not in allowed))):
            continue
        try:
            info = fetch("show", {"model": name})
        except (OSError, ValueError):
            continue
        caps = info.get("capabilities")
        if (info.get("remote_host") or info.get("remote_model") or not isinstance(caps, list)
                or "completion" not in caps):
            continue
        rows.append(dict(id=name, label=name, size=size, vision="vision" in caps))
    # Prefer dedicated text models for text. Keep the same stable order in the pickers and at runtime.
    return sorted(rows, key=lambda row: (row["vision"], row["size"] > 10_000_000_000,
                                         -row["size"] if row["size"] <= 10_000_000_000 else row["size"], row["id"]))


def choose(config, *, vision=False, model=None, fetch=None):
    selected = config.get("visionModel") if vision else model or (config.get("models") or {}).get("ollama")
    rows = catalog(fetch, config.get("ollamaModels"), selected)
    return next((row["id"] for row in rows if not vision or row["vision"]), None)


def chat(system, prompt, model, schema, max_tokens, timeout, opts):
    body = dict(model=model, stream=False, keep_alive="2m",
                messages=[dict(role="system", content=system), dict(role="user", content=prompt)],
                options=dict(temperature=opts.get("temperature", 0), num_predict=max_tokens))
    # Avoid reserving the full context alongside the vision model for short editing notes.
    if len((system or "").encode()) + len(prompt.encode()) < 3072 and max_tokens <= 2048:
        body["options"]["num_ctx"] = 6144
    if schema:
        body["format"] = schema if isinstance(schema, dict) else "json"
    result = request("chat", body, timeout)
    usage = dict(input=result.get("prompt_eval_count", 0), output=result.get("eval_count", 0))
    return result["message"]["content"], usage, model
