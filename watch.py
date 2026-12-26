"""RTZ public GitHub project watcher. No third-party packages required."""
import base64
import hashlib
import json
import os
import re
import sys
from urllib import error, parse, request

OWNER = "apotyonpython"
REPO = OWNER + "/RTZ-Discord-Alerts"
BASE = "https://github.com/" + OWNER
# SHA-256 of the expected guild ID, slash, and channel ID. Avoid publishing the IDs.
TARGET = "a0862a25e97c7bbfe26dbfdbcda6b9d23cee7df8718f59ab3040b48b6d1227ec"
BRANCH = "rtz-state"
STATE = "/repos/" + REPO + "/contents/snapshot.json"


class Stop(Exception):
    pass


class Refused(Stop):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(path, data=None, *, missing=False, discord=False, verb=None):
    headers = {"User-Agent": "RTZ-Script-Updates/1.0", "Content-Type": "application/json"}
    service = "Discord" if discord else "GitHub"
    if discord:
        url = os.environ.get("DISCORD_WEBHOOK", "").strip()
        if not re.fullmatch(r"https://discord\.com/api/(?:v[0-9]+/)?webhooks/[0-9]{16,22}/[A-Za-z0-9_.-]{40,150}", url):
            raise Stop("Check the DISCORD_WEBHOOK Actions secret.")
        url += path
    else:
        url = "https://api.github.com" + path
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
        headers["Accept"] = "application/vnd.github+json"
    body = None if data is None else json.dumps(data).encode()
    req = request.Request(url, body, headers, method=verb)
    try:
        with request.build_opener(NoRedirect).open(req, timeout=25) as r:
            return json.load(r)
    except error.HTTPError as e:
        if missing and e.code == 404 and not discord:
            return None
        kind = Refused if discord and 400 <= e.code < 500 else Stop
        raise kind(f"{service} returned HTTP {e.code} for {req.get_method()} " +
                   ("webhook." if discord else path)) from None
    except (OSError, ValueError) as e:
        raise Stop(f"{service} connection or response failed ({type(e).__name__}).") from None


def pages(path):
    sep = "&" if "?" in path else "?"
    for i in range(1, 101):
        batch = api(f"{path}{sep}per_page=100&page={i}")
        if not isinstance(batch, list):
            raise Stop("Incomplete GitHub response.")
        yield from batch
        if len(batch) < 100:
            return
    raise Stop("Pagination limit reached. No changes saved.")


def label(value):
    return re.sub(r"[^a-zA-Z0-9._/+-]", "-", value)[:65] or "update"


def projects():
    # GitHub's public user listing covers future repositories without per-project setup.
    result = {}
    for r in pages(f"/users/{OWNER}/repos?type=owner&sort=full_name"):
        name = r["name"]
        if (r["private"] or r.get("visibility") != "public" or
                r["owner"]["login"].lower() != OWNER or
                name.lower() == REPO.split("/")[1].lower() or
                str(r["id"]) == os.getenv("GITHUB_REPOSITORY_ID") or
                not re.fullmatch(r"[a-zA-Z0-9_.-]+", name) or name in (".", "..")):
            continue
        path = f"/repos/{OWNER}/{name}"
        branches = {x["name"]: x["commit"]["sha"] for x in pages(path + "/branches")}
        releases = {str(x["id"]): [x["tag_name"], bool(x["prerelease"])]
                    for x in pages(path + "/releases") if not x["draft"] and x["published_at"]}
        result[str(r["id"])] = dict(name=name, branches=branches, releases=releases)
    return result


def changes(old, current):
    if old is None:
        return []
    lines = []
    for key, now in current.items():
        before = old.get(key)
        name = now["name"]
        home = f"{BASE}/{name}"
        title = f"[**{name}**]({home})"
        if before is None:
            lines.append(f"**New repository**  ·  {title}")
        known = before["releases"] if before else {}
        for rid, (tag, preview) in now["releases"].items():
            if rid in known:
                continue
            kind = "Pre-release" if preview else "Release"
            encoded = parse.quote(tag, safe="")
            url = home + "/releases"
            if len(encoded) < 220 and encoded not in (".", ".."):
                url += "/tag/" + encoded
            lines.append(f"**{kind}**  ·  {title}  ·  [\u0060{label(tag)}\u0060]({url})")
        if before is None:
            continue  # The new project link covers its initial branches.
        for branch, head in sorted(now["branches"].items()):
            if before["branches"].get(branch) == head:
                continue
            if not re.fullmatch("[0-9a-f]{40,64}", head):
                raise Stop("Invalid branch revision.")
            lines.append(f"**Push**  ·  {title}  ·  \u0060{label(branch)}\u0060  "
                         f"[{head[:7]}]({home}/commit/{head})")
    return lines


