# RTZ Discord Alerts

[![RTZ Discord alerts](https://github.com/apotyonpython/RTZ-Discord-Alerts/actions/workflows/alerts.yml/badge.svg)](https://github.com/apotyonpython/RTZ-Discord-Alerts/actions/workflows/alerts.yml)

RTZ Script Updates posts a single grouped announcement in **#script-updates** on **RTZ Scripts & Tools** when projects on [apotyonpython](https://github.com/apotyonpython?tab=repositories) change. GitHub Actions runs the watcher even when the owner's computer is off.

| Activity | What appears in Discord |
| --- | --- |
| New public repository | A project link, including the first branches in that announcement |
| Push to any branch | Branch name and link to the latest commit |
| Published release or pre-release | Version and link to the release page |
| Private project, draft release, deleted branch or tag-only push | No alert |

The first scan records the current projects silently. Later scans compare branch tips and release IDs. One batch gets one **@everyone** mention. The monitor excludes itself. The schedule requests a check every five minutes. GitHub may delay or skip scheduled jobs. Several pushes to the same branch between checks show the latest commit. A branch created and deleted or reset to the same commit between checks can be missed.

## Operator controls

Open [RTZ Discord alerts](https://github.com/apotyonpython/RTZ-Discord-Alerts/actions/workflows/alerts.yml) and choose **Run workflow** on **main**.

| Mode | Effect |
| --- | --- |
| `preview` | Check the webhook destination and preview pending changes. Sends nothing and leaves the snapshot untouched. |
| `scan` | Check now and announce real changes. A new installation starts silently. |
| `accept` | After an uncertain delivery, count the pending batch as delivered. Use only if it appeared in Discord. |
| `retry` | After an uncertain delivery, release the reservation. The next scan will retry changes. Use only if the post is missing. |

Use the workflow menu to disable or re-enable the schedule. After a pause, the next scan catches up with current changes. GitHub can disable a public schedule after 60 days of repository inactivity. Check the latest run if updates stop.

## Configuration

The repository Actions secret `DISCORD_WEBHOOK` holds the channel webhook URL. Keep it out of files, issues, chat, and logs. The script checks the server and channel fingerprint before sending. A moved webhook fails verification. Public branch names, release tags and commit IDs are stored in `snapshot.json` on the separate `rtz-state` branch. The workflow uses the built-in token to maintain that branch. Restrict write access to trusted maintainers.

The tests run without credentials or network access. Run `python3 -m unittest -v` with Python 3.10 or later.
