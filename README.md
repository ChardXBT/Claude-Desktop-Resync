# Claude Resync

Makes every Claude Desktop account on your Windows PC show the **same chats, chat history and
Projects**, so you can switch accounts the way you do in Codex or Devin and keep working.

## Why your chats "disappear"

Claude Desktop files its sidebar per account+org, in two folders under its app data:

| What | Where (`<app-data>` = `%LOCALAPPDATA%\Claude-Data\claude_*`, `%APPDATA%\Claude` or the MSIX folder) |
|---|---|
| Code chats | `claude-code-sessions\<account>\<org>\local_<id>.json` (pointer; the transcript is in `~\.claude\projects`, shared by every account) |
| Cowork chats | `local-agent-mode-sessions\<account>\<org>\local_<id>.json` **plus** a `local_<id>\` folder holding that chat's transcript and files |
| Projects | `local-agent-mode-sessions\<account>\<org>\spaces.json` |
| Archive, scheduled tasks, backlog | `archived-sessions.idx`, `scheduled-tasks.json`, `backlog\tasks.json` in those folders |

Switching accounts relaunches the app on the other account's folders, so everything looks gone.
The chats in a Code project folder are grouped from those pointers, so a missing pointer is a
missing chat in that project.

## What Resync does

It mirrors every account+org folder to the same content, files included:

- **Chats:** each chat pointer and each Cowork chat folder (transcript, outputs, uploads) is
  copied to every account. If a chat changed in two places, the newest copy wins.
- **Deletions follow you:** deleting a chat (the app leaves a `deleted_<id>` marker), deleting a
  Project, or unarchiving a chat in one account does the same in every account.
- **Projects** are merged by id; the newer edit wins. Entries that don't match the app's strict
  Project format are skipped, because one bad entry makes the app reject the whole file. Each
  account keeps its own link to the cloud copy the app made of a Project (`migration`); that link
  is never copied, because another account cannot open it.
- **Never touched:** your transcripts in `~\.claude\projects`, `bridge-state.json` (remote-control
  bridges belong to one account), `cowork-gb-cache.json`, and the app's `spaces-present` keys.
- Nothing leaves your machine.

**Safe while Claude is open.** The signed-in account's folders are add-only: Resync never
overwrites or deletes anything there, because the running app owns them. It only adds what is
missing, and reads them to carry your new chats, edits and deletions to the other accounts.
When you switch, the app relaunches on an account that is already up to date.

## Setup

For AI Usage's seamless Claude Gateway, Resync is **recovery only**. Backend credential
swaps keep one local history namespace and need no Resync pass or app restart.

It also runs **automatically as a fail-safe**: AI Usage's Claude router checks every 5 minutes
whether the old first-party history folders changed (for example after Desktop dropped out of
gateway mode for a while). Unchanged, it does nothing. Changed, it previews the recovery below
(`--dry-run` writes nothing and works while Claude is open) and runs it once Claude Desktop is
fully closed. In normal operation it never copies anything.

Gateway mode uses `%LOCALAPPDATA%\Claude-3p`. To import old local history once, close
Desktop fully. Read the target account/org from its existing `claude-code-sessions`
directories, then preview and run:

```powershell
py resync.py --prepare-switch ACCOUNT --organization ORG --app-root TARGET --source-root OLD --dry-run --json
py resync.py --prepare-switch ACCOUNT --organization ORG --app-root TARGET --source-root OLD --json
```

Preparation changes only the target's Code/Cowork history and Projects. Sources stay
read only. Replaced target files get backups under `session-switch-backups`. It does not
copy deletions, scheduled tasks, backlog, remote links or bridges. It rejects open Desktop,
unsafe linked destinations, malformed target Projects, and concurrent merge passes.
`--source-root` can repeat. Omit it for target-only recovery within one app-data root.
Machine-readable output contains counts and fixed error codes, never history text.

The full mirror below remains a separate option for explicit first-party account switching.

1. Install Python 3.10+ from [python.org](https://www.python.org/downloads/) (keep the **py launcher** option ticked).
2. Download this repo (green **Code** button, then **Download ZIP**) and unzip it somewhere permanent.
3. Double-click **Enable Auto-Sync**. It starts the background mirror now and at every Windows
   sign-in (a shortcut in your Startup folder running `pythonw resync.py --watch`). Undo with
   `py resync.py --uninstall`.
4. Once, to fix the account you are signed into right now: quit Claude completely (system tray
   too), double-click **Claude Resync**, reopen Claude. After that, the mirror keeps every
   account current and you can switch freely.

Optional: right-click `Claude Resync.cmd` > **Send to > Desktop (create shortcut)**.

## claude.ai projects from another account

Projects made on claude.ai live on Anthropic's servers, one set per account, so there is no file to
mirror. Anthropic does not move data between personal accounts either. These copies can be made
instead. A free account can export its data; attaching projects needs Cowork in that account.

| Source | Instructions, description | Chats | Knowledge files |
|---|---|---|---|
| Claude Desktop's own import (gateway mode only) | yes | yes | no |
| Data export (`.zip`) given to Resync | yes | no | only if the export has their text |
| Project attached to a Cowork task in the old account | yes | no | yes, and project memory |

**Gateway mode (Claude Desktop on AI Usage or another gateway)**

1. Quit Claude completely and double-click **Import Claude Projects**. It turns on the app's import page.
2. Open Claude, go to **Settings > Import & export > Import**, choose **Sign in to claude.ai**, and
   sign in with the *old* account. Its projects and chats arrive as copies. Importing again does not
   make duplicates.
3. Knowledge files: open Claude Desktop signed in to the *old* account, start a Cowork task, attach
   the projects to it and send a message. The app saves each project's files on this PC. Quit Claude
   and double-click **Import Claude Projects** again; the files go into the projects from step 2.
   If the old account has no Cowork, download the files from each project's page on claude.ai and put
   them in the project's folder.

**Normal mode (signed in to a Claude account)**

1. In the *old* account on claude.ai: **Settings > Privacy > Export data**. Download the `.zip` from
   the email within 24 hours.
2. Sign in to the *new* account in Claude Desktop, quit it completely, and drop the `.zip` onto
   **Import Claude Projects**. For knowledge files, do step 3 above first.

Each project gets a folder in `Claude\Projects\<name>` with its files in `knowledge`. Claude shows the
imported instructions for you to accept before it uses them. Resync never replaces a file you
changed: a different version is added as `name (1)`. It backs up the Projects list first, in
`session-switch-backups`. Running it again only adds what is missing.

This was built against Claude Desktop 19.56994. The folder where the app saves attached projects
(`.project-cache`) is not documented, so an app update can move it.

## Commands

```
py resync.py --status      accounts, chat/project counts per folder, mirror state
py resync.py --dry-run     what a full merge would change; writes nothing
py resync.py               full merge into every account, including the signed-in one (quit Claude first)
py resync.py --watch       mirror continuously (what Enable Auto-Sync runs, every 3 s)
py resync.py --import-projects [EXPORT.zip ...]   add claude.ai projects of another account (quit Claude first)
py resync.py --enable-import                      turn on Claude Desktop's own import page (gateway mode)
py resync.py --install     / --uninstall   start or stop the mirror at sign-in
```

```
plan: 877 sessions added, 280 session files added, 88 deletions carried, 5 projects merged, ...
every account now has 213 code chats, 4 cowork chats and 2 projects; chats with history on disk: 215/215
```

Logs: one-off merges append to `~\.claude\session-resync.jsonl`; the mirror writes
`~\.claude\session-resync-watch.log`; `~\.claude\session-resync-state.json` remembers what each
folder held, which is how deletions are told apart from items a folder never had.

## Limits

- claude.ai chats and projects are copied only when you import them (see above); they are not
  mirrored. Remote-control bridges live on Anthropic's servers per account and do not port.
- While Claude is open, the signed-in account only gains things; an edit or deletion made in
  another account reaches it the next time you switch away and back (or after a full merge with
  Claude closed).
- The very first time you sign into a brand-new account, the app may open before the mirror has
  filled its folders; restart Claude once.
- A Project's folder is just a path on disk; the files inside it are yours and stay where they are.
  A Cowork Project's memory inside the Cowork VM is not copied.