def announcement(lines):
    if not lines:
        raise Stop("Refusing to send an empty update.")
    kept = []
    for line in lines:
        if len("\n".join(kept + [line])) > 3800:
            break
        kept.append(line)
    if len(kept) < len(lines):
        kept.append(f"[{len(lines) - len(kept)} more changes on GitHub]({BASE}?tab=repositories)")
    return {
        "username": "RTZ Script Updates",
        "avatar_url": BASE + ".png?size=128",
        "content": "@everyone",
        "allowed_mentions": {"parse": ["everyone"]},
        "embeds": [{"color": 0x16DCE4, "title": "RTZ  /  Script updates",
                    "url": BASE + "?tab=repositories", "description": "\n".join(kept),
                    "footer": {"text": "RTZ Scripts & Tools  •  GitHub"}}],
    }


def verify():
    hook = api("", discord=True)
    pair = str(hook.get("guild_id")) + "/" + str(hook.get("channel_id"))
    if hook.get("type") != 1 or hashlib.sha256(pair.encode()).hexdigest() != TARGET:
        raise Stop("Webhook destination mismatch. Nothing sent.")
    print("Verified the RTZ Discord destination without posting.")
    return hook["channel_id"]


def read_state():
    record = api(STATE + "?ref=" + BRANCH, missing=True)
    if record is None:
        return None, None
    state = json.loads(base64.b64decode(record["content"]))
    if state.get("version") != 1 or not isinstance(state["projects"], dict):
        raise Stop("Unsupported or incomplete snapshot.")
    return record["sha"], state


def write_state(sha, state):
    if sha is None:
        path = "/repos/" + REPO + "/git"
        if api(path + "/ref/heads/" + BRANCH, missing=True) is None:
            api(path + "/refs", {"ref": "refs/heads/" + BRANCH, "sha": os.environ["GITHUB_SHA"]})
    raw = json.dumps(state, sort_keys=True, indent=2).encode()
    doc = {"message": "Record RTZ announcement state", "branch": BRANCH,
           "content": base64.b64encode(raw).decode()}
    if sha:
        doc["sha"] = sha
    return api(STATE, doc, verb="PUT")["content"]["sha"]


def run(mode):
    if mode not in ("scan", "preview", "accept", "retry"):
        raise Stop("Unknown mode.")
    sha, state = read_state()
    pending = state and "pending" in state
    if mode in ("accept", "retry"):
        if not pending:
            raise Stop("There is no uncertain delivery to resolve.")
        if mode == "accept":
            state["projects"] = state["pending"]
        del state["pending"]
        write_state(sha, state)
        print("Reservation resolved. The next scheduled scan will resume checks.")
        return
    if pending:
        raise Stop("Unconfirmed delivery. Check Discord, then choose accept if posted or retry if missing.")
    current = projects()
    old = state["projects"] if state else None
    lines = changes(old, current)
    print(f"Watching {len(current)} public repositories, "
          f"{sum(len(p['branches']) for p in current.values())} branches, "
          f"{sum(len(p['releases']) for p in current.values())} published releases.")
    print(f"Detected {len(lines)} changes.")
    if mode == "preview":
        verify()
        for line in lines:
            print("Preview:", line)
        print("Preview complete. No post or state change.")
        return
    if old == current:
        print("Up to date. No post needed.")
        return
    next_state = {"version": 1, "projects": current}
    if not lines:
        if old is None:
            verify()
        write_state(sha, next_state)
        print("Snapshot saved without posting.")
        return
    channel = verify()
    message = announcement(lines)
    # Reserve before posting. A timeout must never cause a second automatic mass mention.
    reserved = write_state(sha, dict(state, pending=current))
    try:
        receipt = api("?wait=true", message, discord=True)
    except Refused:
        write_state(reserved, state)
        raise
    if not receipt.get("id") or receipt.get("channel_id") != channel:
        raise Stop("Discord delivery unconfirmed. Inspect the channel.")
    write_state(reserved, next_state)
    print("Discord confirmed one announcement.")
    if not receipt.get("mention_everyone"):
        print("::warning::Discord did not confirm the everyone mention. Check permissions.")


if __name__ == "__main__":
    try:
        run(os.getenv("MODE") or "scan")
    except Stop as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit("Stopped safely. Unexpected " + type(exc).__name__ + ".")
