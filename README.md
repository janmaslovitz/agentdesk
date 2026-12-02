# AgentDesk

Delegates coding tasks to Claude agents, choosing the cheapest model that can do each one,
across any number of projects and Claude accounts, with a dashboard to follow progress and spend
and a chat to talk to.

## Two products

AgentDesk ships as two products that share one core and one version number:

| | **App** (desktop) | **Server** (headless) |
|---|---|---|
| For | one person on their own computer | several people on a LAN, one Linux machine |
| Has | window, tray, `AgentDesk.exe` + installer | login gateway, per-user instances, console tool, systemd |
| Download | `AgentDesk-Setup-x.y.z.exe` (macOS / Linux archives too) | `agentdesk-server_x.y.z_all.deb` |
| Build | `build_exe.ps1` / `build_installer.ps1` (`agentdesk.spec`) | `packaging/debian/build_deb.py` |
| Python extra | `pip install ".[app]"` (pywebview, tray) | `pip install ".[server]"` (core only, no GUI libraries) |

Pick the App to work alone; pick the Server to give a team browser access. They never need each other: the App build
leaves out the gateway and server code, the `.deb` leaves out the GUI code and libraries. `release.ps1 -Target app|server|both`
builds one or both. `pip install .` installs the core only. Details for the Server: [Server (Debian, headless)](#server-debian-headless).

## Downloads

Every release on the [Releases page](https://github.com/janmaslovitz/agentdesk/releases/latest) has ready-made builds
(no Python needed):

- **Windows:** `AgentDesk-Setup-x.y.z.exe`, the installer (see [Install](#install)). It updates itself from the app.
- **macOS:** `AgentDesk-x.y.z-macos-arm64.zip` (Apple silicon). Unzip it and move `AgentDesk.app` to Applications.
  The build is **not signed**: the first time, right-click the app → *Open* → *Open* (on recent macOS: try to open it
  once, then System Settings → Privacy & Security → *Open Anyway*; or run `xattr -dr com.apple.quarantine AgentDesk.app`).
- **Linux:** `AgentDesk-x.y.z-linux-x86_64.tar.gz` (built on Ubuntu 22.04). Unpack it anywhere and run `AgentDesk/AgentDesk`.
  The window needs WebKitGTK (`sudo apt install gir1.2-webkit2-4.1`); without it the dashboard opens in the browser.

On macOS and Linux the "Update available" button opens the release page; download the new build and replace the old one.
The data stays where it is: `~/Library/Application Support/AgentDesk` (macOS), `~/.local/share/AgentDesk` (Linux,
or `$XDG_DATA_HOME/AgentDesk`), unless a `data` folder sits next to the program.

## Install (any computer)

Needs **Python 3.11+** and **git**. Copy this folder anywhere, then:

- Windows: right-click `install.ps1` → *Run with PowerShell* (or `powershell -ExecutionPolicy Bypass -File install.ps1`)
- macOS / Linux: `sh install.sh`

The Claude command-line tool comes bundled with the SDK; nothing else to install.

**Start:** double-click `AgentDesk.cmd` (Windows) or run `./agentdesk.sh`. The dashboard opens in its own
window titled "AgentDesk" (pywebview; no browser tab). The server runs in the background with no console
window at http://127.0.0.1:8765, reachable from this computer only. Closing the window does not stop the
server or runs: with the optional tray (`pip install -r requirements-tray.txt`) the X hides the window to a tray icon,
where click or "Open" shows it again and "Quit" closes the window and stops the server (runs keep going); without it
the window just closes (reason in `data/agentdesk.log`) and you start again to get a window back, or use `stop`. Size and position are remembered
under `[window]` in `data/settings.toml` (existing values are only updated when the window closes). If the
window can't start (e.g. no WebView2), the error goes to `data/agentdesk.log` and the browser opens instead.
`python -m agentdesk dashboard --browser` always uses a browser tab; `--no-browser` only serves. Runs started from the dashboard are detached too, so they keep going if the dashboard
is closed. Output goes to `runner.log` (runs) and `data/agentdesk.log` (dashboard when started in the background).

**Stop:** `AgentDesk.cmd stop` (or `./agentdesk.sh stop`, `python -m agentdesk stop`) ends the dashboard
(PID in `data/dashboard.pid`). Add `--runs` to also stop runs started from the dashboard.

## Moving to another computer

Copy the whole folder (with `data/`) and run the installer there; the `.venv` folder can be left
out, since the installer rebuilds it. Repository paths in `data/projects/*/project.toml` may need
editing if the repos live elsewhere on the new computer. Logins (`data/logins/`) are per computer
by nature: press **Log in** again there. To keep the data somewhere else (e.g. a synced folder),
set the `AGENTDESK_HOME` environment variable to that folder.

## Accounts

Sidebar → Accounts → **+ Add**:
- **Claude subscription**: a separate login kept in its own folder. Press **Log in**: the sign-in page opens in a new
  tab (the dialog has the link too); log in with that Claude account, copy the code the page shows and paste it in
  the dialog. No terminal is needed, so it works the same on a desktop and on a headless server (`claude auth login`
  runs in the background and gets the code). The account named `default` uses your normal Claude Code login.
- **API key**: name an environment variable (e.g. `ANTHROPIC_API_KEY_WORK`) holding the key. AgentDesk
  reads it when it starts and never stores keys.

Each project uses one account (chosen when adding it; changeable in its `project.toml`). The
usage gauge is per account: runs pause when the account's usage reaches the threshold.

### Accounts and roles

Sidebar → Accounts → **Roles** (or **Edit / roles** in an account's row) opens **Accounts and roles**.

- **Accounts**: kind, ready state and the roles that use each account. Non-managed accounts can be edited
  (custom: base URL, key variable NAME, key file, haiku/sonnet/opus model ids; API key: variable name;
  subscription: login folder) and deleted. If an account is still used by roles or projects, the dialog lists them
  and deletes only after you confirm. Custom accounts have **Check connection** (ok or the error, and the latency).
  Keys are never stored or shown: only the variable name or file path is saved, and the dialog says "key set" or "key not set".
- **Gateway-managed accounts** (the block marked `agentdesk-gateway` in `settings.toml`) are read-only; the server
  administrator manages them.
- **Shared server accounts** (see "Shared server accounts" under AgentDesk Server) are listed here as well. The
  administrator adds and changes the ones defined on the admin page's Accounts tab; the `[[accounts]]` in `server.toml`
  are read-only here and only listed.
- **Server mode, user who is not an admin:** the dialog is read-only. The account cards show the status, your own spend
  and the daily limit left, with no Edit, Delete or Reset buttons and the editing forms hidden. The gateway refuses any
  change to accounts, roles or the routing policy from a non-admin with 403. Desktop mode is unchanged.
- **Roles**: `router`, `mechanical`, `standard`, `hard`, `reviewer`, `architect`, `memory`, `coworker`. Each has an
  account select (empty = the project's account) and shows the model alias, the resolved model and the effective
  account. An assignment to an account that no longer exists is marked "unknown". **Save roles** writes
  `account = "<name>"` into the role's table in `settings.toml` (tables: `[router]`, `[tiers.mechanical]`, `[tiers.standard]`, `[tiers.hard]`, `[review]`, `[architect]`, `[memory]`, `[chat.coworker]`).

**Usage reading.** The gauge uses the newest reading of the account's usage, with its
source and age. Source `sdk`: the percentage Claude Code reports in its rate-limit events during a
run or chat (often missing, then there is no automatic reading). Source `manual`: type the number
under **Current usage: [ ] %** in the account row and press **Save**. A reading older than
`[limits] usage_max_age_min` (default 30) is shown as stale. Usage never blocks or pauses runs or the
Coworker (there is no threshold); Anthropic's own limit still applies. Only the percentage, time and source are stored
(`data/accounts/<name>.json`, key `reading`; no credentials).

**Cost per run.** Each run/attempt in `state.json` records `usage_before`, `usage_after` and
`usage_used_pct` (percent points; null = unknown, shown as "unknown", e.g. when no newer reading
arrived during the run). The dashboard shows per task "used about X% of your window" and, above
the task list, the average per tier.

### Automatic routing and fallback

By default nothing is automatic: every tier and role runs on its configured `account` (else the project's), as it
always has. The `[routing]` table in `settings.toml` lets AgentDesk choose the account per call instead. Each call is
routed to one of the `[[accounts]]` that is **available** (not in cooldown, not out of quota, not failing), serves the
model the call needs, and is strong enough for the tier or role.

```toml
[routing]
policy = "fixed"            # "fixed" (default), "cheapest-capable", "prefer-claude" or "prefer-cheap"
fallback = true             # a pinned call may move to another account while its own one is unavailable
exhaust_at = 0.98           # usage fraction (0..1) from which an account counts as exhausted
min_strength = { mechanical = "weak", standard = "standard", hard = "strong", reviewer = "standard" }
auth_cooldown_min = 60      # after a failed login: how long the account is set aside
overload_cooldown_s = 120   # after "overloaded": how long the account is set aside
exhausted_default_min = 60  # an exhausted account with no known reset time: how long it stays set aside
```

| Policy | What a call gets |
|---|---|
| `fixed` | Exactly the old behaviour: the configured account (role or tier `account`, else the project's). Nothing is chosen or replaced. |
| `cheapest-capable` | The cheapest available account that serves the model and is at least the tier's/role's `min_strength`. Cost comes from the `[pricing]` table; an account whose model has no price sorts last. |
| `prefer-claude` | Claude accounts (subscription, API key) first, custom accounts as the fallback; only accounts strong enough for the tier/role. |
| `prefer-cheap` | Custom accounts and priced accounts first, cheapest first, whatever their strength. |

Shared server accounts (below) join this pool like any other account. Under `fixed` a shared account's per-user limit
(`user_limit_usd`, `user_limits`) is enforced by the instance: when the user has spent their share, the call falls back
to the project's own account when that is possible (`fallback = true`), and fails only if it is not.

`min_strength` sets, per tier or role, the weakest account strength that may be chosen. Defaults: `mechanical`
weak, `router` weak, `memory` weak, `standard` standard, `reviewer` standard, `coworker` standard, `hard` strong,
`architect` strong. Other keys default to weak.

`fallback` (default `true`) only matters for a **pinned** call (see below). With `false`, a pinned call stays on
its account while that one is unavailable (the call then fails there, as under `fixed`). Under any policy other than
`fixed`, a call that hits a usage limit, a login failure or an overload is moved at once to the next account the
policy offers, and the failing account is set aside: a usage limit marks it exhausted until its reset (or
`exhausted_default_min`), a login failure sets it aside for `auth_cooldown_min`, an overload for
`overload_cooldown_s`.

**Per-account keys** (in each `[[accounts]]` entry):
- `strength` = `"weak"`, `"standard"` or `"strong"`. Default: `standard` for custom accounts, `strong` for the others.
- `auto` = `true` (default) or `false`. `false` means routing never picks the account by itself; it is used only
  when a tier, role or task names it.

A **custom** account serves only the aliases mapped in its `models` table. With `models = { haiku = "deepseek-chat" }`
it is offered for `haiku` calls and never for `sonnet` or `opus`. Claude accounts serve every alias.

**Pinning.** An `account` names the account a call must use, and it is decided ahead of the policy:
- a role's or tier's `account`, in its table in `settings.toml` (for example `[tiers.hard]`, or `[review]`);
- the `account = "..."` line in a task's `+++` header.

A pinned call uses its account while that is available. If it is not, `fallback = true` lets it move to another
account. An unknown account name is logged and the call is routed by the policy.

**Conservative fallback for chat, Coworker and memory.** These calls (the chat modes, the Coworker and memory)
keep their account: their pinned `account`, else the project's, while it is available. They move to another account
only when it is unavailable, and then by the policy. They never switch just because a cheaper account exists, so a
conversation does not change model family halfway through.

**Worked example: DeepSeek for the cheap work.** Add a custom account (its key is read from the environment
variable named in `key_env`; the key itself is never written to `settings.toml`):

```toml
[[accounts]]
name = "deepseek"
kind = "custom"
base_url = "https://api.deepseek.com/anthropic"
key_env = "DEEPSEEK_API_KEY"
models = { haiku = "deepseek-chat", sonnet = "deepseek-chat", opus = "deepseek-reasoner" }
strength = "standard"       # the default for a custom account; set it to say so
auto = true

[routing]
policy = "cheapest-capable"
```

With that, the work is split like this:
- **Mechanical** calls (`haiku`, `min_strength` weak) go to `deepseek`, the cheapest capable account.
- **Hard** calls (`min_strength` strong) stay on Claude, because `deepseek` is only `standard`.
- **Standard** and **reviewer** calls (`min_strength` standard) can go to either; `cheapest-capable` picks `deepseek`
  while it is available.
- **When Claude's limit is hit**, a running call is moved to `deepseek` if its tier is allowed there, and later calls
  of that tier go there too. Hard calls have no strong account left, so they stay on Claude (the configured account). To let them use DeepSeek,
  set `min_strength = { hard = "standard" }` in `[routing]`; their quality then depends on DeepSeek's model.

**Where the state lives.** AgentDesk keeps this in your data folder (on a server, in `<server-home>/users/<name>/`):
- `accounts/health/<name>.json`: one file per account with its cooldown, its exhausted mark and reason, its last
  error and its daily spend. The **Reset** button clears the cooldown and the exhausted mark.
- `accounts/health/decisions.jsonl`: the last 200 routing decisions (time, project, task, role, tier, account,
  model, policy, pinned, reason, and the account a fallback came from).
- `agentdesk.log`: one line per decision, `routing: <role>/<tier> -> <account> (<model>) policy=<policy> reason=<why>`.
- Each run record: `account` (the account the call ran on; under `fixed` it is the configured one, empty = the
  project's) and `routing` (the reason for the choice, such as `pinned`, `conservative: keeping the project's
  account`, or `<account> unavailable; fallback by <policy>`).

**Dashboard.** Sidebar → Accounts → **Roles** opens **Accounts and roles**:
- **Routing policy**: choose a policy and press **Save policy** (it writes `policy` under `[routing]`).
- Each account row shows its health: available, the cooldown or exhausted state with its end time, and the last
  error. **Reset** clears a cooldown or exhausted mark.
- **Last routing decisions**: the 20 newest decisions.

The same data is served by `/api/roles`. A `GET` returns `policy` (the current one), `policies` (all four names),
`accounts` (each with `health` = `available`, `status`, `until`, `reason`, `last_error`, plus `strength` and
`models`), `roles` and `decisions` (the 20 newest). A `POST` with `{"policy": "..."}` sets the policy, and
`{"reset": "<account>"}` clears that account's cooldown and exhausted mark.

Keys are never stored: an account keeps only the name of the environment variable (`key_env`) or the path of a key
file, and the dashboard says "key set" or "key not set".

## Projects

Sidebar → Projects → **+ Add**: name, the repository folder (a git repo), the branch tasks start
from, a checks preset (Rust, Node, Python, Go, none) and the account. The checks run after every
attempt; edit them in `data/projects/<project>/project.toml` (`[gates] quick` after each attempt,
`final` on demand; `[gates.env]` environment for them).

A plain folder works too. If it isn't a git repo (or is one with no commits), AgentDesk offers
"Set up local version tracking" (CLI: `add-project ... --local-git`). If accepted it runs `git init`,
writes a `.gitignore` only if there is none, and makes one commit, "AgentDesk: starting point"; the
current branch becomes the base. This is local only: nothing is pushed and no remote is added. If git
has no name/email, `AgentDesk <agentdesk@localhost>` is set for that repo only. Existing repos with
commits are never changed.

On the Server (any browser, not the desktop window), the server chooses the code folder: it is
`<data>/repos/<project name>` (`-2`, `-3` if that name is taken). No folder fields or Browse buttons
are shown, and `POST /api/projects` refuses a folder path sent by the browser. **+ Add** has two tabs:

- **New project** (default): name, base branch, checks and account. AgentDesk makes the folder, runs
  `git init` on the base branch and makes a first commit (`.gitignore`, `README.md`). If gh is logged
  in to a GitHub account on the server (`gh auth login`), you can also tick **Create a GitHub
  repository**, pick the account and choose Public (default) or Private. AgentDesk then runs
  `gh repo create <account>/<name>`, sets the new repository as `origin` (https), saves the account as
  the project's GitHub account and pushes the base branch. The account's token is only passed to gh
  and git in their environment, never on a command line or in a log. If the GitHub step fails, the
  project is still created and works locally: the dialog shows what went wrong, and you can set the
  remote and push later from the Git panel.
- **Import existing repo**: clone a git URL into a new folder (the clone folder can't be chosen here).

The desktop App keeps its **A folder on this computer** and **From GitHub** tabs with Browse and the
"choose the folder to clone into" option.

**Editing a project.** The project's **Settings** dialog edits the name, the base
branch, the account, the `quick` and `final` checks and `timeout_s` (the check timeout, 60 to 86400 seconds; default
as in `[gates]`). A base branch must exist in the repository and an account must be one of the server's accounts.
The **Advanced: project.toml** editor shows the file itself and saves it after validation: it must be valid TOML and at most
64 KB; `name` is text; `[repo]` needs `path` and `base` as text; `gates.quick` and `gates.final` are lists of
texts; `account` must exist. The field editor keeps comments and unknown keys. On the Server the editor
refuses a change to `repo.path` and `repo.worktrees` (the folder is chosen by the server, see above); the desktop
App allows it. Saving is refused while a run, a build or the chat is going: stop it first. After a save the chat
starts a new session (with the messages still on screen) unless it is busy, then the change applies from the next
session.

**Deleting a project.** **Delete project…** (in the same dialog) needs the project's name typed again and a confirmation. It is
refused while a run, a build or a chat turn is going (stop it first). The project folder
(`data/projects/<project>`, with its runs, reports, chats and attachments) is always deleted. The repository is
deleted only if the checkbox **Also delete the code repository** is ticked **and** the folder is under `<data>/repos`
(a repository kept elsewhere is left alone, and the reason is shown).
On a server, every deletion (project and repository) is written to the audit log, see `docs/SERVER.md`.

## MCP servers

A project can give its workers extra MCP servers in `project.toml`:

```toml
[mcp.code-graph]
command = "npx"
args = ["-y", "@sdsrs/code-graph"]
env = { CODE_GRAPH_NO_AUTO_UPDATE = "1" }
enabled = true                  # default false
roles = ["worker"]              # default ["worker"]; "router" is not supported yet (its tools are read-only and not pre-approved)
```

Only `enabled = true` entries for the role are passed to the agent; `npx` is resolved with `which` (`npx.cmd` on
Windows). The server runs in the agent's working directory (the worker's worktree). `allowed_tools` is not
widened and the worker guard allows `mcp__*` tools. Invalid entries are skipped with a log line.
`.code-graph/` is never committed by the orchestrator. Do not put secrets in `env`: it reaches the CLI as a
command-line argument; use the OS environment instead.

## How work flows

1. You add tasks: **+ Task**, or describe the work to the project's assistant in the chat (it
   writes the task for you).
2. **Run next** / **Run all**: tasks run in parallel in dependency order (see "Parallel runs" below). A cheap router (Haiku) reads the task and the repo, picks a tier
   and writes a brief. The worker — Haiku (mechanical), Sonnet (standard) or Opus at high effort
   (hard) — does it in its own git worktree on branch `auto/<id>`, never touching your checkout.
3. AgentDesk runs the checks itself (no model tokens). Failures go back to the worker, trimmed;
   after two failed attempts the task moves up a tier; after the top tier it's marked blocked.
4. Green work is committed on its branch. Nothing is ever pushed, released or published:
   you review the `auto/*` branches and merge what you want.

Limits: a budget per call and per run, and a pause at the account's usage threshold
(`data/settings.toml`, `[limits]`). Workers can't push, change remotes, publish or edit outside
their worktree (`[guard]`).

## Parallel runs, the task graph and the architect

Tasks form a dependency graph (`depends` in the task header). A run (**Run all**, `run PROJECT`, the API) starts every
task whose dependencies are done, up to `[run] max_parallel` at once (default 8; `--parallel N` for one run), each in its
own worktree on `auto/<id>`. Among ready tasks the one on the longest remaining chain goes first (tasks weighted by tier:
mechanical 1, standard 3, hard 8). A blocked task holds back only what depends on it ("stuck" on the dashboard); the
rest goes on. Each task starts at most once per run unless it is retried or answered meanwhile; tasks added, retried
or answered while a run goes start within `recheck_seconds` (default 30) when a slot is free, without waiting for a
running task to end.

```toml
[run]                 # settings.toml, or a project's project.toml to override
max_parallel = 8
gate_parallel = 0     # checks at the same time (0 = all); 1 if the checks share one build folder
integrate_after = false
recheck_seconds = 30  # how often a run looks for newly ready work
```

- **Several dependencies:** the task's worktree starts from the first dependency's branch and gets the others merged in.
  A conflict is left for the worker (its brief says which files); the task isn't committed while conflicts remain.
- **Files:** `files = ["src/api/users.py", "tests/"]` in a task header says what it touches. Two tasks that may run at the
  same time and list the same file are flagged: their branches will likely conflict. Give one a `depends`, or merge them.
  Best results come from code where each task adds its own files (a plugin / registry folder) rather than editing one hub.
- **Parallel checks:** checks get `AGENTDESK_TASK_ID` and `AGENTDESK_WORKTREE`; use them (or port 0, in-memory databases)
  so two tasks' tests don't fight over a port or a database file. Otherwise set `gate_parallel = 1`.
- **Worktree limit:** `[hygiene] max_worktrees` counts only worktrees of unfinished tasks (a finished task's worktree is
  disk hygiene's to remove), so finished-but-unmerged work never stalls a run. Keep it >= `max_parallel` to use every slot;
  a run that ends with ready tasks it couldn't start says so in the log (`WARNING: ... were not started`).
- **Tests that survive parallel work:** workers are told to assert on what their task adds, never that a registry or list
  is empty or has an exact size, and a check failing in a test file the task didn't change is pointed out to the worker
  as possibly outdated. The architect asks data generators (simulators, fixtures) to prove they raise no false positives.
- **One run per project** at a time: the run process holds an OS lock on `run.lock` (released when it ends, also when killed).
- **Usage:** while several calls run at once, the account's usage delta can't be told apart: runs record `usage_shared` and
  `usage_window_pct`, and at the end of the run the window use is split over its tasks by cost (`usage_share_pct`).
  `cost_usd` and tokens are exact per call either way.

**Review.** After a worker's attempt passes the checks, a reviewer (`[review]`, default Sonnet at low effort, $0.60)
compares the change with the task's goal and acceptance criteria. When the task isn't actually done (a stub, a missed
criterion, tests weakened to pass) it sends it back with concrete fixes (`rounds` per tier, default 1); a question
only the user can answer turns the task into `needs_decision`. A failed review counts as passed.

**Decisions and budgets.** A worker that needs a choice only the user can make ends with `NEEDS_DECISION:`; one that
changes nothing must say `NO_CHANGES_NEEDED:` why. Either way the task waits (`needs_decision`, never done) with its
question on the dashboard, and what builds on it waits too; the answer is added to the task and it runs again. An
approved plan runs with a budget from its estimate (`run --budget`); when a run's budget is spent, its tasks pause
(reported, with a notification) and Run all goes on.

**Notifications.** `[notify]`: a Telegram bot (token in the environment variable `telegram_token_env`, chat id in
`telegram_chat_id`) and/or a `webhook_url` get a short message for `needs_decision`, `blocked`, `paused`,
`run_finished` and `integration`.

**Architect.** `architect PROJECT "goal"` (or the API / MCP `architect`) runs `[architect] model` (default Opus, high effort,
`budget_usd` 4) read-only on the repository and drafts a task graph: per task a goal with the interfaces it must provide,
the files it touches, acceptance criteria, a tier and real dependencies, shaped for parallel work (foundations first,
no two parallel tasks on one file). A checker refuses cycles and missing criteria and flags overlapping files; the
architect fixes its plan up to `rounds` times. The result is the project's draft plan (the same card the Planner chat
uses): approve it on the dashboard, with `approve PROJECT --start`, or the API.

**Integration.** `integrate PROJECT` (or `[run] integrate_after = true`) merges every finished task branch that isn't in
the base branch into `auto/integration` (worktree `<worktrees>/_integration`, made fresh from the base each time) in
dependency order, skips a branch that conflicts together with everything built on it, runs the final checks and writes
`reports/integration.md`. The base branch is never touched: review `auto/integration` and merge it yourself.

`graph PROJECT` prints the graph: level, state (ready / waiting / stuck / working / done / blocked), critical-path weight,
cycles and file overlaps.

## API and MCP

Everything above (and the queue) is available without the dashboard, through one service layer:

| Operation | REST (`http://127.0.0.1:8765/api/v1`) | What |
|---|---|---|
| list_projects | `GET /projects` | projects with run state, counts, spending |
| status | `GET /projects/{p}` | tasks with status and graph state, the run, spending, last integration |
| graph | `GET /projects/{p}/graph` | nodes, edges, levels, critical path, cycles, file overlaps, width |
| task | `GET /projects/{p}/tasks/{id}?activity=30` | task text, runs, costs, report, agent timeline |
| log | `GET /projects/{p}/log?lines=80` | the project log |
| add_task | `POST /projects/{p}/tasks` | `{title, body, tier?, depends?, files?, id?}` (refuses unknown deps and cycles) |
| plan | `GET /projects/{p}/plan` | the draft/approved plan and the architect's state |
| propose_plan | `POST /projects/{p}/plan` | `{summary, tasks: [{title, goal, body?, files?, tier?, depends: ["d1"]}]}` |
| approve_plan / cancel_plan / close_plan | `POST /projects/{p}/plan/approve` (`{start, max_parallel}`), `/cancel`, `/close` | |
| architect | `POST /projects/{p}/architect` | `{goal}`: drafts a plan in the background |
| run / stop | `POST /projects/{p}/run` (`{task?, max_parallel?, max_tasks?}`), `/stop` | background run; stop puts its tasks back to pending |
| retry | `POST /projects/{p}/tasks/{id}/retry` | blocked / paused / crashed task back to pending |
| integrate | `POST /projects/{p}/integrate` (`{wait?}`) | merge finished branches into `auto/integration` |

`GET /api/v1` lists the operations with their JSON schemas; `POST /api/v1/call/<operation>` takes the arguments as JSON.
Errors come back as `{"error": "..."}` with 400 / 404 / 409 (busy) / 507 (disk). The API has the dashboard's request guard
(loopback Host, same-origin POSTs, the gateway token behind the AgentDesk Server).

**MCP:** `python -m agentdesk mcp` (`./agentdesk.sh mcp`, `AgentDesk.cmd mcp`) serves the same operations as MCP tools over
stdio. For Claude Code:

```
claude mcp add agentdesk -- /path/to/AgentDesk/.venv/bin/python -m agentdesk mcp
```

(add `-e AGENTDESK_HOME=...` if the data folder isn't the default). A typical session: `architect` → poll `plan` → review →
`approve_plan` with `start` → poll `status` / `graph` → `integrate` → review `auto/integration`.

## The Git window

Each project's **Git** section shows the branch, what is ahead/behind, the `auto/*` branches, and the repository
it is connected to (`origin`). Everything that changes something asks first; nothing happens on its own.

- **Refresh** fetches and reloads the lists below. **Merge into base**, **Pull** (fast-forward only) and **Push**
  (the current or the base branch, never forced; sets the upstream when there is none) work as before.
- **Connect to**: paste `https://github.com/owner/name`, `git@github.com:owner/name.git` or just `owner/name`, or
  press **List** to pick one of the repositories of an account or organization (`gh repo list`). **Connect…**
  sets `origin` (`git remote set-url`, or `add` when there is none); git's error is shown as it is.
- **GitHub account**: the accounts the GitHub CLI knows (`gh auth status`; ★ = gh's active one). **Use for this
  project** saves it in `project.toml` as `[git] account = "name"` (not exported: it is per computer); pull, push,
  fetch and the pull-request calls then run as that account, and each result says which account it used. The
  token comes from `gh auth token` and is passed only in that one command's environment: it is never shown,
  logged or stored. ssh and local remotes keep git's own credentials. **Make active in gh** runs
  `gh auth switch -u <name>`, which changes gh for every program on this computer.
- **Pull requests** lists the open ones (`gh pr list`), shows a PR's checks on demand and opens it in the
  browser. **New pull request** (from branch, into, title, description, draft) runs `gh pr create`; push the
  branch first. Merging a pull request is left to GitHub.

Needs the [GitHub CLI](https://cli.github.com/) for the account and pull-request parts (`gh auth login` once;
`gh auth login` again to add another account). Without it, or when it isn't logged in, the window says what to
run; fetch, pull, push and merge keep working. gh answers are reused for 5 seconds; **Refresh** asks again.

## The Build panel

Next to the Git section (half the width each; stacked on narrow windows). It builds a version made of the base
branch plus the finished tasks you choose, without touching the base branch:

- **Version**: *New build (next)* proposes the next patch version after the newest of the release tags `vX.Y.Z`,
  the top version in `CHANGELOG.md` and `__version__` (editable), or pick an existing release tag to build that
  release plus tasks.
- The list holds the finished tasks (`done` in state.json) whose branch `auto/<id>` still exists, with a
  *merged*/*unmerged* badge. Tasks already in the version's base (the base branch, or the tag) are ticked and
  greyed out (*already in*); tasks finished since the last tag are ticked by default. **Select all / none**.
- **Build** (re)creates the branch `build/<version>` from that base in the build worktree (`<project>/build/src`),
  merges the ticked `auto/<id>` branches into it one by one and then runs the build command (`[build] command` of
  project.toml when set, else `build_exe.ps1`). A merge conflict stops it: the merge is aborted, nothing is built,
  and the result line names the task and files. The base branch and the task branches never change and nothing is
  pushed. The result line shows the version, the tasks, success or failure and a link to the output folder; the
  last choice is remembered in `<project>/build/selection.json`.
- **More ▾** keeps the plain builds: a branch or commit as it is, **Clean + rebuild** (fresh worktree) and
  **Custom build**. **Stop** ends a running build and its child processes; the log is under **Log**.

The list refreshes when a task finishes; the log is polled only while a build runs. API: `GET /api/p/<slug>/build`
(adds `versions` and `tasks`; `?version=` picks one, `?lite=1` skips them) and `POST /api/p/<slug>/build` with
`version` and `tasks` (ids of finished tasks; anything else is refused with 400).

## Disk hygiene

Each project's **Disk** section shows what it uses on disk, measured in the background (never while a dashboard
request waits; cached for 5 minutes, **Measure again** asks now): every cargo target dir it uses (`CARGO_TARGET_DIR`
from `[gates.env]`, `[hygiene] target_dirs`, `<repo>/target`, `<worktree>/target`, and `target*` folders with a
`CACHEDIR.TAG`/`.rustc_info.json` next to the repository, the worktrees folder or the configured target dir) with
their profiles (debug, release ...), the worktrees and the project's AgentDesk data folder. It warns when a target dir
is over `max_target_gb` or the project over `max_total_gb`, and lists `[gates.env]` settings that make caches grow
(CARGO_INCREMENTAL, debug info, one target shared by many worktrees); project.toml is never edited.

**Clean up** first shows a dry run (what would be deleted and how much); only **Delete selected** (confirmed) deletes:
- a target dir over its limit, or any when the project is over its total: files in `<profile>/deps`, `build`,
  `.fingerprint`, `incremental` untouched for `stale_days` (cargo rebuilds what it needs); if the dir is still over
  `max_target_gb`, the whole profile folder (e.g. `debug`, a build cache only);
- per-task target dirs (`target-017`) no worktree or open task uses, untouched for `stale_days`;
- worktrees of tasks that are done and merged into the base (or whose branch is gone) and have no uncommitted or
  untracked files: `git worktree remove --force`, then `git worktree prune`; `auto/*` branches merged into the base
  that no worktree and no open task needs (deleted after checking the merge again). Nothing is pushed;
- run timelines (`runs/*.jsonl`) over `max_runs_mb` (oldest first, older than `stale_days`) and `agentdesk.log`
  / `runner.log` over `max_log_mb` (the newest half is kept). Reports and state.json are never touched.

Every deletion is checked again right before it happens: only inside the project's configured locations, only in
folders that are clearly cargo target dirs (CACHEDIR.TAG, .rustc_info.json or named `target*`, no `.git`/`Cargo.toml`),
never through a symlink or junction, never while a run or build is going for the project or a cargo/rustc/rustup
process (or a program started from inside the folder) uses it. Processes come from `psutil` if installed, else
PowerShell `Get-CimInstance` (Windows) or `/proc`; if they can't be listed, nothing is deleted. Each action and the
space it freed goes to the project's `agentdesk.log`.

Settings (`data/settings.toml` `[hygiene]`, overridable per project in `project.toml` `[hygiene]`; a bad value is
ignored and logged): `enabled = true`, `auto = false` (true: the background job also cleans up by itself every
`interval_min = 30` minutes), `max_target_gb = 60`, `max_total_gb = 150`, `stale_days = 3`, `max_runs_mb = 200`,
`max_log_mb = 20`, `target_dirs = []`.

## The chat: Assistant, Coworker and Planner modes

Each project has a chat with a mode switch in its header, saved in the project's `project.toml`
as `chat_mode = "assistant"`, `"coworker"` or `"planner"` (default assistant). Switching starts a
new chat session and keeps the messages on screen.

- **Assistant** (safe, cheap; model from `[chat.assistant] model` in `data/settings.toml`, default
  `haiku`; a project can override it, see *Per-project chat settings* below). It reads the project's files, state, reports, logs and the repository without asking.
  It never edits your code: it may only write task files (`tasks/*.md`) and add to `notes.md`. It
  hands work to the workers with its own tools: `add_task` and `queue_status` (no approval) and
  `run_next`, `run_task`, `run_all`, `plan_task`, `stop_run`, which each show an approval card first.
- **Coworker** (autonomous; model from `[chat.coworker]`, default `sonnet` at `effort = "medium"`).
  The chat header shows the badge *Coworker: full access, no approvals*. It is the project's curator:
  it works **in the project checkout itself, main included**, with every tool and shell command and
  the queue tools (`add_task`, `run_next`, `run_task`, `run_all`, `plan_task`, `stop_run`,
  `queue_status`), **without the guard**. It reviews and merges the workers' branches, edits and
  commits on the base branch, tidies branches and worktrees, fixes what it finds broken (CI, release
  builds, tests) and pushes, opens pull requests and publishes releases itself when the work calls for
  it. Only destructive or irreversible commands (`[chat.coworker_confirm]`: force-push, hard reset,
  deleting branches or tags, changing remotes, package publishing, stopping services) show an approval
  card. Its instructions tell it to protect uncommitted work, prefer reversible
  commands and run the checks before committing; nothing enforces that. Set
  `[chat.coworker] full_access = false` to get the older, guarded mode instead: own worktree
  `<worktrees>/cowork` on branch `auto/cowork`, the limits below. Limits of that guarded mode:
  - the workers' guard (`[guard] deny` in `settings.toml`): no push, remotes, publishing, pull
    requests, hard resets or switching to main; shell commands naming `project.toml` or
    `settings.toml` are refused too. Edits are allowed only in its worktree, `tasks/` and
    `notes.md` of the project folder. The check runs before every tool call (also the ones the
    Claude CLI would allow by itself), and a refused call is reported in the chat.
  - a budget per message, `[chat.coworker] budget_usd` (default 5.0). Each message runs in a fresh
    Claude process that resumes the conversation, so the budget counts that message only; when it's
    reached the answer ends with *Stopped: … reached the Coworker budget*. The check runs after each
    model turn, so a message can go over by one turn (in every mode that has a per-message budget).
- **Planner** (`[chat.planner]`, default `sonnet`, `budget_usd` 2.0 and `max_turns` 30 per message). It only reads
  (Read/Glob/Grep) and plans: `propose_plan`, `update_plan`, `cancel_plan` and `architect` write the draft plan, and it
  can't edit files, run commands or start anything. Nothing runs until you press **Approve and start** on the plan card.
  After approval the chat reports each plan task starting, finishing (branch and commit) or being
  blocked, and the run ending. A blocked task is only reported: the plan waits for you, and the
  Planner doesn't rewrite an approved plan. The card's **Stop** stops the run without an approval
  card; **Start** goes on; **Close** forgets a stopped or finished plan (its tasks stay in the
  queue). One approved plan per project at a time.

**Per-project chat settings.** `[chat.<mode>]` in `data/settings.toml` sets the defaults for every project; a project's
`project.toml` can override them with the same table (and `[chat.agents.<name>]` for the subagents). Settings page:
**GET/POST `/api/p/<slug>/chat/agents`**; a saved change starts a new chat session (or applies from the next session
while the chat is busy).

| key | modes | default | meaning |
|---|---|---|---|
| `model`, `effort` | all | models haiku / sonnet / sonnet; effort medium for coworker and planner | `haiku`, `sonnet`, `opus` or a full `claude-…` id; `low`/`medium`/`high` |
| `max_turns` | all | assistant 40, coworker 60, planner 30 | turns of one message (live Coworker: one burst) |
| `budget_usd` | coworker, planner | 5.0 / 2.0 | per message (live Coworker: per burst, checked when it ends) |
| `daily_budget_usd` | coworker | 25 | everything the live Coworker and its subagents spend per day; `0` = no cap |
| `tools_off` | all | `[]` | tools taken away from the mode (it can never add tools) |
| `prompt_extra` | all | empty | up to 4000 characters of project instructions appended to the system prompt |

The subagents (`explorer`, `reviewer`, `implementer`) take `enabled`, `model`, `effort`, `max_turns`, `tools` and
`prompt_extra`; a disabled subagent is not offered to the live Coworker. A project can't change `full_access` or `live`.

The defaults are in the code (`chat_agents.py`, `core.CHAT_DEFAULTS`): a mode's setting is the default, then
`[chat.<mode>]` in settings.toml, then the project's `[chat.<mode>]` in project.toml (each value is checked: budgets
0.1 to 100 USD per message, `daily_budget_usd` 0 to 1000, `max_turns` 1 to 500, `prompt_extra` up to 4000
characters). Subagent defaults: `explorer` (Haiku, effort low, 30 turns, Read/Grep/Glob), `reviewer` (Sonnet, effort
medium, 40 turns, read tools plus Bash/PowerShell), `implementer` (Sonnet, effort medium, 60 turns, read and edit
tools plus Bash/PowerShell); all enabled. A project's `project.toml` can set the same keys:

```toml
[chat.assistant]
model = "sonnet"
tools_off = ["Glob"]

[chat.agents.reviewer]
enabled = false
```

**The rule: config only removes tools.** `tools_off` takes tools away from a mode, and nothing in the settings or
the project can give a mode a tool its base list doesn't have: the assistant and the planner stay read-only whatever
the config says. The subagents' `tools` is a list from the tool catalogue, so it sets what that subagent gets (it is
not limited to removing tools); `enabled = false` leaves a subagent out of the live Coworker. Full reference, the
catalogue and the subagent design: **[docs/CHAT_AGENTS.md](docs/CHAT_AGENTS.md)**.

**Attachments.** Click 📎 (or paste or drop images) in the chat's input to attach files to the next message. Each
file is uploaded when chosen (`POST /api/p/<slug>/attachments?name=<file>`), and the message carries the file
ids. Limits, defaults in `[chat.attachments]` of `data/settings.toml`:

| key | default | meaning |
|---|---|---|
| `max_file_mb` | 10 | largest file; capped by the server's `max_upload_mb` (200) on a server |
| `max_files` | 5 | files per message |
| `max_project_mb` | 200 | all of a project's attachments together |
| `text_inline_kb` | 20 | text files up to this size are put into the message; larger ones are read with the Read tool |

Allowed types, checked by content (magic bytes for images and PDFs, UTF-8 for text), not by the name alone: images
(png, jpg, jpeg, gif, webp), PDF, and text or code (txt, md, json, jsonl, csv, tsv, log, yaml, toml, xml, html, css,
py, js, ts, sh, diff, sql, rs, go, java, c, cpp and a few more). SVG (scriptable) and executables are refused.

Files are stored in `<project>/attachments/<id>/` (the file and a `meta.json`); nothing is written outside that
folder, and it counts toward the disk like the rest of the project. Cleanup: **New chat** deletes the project's whole
attachments folder; switching mode keeps them. When a chat loads, uploads not sent within 24 hours and sent files that
no saved message refers to any more are removed.

**Live Coworker** (default; `[chat.coworker] live = true`, needs `full_access`). The Coworker is one
persistent session instead of a fresh process per message, and works like a teammate:

- Its answers, tool calls and background-task events stream into the chat as they happen, and you can
  keep writing while it works (the **Stop** bar above the input interrupts it).
- It can run long commands in the background and is woken when they finish, launch **subagents**
  (`explorer` on Haiku for reading and searching, `reviewer` for diffs and branches, `implementer` for one
  focused change) and run several in parallel.
- Its AgentDesk tools: `checkup` (queue, run, failures, unmerged branches, usage and spending in one report),
  `watch_run` (wakes it when the current run ends; nothing is spent while waiting) and `schedule_checkup`
  (wakes it in N minutes).
- With `checkup_interval_min > 0` it checks the project by itself that often, but only while a session is
  open (you have chatted since the dashboard started), it is idle, and the daily budget isn't used up.
  Default 0 (never).
- Spending: `budget_usd` (default $5) is checked at the end of each burst of work (a message or a wake-up);
  `daily_budget_usd` (default $25, 0 = no cap) caps everything the Coworker and its subagents spend per day
  and blocks new work when reached. A persistent session reuses the prompt cache, so it is usually cheaper
  per message than a fresh process each time; waiting is free.

**Approvals** (Assistant mode). When the chat wants to run a shell command (Bash/PowerShell) or start/stop a run, a
card appears under the messages: **Allow once**, **Always allow** or **Deny**. Nothing runs before
you answer; no answer within 10 minutes counts as Deny.

**Allow-list.** **Always allow** (shell commands only) saves a command prefix — prefilled as the
command and its subcommand, editable before you press it — in the project's `project.toml`:

```toml
[chat]
allowed_commands = ["git status", "git log", "cargo test -p"]
```

A command then runs without a card if it equals an entry or starts with it followed by a space
(`git log --oneline -5` matches `git log`; `git logs` doesn't). Only single plain commands qualify:
anything with `; & | > < ( ) { } $` or a backtick or newline always asks, and so does anything the
`[guard] deny` list in `settings.toml` matches. Edit or empty the list in `project.toml` at any time.

Every tool call shows in the chat (command or arguments, with its output folded under it), and
each answer shows its cost and tokens; the chat's totals are in the **Chat** card.

## Build the program

Make `AgentDesk.exe` (Windows) so AgentDesk starts without Python or `.venv`:

```powershell
.\build_exe.ps1                      # builds dist\AgentDesk\AgentDesk.exe and a Desktop shortcut "AgentDesk"
.\build_exe.ps1 -NoDesktopShortcut   # build only
```

The script makes a build venv (`.venv-build`), installs `requirements.txt` + `requirements-build.txt` (PyInstaller) and runs `agentdesk.spec`.
Run the whole `dist\AgentDesk` folder from anywhere (copy it as a whole). Double-click `AgentDesk.exe` to open the window; the icon is `agentdesk\web\agentdesk.ico`.
The shortcut is created if missing and updated on re-runs.

Data goes in `AGENTDESK_HOME` if set; otherwise the program uses a `data` folder next to the `.exe` if one is already there (copy an existing `data\` in by hand), else `%LOCALAPPDATA%\AgentDesk`. From source it is `data\` in the repo as before.
The build never contains `data\`, accounts, logins or keys.
The `.cmd`/`.sh` launchers still run the source version.

On macOS / Linux, `bash build_unix.sh` does the same with the same spec and packs the result into `dist/`:
`AgentDesk-x.y.z-macos-<arch>.zip` (an `AgentDesk.app`; icon from `agentdesk/web/agentdesk.icns` if you add one) or
`AgentDesk-x.y.z-linux-<arch>.tar.gz` (the `AgentDesk` folder). On Linux it also needs the GTK / WebKitGTK development
packages for the window (the list is in `.github/workflows/release.yml`). You can only build for the system you are on.

## Build the installer

Make `AgentDesk-Setup.exe` (Windows) from a clean checkout. It needs Python 3.11+ and [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`):

```powershell
.\build_installer.ps1               # runs build_exe.ps1, then ISCC.exe on installer\AgentDesk.iss
.\build_installer.ps1 -Version 1.2  # version shown in Apps & features
```

The result is `dist\installer\AgentDesk-Setup.exe`. It packs the program only (`dist\AgentDesk`): no `data\`, logins, keys, projects, `.venv`, worktrees or `__pycache__`.
It installs neither Python nor Claude Code.

## Install

Run `AgentDesk-Setup.exe`. It asks for administrator rights and installs to `C:\Program Files\AgentDesk`; the folder page lets you pick another folder.
Choose "install for me only" (or run with `/CURRENTUSER`) to install without elevation, e.g. into your own folder.
It adds a Start menu entry "AgentDesk" (opens the window, with the tray icon), an optional desktop icon (unchecked), and an entry in Apps & features.
If the Claude Code CLI or the WebView2 runtime is missing, setup says so with a download link and carries on.

- **Data** goes to `%LOCALAPPDATA%\AgentDesk` (logins, projects, settings), never into Program Files. A `data` folder next to `AgentDesk.exe` is used instead if you put one there. Setup never deletes or overwrites it.
- **Uninstall** from Apps & features (or the Start menu). It removes the program files and asks "Also remove my data?"; `%LOCALAPPDATA%\AgentDesk` stays unless you answer Yes. A silent uninstall keeps it unless `/REMOVEDATA` is given.
- Upgrade by running a newer setup over the old one; the data is kept.

## Versions and releases

AgentDesk has one version number, `__version__` in `agentdesk/__init__.py` (semantic: `major.minor.patch`). It is
shown in the dashboard sidebar (with the commit and build time), by `AgentDesk.exe version`, in the exe's file
properties, and in the installer (`AgentDesk-Setup-x.y.z.exe`, listed in Apps & features). The app notes in its log
(`agentdesk.log`) when it starts after an upgrade, and `data/app_version.json` remembers the last version that ran.

`CHANGELOG.md` lists what changed in each version. Write new entries under `## Unreleased`; then make the release:

```
.\release.ps1                  # runs the tests, then 1.1.0 -> 1.1.1: commit "Release 1.1.1", tag v1.1.1, build the installer
.\release.ps1 -Bump minor      # new features: 1.1.0 -> 1.2.0   (-Bump major for a breaking change)
.\release.ps1 -Version 1.4.0   # an exact version (must be newer)
```

It refuses to run if the tests fail, if tracked files have uncommitted changes, if the Unreleased section is empty, or if
the tag exists. It never pushes (`git push --follow-tags` when you want to). Every release installer stays in
`dist\installer\` (`AgentDesk-Setup.exe` is always a copy of the newest), so going back is installing an older one.
Installing a newer version over an older one keeps your data (`%LOCALAPPDATA%\AgentDesk`).

**Release builds in CI.** Pushing the tag (with `--follow-tags`, as above) starts the GitHub Actions workflow
`.github/workflows/release.yml`: it checks that the tag matches `__version__`, runs the tests once (Ubuntu), then builds on
Windows (`build_installer.ps1`, Inno Setup from Chocolatey), macOS and Ubuntu 22.04 (`build_unix.sh`) and attaches
`AgentDesk-Setup-x.y.z.exe`, `AgentDesk-x.y.z-macos-<arch>.zip` and `AgentDesk-x.y.z-linux-x86_64.tar.gz` to the
GitHub Release of the tag. A missing release is created as a draft, with the notes of that version from `CHANGELOG.md`
(`python tools/release.py notes x.y.z`), and published once all three builds are attached; if a build fails it stays a
draft. To rebuild a tag, run the workflow by hand (Actions → Release → *Run workflow*, tag `vx.y.z`): existing assets
are replaced. It uses only `GITHUB_TOKEN`; nothing is signed.

## AgentDesk Server (several users)

`python -m agentdesk serve` runs the dashboard without a window (`--host`, `--port`, `--data`, `--auth-token-file`).
For several people on one machine, run the **gateway** in front of it:

```
python -m agentdesk gateway --home /srv/agentdesk user add alice --admin   # asks for the password
python -m agentdesk gateway --home /srv/agentdesk user add bob
python -m agentdesk gateway --home /srv/agentdesk                          # listens on 0.0.0.0:8080
```

Users open `http://<server>:8080`, sign in at `/login` (sign out at `/logout`) and get their own AgentDesk: the gateway
starts `python -m agentdesk serve --host 127.0.0.1 --port <free port> --data <home>/users/<name>` for that user on first
use, passes everything (API, chat, uploads, export zips, streamed answers) through to it with a per-instance secret in
`X-AgentDesk-Gateway-Token`, restarts it if it dies and stops it after `idle_stop_minutes` without requests (never while a
run, chat turn or build is going on: the gateway asks `GET /api/busy`). Instances listen on loopback only. Which instance
a request reaches comes only from the server-side session, never from anything the browser sends.

The server home (`--home`, else `AGENTDESK_SERVER_HOME`, else `~/agentdesk-server`) holds:

```
server.toml         settings (written with comments on first start): host, port, tls_cert/tls_key, allowed_hosts,
                    session_hours, session_idle_minutes, remember_days, login_max_failures, login_lockout_minutes, idle_stop_minutes,
                    run_as_users, run_as
sessions.json       live logins (hashes of the cookie values only, 0600), so a restart or update keeps people signed in;
                    "Remember me" at sign-in keeps a login remember_days (default 30) with no idle timeout
users.json          users: role (admin|user), scrypt password hash (salted), disabled, created, home, projects, accounts
users/<name>/       each user's AgentDesk data folder
audit.log           sign-ins, failed sign-ins, lockouts, user changes, instance starts/stops (JSON lines; no passwords)
instances/, logs/   per-instance secrets (0600) and instance output
```

Users: `user list | add NAME [--admin] | passwd NAME | disable NAME | enable NAME | remove NAME | role NAME admin|user |
assign NAME --project SLUG --account NAME` (`--password-stdin` reads the password from standard input). A password change,
disabling or removing a user ends that user's sessions. Sessions live in the gateway's memory (a restart signs everyone
out); the cookie is HttpOnly and SameSite=Strict (and Secure with TLS). State-changing requests must come from the
gateway's own origin or carry the session's CSRF token (`X-AgentDesk-CSRF`, from `GET /gateway/me`). After
`login_max_failures` wrong passwords for one user from one address (or many from one address) that pair is locked for
`login_lockout_minutes`.

**Admin cabinet.** Admins open `/admin` (link "Admin" in the bar the gateway adds to every page): users, per-user projects
(git URL or exported .zip), Claude accounts, instances (start / stop / restart, log tail, disk free) and the audit log.
Accounts are kept in `<server-home>/accounts.json` and written to the assigned user's `settings.toml`; an API-key account
only names the environment variable holding the key (set it where the gateway runs). Everyone changes their own password
at `/account`.

**HTTPS:** set `tls_cert` and `tls_key` (PEM files) in server.toml. Without TLS, passwords cross the LAN unencrypted.

**Separate OS accounts (optional, Linux).** Without it every instance runs as the gateway's OS user, so the agents of one
user could read another user's files on disk; the gateway itself never lets one user reach another's instance. With
`run_as_users = true` each instance runs as OS user `agentdesk-<username>`, its secret is passed on standard input:

1. Create the accounts: `sudo useradd --system --home-dir /srv/agentdesk/users/alice --shell /usr/sbin/nologin agentdesk-alice`,
   then `sudo chown -R agentdesk-alice: /srv/agentdesk/users/alice && sudo chmod 700 /srv/agentdesk/users/alice`.
2. The app folder (this repository) and Python must be readable by those accounts; each one needs its own Claude login.
3. Let the gateway's user (say `agentdesk`) start them without a password, `/etc/sudoers.d/agentdesk`:
   `agentdesk ALL=(%agentdesk-users) NOPASSWD: /usr/bin/python3 -m agentdesk serve *` (put the accounts in group
   `agentdesk-users`, or list them). The gateway runs `sudo -n -u agentdesk-<username> -- python -m agentdesk serve ...`.
4. Or set `run_as = "systemd-run"` when the gateway runs as root: it uses `systemd-run --pipe --uid=agentdesk-<username>`.

**Shared server accounts.** The admin can offer one API account to several users without giving them the key. There are
two places to define one:

- **Admin page, Accounts tab** (admin only; the "Shared accounts" section). Add, change or delete an account. The provider
  is Claude, DeepSeek or Other. The DeepSeek template fills in `base_url = "https://api.deepseek.com/anthropic"` and the
  models (`haiku` and `sonnet` = `deepseek-chat`, `opus` = `deepseek-reasoner`); you can change them. Users is a list of
  names, or everyone (`users = ["*"]`, the "all users" box). `user_limit_usd` is the daily limit per user, and
  `user_limits` overrides it for single users. The definition is saved in `<server-home>/shared-accounts.json`. The key
  is saved only in `<server-home>/secrets/<name>.key` (folder 0700, file 0600). It is write-only: never shown, returned or
  logged, and the page shows only whether a key is set.
- **`server.toml`** (`[[accounts]]`, example below; restart the gateway after editing). The admin page lists these with a
  "server.toml: read-only" badge; they can't be edited or deleted there.

A change of key, or of who may use an account, reaches a running instance only when it starts, so the page lists the
running instances to restart (**Restart these instances**).

```toml
[[accounts]]
name = "team-deepseek"
kind = "custom"
base_url = "https://api.deepseek.com/anthropic"
key_env = "TEAM_DEEPSEEK_KEY"       # the name of an environment variable of the gateway; the key is read from it,
key_file = "/etc/agentdesk/deepseek.env"   # or read it from a 0600 file with a TEAM_DEEPSEEK_KEY=... line (key_env is still its variable name)
models = { haiku = "deepseek-chat", sonnet = "deepseek-chat", opus = "deepseek-reasoner" }
strength = "standard"
users = ["alice", "bob"]            # who may use it
user_limit_usd = 5.0                # spend limit per user
user_limits = { bob = 2.0 }         # optional per-user overrides
```

The key stays on the server: for a `server.toml` account it is read from the gateway's environment or the 0600 `key_file`,
for an admin-defined one from `<server-home>/secrets/<name>.key`, and it is handed only to the allowed instances as `AGENTDESK_SHARED_KEY_<NAME>` (here `AGENTDESK_SHARED_KEY_TEAM_DEEPSEEK`). It is never shown in the
UI or the API, and never written to state files or logs. Users see only the account's name, strength, status and their
own spend. A personal account a user defined with the same name wins over the shared one. Unlike the admin-cabinet
accounts in `<server-home>/accounts.json` (which only name an environment variable and are written into one user's
`settings.toml`), shared accounts are defined once in `server.toml` and offered to every listed user. Health and spend
are shared, see `docs/SERVER.md` ("Account routing").

**DeepSeek balance.** For a DeepSeek account only the gateway asks DeepSeek's `/user/balance`, with the account's key. It
caches the answer for `balance_cache_seconds` (`server.toml`, default 300) in `<state_dir>/<name>.balance.json`, the
shared accounts' state folder (`<server-home>/shared-accounts/` by default). That file holds no key; instances read it
and never call the provider. A refresh starts in the background once the cache is older than that.

## Server (Debian, headless)

For a Debian / Ubuntu machine without a desktop (needs Python 3.11+, systemd). The `.deb` from the GitHub Release
installs the gateway of the previous section as a service, with the console tool `agentdesk-server`.

**One command** (as root, internet access to GitHub; installs apt packages, the `.deb`, the Python packages, starts the service):

```
curl -fsSL https://raw.githubusercontent.com/janmaslovitz/agentdesk/main/install-server.sh | sudo sh -s -- --admin alice
```

No GitHub from the server? Download `agentdesk-server_X.Y.Z_all.deb` from the Release on another machine, `scp` it over and run
`sudo sh install-server.sh --deb ./agentdesk-server_X.Y.Z_all.deb` (the script is in the repository; `scp` it too).

**Restricted network.** The Python packages come from pypi.org, and if it is blocked from the Yandex mirror
(`mirror.yandex.ru/pypi/web/simple/`), with retries (a mirror under load can answer a package with nothing, and pip then
prints a bogus "conflicting dependencies"; the installer simply tries again). Your own index or proxy: set `PIP_INDEX_URL` /
`PIP_PROXY` in `/etc/default/agentdesk-server` and run `sudo apt install --reinstall ./agentdesk-server_*.deb`. apt itself
needs one reachable Debian mirror (`/etc/apt/sources.list`); `https://mirror.yandex.ru/debian/` and `.../debian-security/`
work from Russian networks. The `claude` CLI is bundled in `claude-agent-sdk`: no Node.js needed. The agents need outbound
HTTPS to `api.anthropic.com`.

**Claude access: API-key account.** Keys are never stored in the cabinet, only the *name of an environment variable*:
1. Put the key in the service environment: `echo 'ANTHROPIC_API_KEY_TEAM=sk-ant-...' | sudo tee -a /etc/default/agentdesk-server`
   (the file is root-only: `sudo chmod 600 /etc/default/agentdesk-server`), then `sudo systemctl restart agentdesk-server`.
2. In `/admin` > *Claude accounts*: kind *API key*, a name (e.g. `team`), variable name `ANTHROPIC_API_KEY_TEAM`.
3. Assign the account to the users who may use it (the user's card in `/admin`, or `agentdesk-server`/gateway `gateway user assign NAME --account team`).
Only the key of an account assigned to a user reaches that user's instance. Or a subscription login instead:
`sudo -u agentdesk -H /opt/agentdesk-server/venv/lib/python3*/site-packages/claude_agent_sdk/_bundled/claude auth login`.

**Install (step by step).**

```
sudo apt install ./agentdesk-server_X.Y.Z_all.deb      # pulls python3, python3-venv, git; postinst builds /opt/agentdesk-server/venv
sudo apt install nodejs npm && sudo npm install -g @anthropic-ai/claude-code   # the claude CLI (not packaged)
sudo -u agentdesk -H claude                             # sign in once (or use API-key accounts in /admin)
```

The postinst installs the Python packages with pip (internet needed; build the package with `--bundle-wheels` on the
same distro for an offline install). Layout: program `/opt/agentdesk-server`, settings `/etc/agentdesk-server/server.toml`,
state `/var/lib/agentdesk-server` (user `agentdesk`), logs `journalctl -u agentdesk-server`. To build the package yourself:
`python3 packaging/debian/build_deb.py` (on Debian / Ubuntu, needs `dpkg-deb`) writes `dist/agentdesk-server_X.Y.Z_all.deb`.

**Init and first login.**

```
sudo agentdesk-server init                       # creates server.toml and the first admin (asks for the password)
sudo agentdesk-server init --admin alice --admin-password-file /root/pw   # unattended
sudo systemctl enable --now agentdesk-server
sudo agentdesk-server doctor                     # git, claude CLI + login, port, permissions, disk
```

Open `http://<server>:8080/`, sign in as the admin. Everything below works over SSH too:
`agentdesk-server status`, `user add NAME [--admin] | list | passwd NAME | disable NAME | enable NAME | delete NAME [--purge]`,
`config get [KEY]`, `config set host|port|idle_timeout|run_as_users|tls ...` (`config set tls CERT KEY`, `config set tls off`;
restart the service afterwards). Passwords are asked on the terminal or read from a file, never taken as arguments.

**Adding users and projects.** Add users with `agentdesk-server user add bob` or in the admin cabinet (`/admin`), which also
adds projects to a user (git URL cloned on the server, or an exported zip) and assigns Claude accounts. Each user gets an
own AgentDesk with its own data folder `/var/lib/agentdesk-server/users/<name>/`.

**Updating.** `sudo apt install ./agentdesk-server_NEW_all.deb`: settings and state are kept, the service is restarted.
Users' running instances stop with it (runs in progress are interrupted), so update when nobody is working.

**Backup.** Stop the service (or accept a slightly inconsistent copy) and copy `/var/lib/agentdesk-server` (users.json
with password hashes, project data, audit log, the Claude login in `home/`) and `/etc/agentdesk-server/server.toml`, e.g.
`sudo systemctl stop agentdesk-server && sudo tar czf agentdesk-backup.tgz /var/lib/agentdesk-server /etc/agentdesk-server && sudo systemctl start agentdesk-server`.
Keep the archive private: it holds credentials. Restore by unpacking it over the same paths.

**Security.**
- LAN only. The gateway listens on `0.0.0.0:8080` by default; never forward the port or expose the server to the public
  internet. Limit it with the firewall, e.g. `sudo ufw allow from 192.168.1.0/24 to any port 8080 proto tcp`.
- Put TLS in front: without it passwords cross the LAN in clear text. Either `agentdesk-server config set tls CERT KEY`, or
  nginx / Caddy as a reverse proxy (examples in `/usr/share/doc/agentdesk-server/`: `nginx-agentdesk.conf.example`,
  `Caddyfile.example`), then `agentdesk-server config set host 127.0.0.1` so only the proxy can reach the gateway.
- The agents run code and shell commands as the OS user `agentdesk`; all users share that account unless you enable
  `run_as_users` (see above; edit the unit with `systemctl edit agentdesk-server` and set `NoNewPrivileges=false`, since sudo
  needs it). The unit is hardened (`ProtectSystem=full`, `ProtectHome=true`, `PrivateTmp`, `NoNewPrivileges`): repositories
  outside `/var/lib/agentdesk-server` need `ReadWritePaths=` in a drop-in.
- Use strong passwords; repeated wrong passwords lock the user and address for a while (see above).

**Troubleshooting.**
- `sudo agentdesk-server doctor` first; then `journalctl -u agentdesk-server -e` and `systemctl status agentdesk-server`.
- *Packages missing / service fails to import*: the postinst could not reach PyPI. Run `sudo apt install --reinstall ./agentdesk-server_*.deb`.
- *Page does not load from another computer*: firewall, or `host` is `127.0.0.1` (`agentdesk-server config get host`);
  behind a proxy set `allowed_hosts` to the name users type.
- *"claude not found" / not signed in*: install the CLI, then `sudo -u agentdesk -H claude`; the service's `PATH` must contain it
  (`/usr/bin` or `/usr/local/bin` do).
- *Port in use*: `agentdesk-server config set port 8081` and restart.
- *Forgot the admin password*: `sudo agentdesk-server user passwd NAME`.

## Command line

```
AgentDesk.cmd projects                     (or ./agentdesk.sh …)
AgentDesk.cmd add-project NAME REPO BASE --preset rust --account default
AgentDesk.cmd status PROJECT
AgentDesk.cmd run PROJECT [TASK] [--max N] [--parallel N] [--auto]
AgentDesk.cmd graph PROJECT
AgentDesk.cmd architect PROJECT "goal ..."   (or --goal-file FILE)
AgentDesk.cmd approve PROJECT [--start] [--parallel N]
AgentDesk.cmd integrate PROJECT [--no-checks]
AgentDesk.cmd mcp
AgentDesk.cmd plan PROJECT [TASK]
AgentDesk.cmd final PROJECT TASK
AgentDesk.cmd import NAME OLD_ORCHESTRATOR_DIR
```

## Files

```
agentdesk/            the app (core.py pipeline, server.py dashboard, web/index.html)
data/settings.toml    accounts, models per tier, limits, guard
data/accounts/        usage-limit readings per account
data/logins/          separate Claude logins (subscription accounts)
data/projects/<p>/    project.toml, tasks/, reports/, notes.md, state.json, logs, worktrees/
```
