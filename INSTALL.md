# Installing QWL for Claude Code on the web

QWL (Quantum Workload Language) is a declarative YAML language for describing quantum workloads,
simulating them and running them on IBM Quantum computers. One cloud environment gives every Claude
Code session that uses it the QWL tools, the `quantum-workload` skill and access to your IBM Quantum
account. Claude can then write QWL workloads, simulate them for free, and, after you approve a plan,
run them on IBM quantum computers.

* **QWL MCP server** (`qwl mcp`): the `qwl_*` tools (card, validate, draw, code, plot, simulate, backends,
  plan, dry run, submit, collect, status, templates, course, course step).
* **quantum-workload skill**: teaches Claude the validate → simulate → plan → approve → submit
  workflow.
* **IBM access**: through your API key and instance, held in the cloud environment, never in the
  conversation.

This is the one installation guide for Claude Code on the web. To install QWL on your own computer,
or to use it from another agent, see [AGENTS-SETUP.md](AGENTS-SETUP.md).

## Before you start

You need:

* **An IBM Quantum Platform account**, with an API key and the CRN of the instance to run on (both from
  [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com)).
* **Access to Claude Code on the web** at [claude.ai/code](https://claude.ai/code).

We also recommend:

* **A GitHub repository** to keep your work in. Each session runs on a temporary machine, and its
  files, including your workloads and QWL's run records, are lost when the session ends. Ask Claude to
  commit and push what you want to keep. Without a repository, keep the IBM job ID of each hardware
  run: its result stays on IBM's side. Using one requires connecting GitHub to Claude Code; the
  repository needs no QWL files.

## Step 1: Create a cloud environment with IBM network access

In claude.ai/code, open a new session and click the environment menu under the message box: it is
marked with a cloud and shows the current environment, such as **Auto**. (On some screens the same
list opens from a **Choose environment** button.) Click **New environment** at the bottom of the
list. On the **Cloud** tab of the dialog:

1. Enter a **Name**.
2. If you use a repository, click **+ Add** under **Repositories** and choose it. New sessions in
   this environment then start with it.
3. Open **Network access**. It is already set to **Limited** with **Allow package managers**
   checked; leave both as they are. In **Allowed domains**, enter these nine domains, one per line:

   ```text
   quantum.cloud.ibm.com
   iam.cloud.ibm.com
   api.global-search-tagging.cloud.ibm.com
   globalcatalog.cloud.ibm.com
   www.ibm.com
   www.youtube.com
   i.ytimg.com
   github.com
   quantum-advantage-tracker.github.io
   ```

Click **Done** to return to the dialog. Keep it open for Steps 2 and 3.

## Step 2: Add the setup script

In the same dialog, open **Setup script** and paste this script into the editor. It runs when a new
session starts, before Claude Code launches. It installs QWL, the skill and the course, and gives
each checked-out repository an untracked `.mcp.json` that starts the QWL server.

```bash
#!/bin/bash
# QWL version: a branch (main) or a release tag such as v0.3.11
QWL_REF=v0.3.11
export PATH="$HOME/.local/bin:$PATH"
uv tool install "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl@$QWL_REF" || true
# Graphviz, which draws machine maps (a quantum computer's gate map or error map)
(apt-get update -qq && apt-get install -y -qq graphviz) >/dev/null 2>&1 || true
claude mcp remove --scope user qwl >/dev/null 2>&1 || true
claude mcp add --scope user qwl -- "$HOME/.local/bin/qwl" mcp --allow-submit || true
mkdir -p "$HOME/.claude/skills/quantum-workload"
curl -fsSL -o "$HOME/.claude/skills/quantum-workload/SKILL.md" \
  "https://raw.githubusercontent.com/JavaFXpert/qwl/$QWL_REF/skill/quantum-workload/SKILL.md" || true
# QWL's rules for working with you, in the instructions Claude Code reads at the start of every session
curl -fsSL -o /tmp/qwl-rules.md \
  "https://raw.githubusercontent.com/JavaFXpert/qwl/$QWL_REF/src/qwl/data/working-with-the-person.md" \
  && { grep -qx '# Working with the person (QWL)' "$HOME/.claude/CLAUDE.md" 2>/dev/null \
       || cat /tmp/qwl-rules.md >> "$HOME/.claude/CLAUDE.md"; } || true
# The course Part 1: Foundations, which Claude takes you through step by step. It is fetched from the
# repository's main branch, apart from QWL_REF, so the course can change without a new version of QWL
rm -rf /tmp/qwl-course-src
git clone -q --depth 1 --filter=blob:none --sparse https://github.com/JavaFXpert/qwl /tmp/qwl-course-src \
  && git -C /tmp/qwl-course-src sparse-checkout set courses >/dev/null 2>&1 \
  && mkdir -p "$HOME/.qwl/courses" && rm -rf "$HOME/.qwl/courses/foundations" \
  && cp -r /tmp/qwl-course-src/courses/foundations "$HOME/.qwl/courses/" || true
# Give each checked-out repository an untracked .mcp.json for the qwl server
for d in */; do
  if [ -d "$d.git" ] && [ ! -e "$d.mcp.json" ]; then
    printf '{"mcpServers":{"qwl":{"command":"%s","args":["mcp","--allow-submit"]}}}\n' "$HOME/.local/bin/qwl" > "$d.mcp.json"
    grep -qx '.mcp.json' "$d.git/info/exclude" 2>/dev/null || echo '.mcp.json' >> "$d.git/info/exclude"
  fi
done
exit 0
```

Click **Done** to return to the dialog.

<details>
<summary>About the script (nothing to do)</summary>

`--allow-submit` lets the server send jobs to quantum computers. Each job still needs a plan and
your explicit yes in the conversation.

The loop writes a `.mcp.json` into each repository and tells git to ignore it, so it is never
committed. If you change the script, keep both the loop and the `claude mcp add` lines: sessions with
a repository start QWL only from `.mcp.json`, and sessions without one only from `claude mcp add`.

The `CLAUDE.md` step adds QWL's rules for working with you (following up on runs, explaining, formatting answers)
to the instructions Claude Code reads at the start of every session, so they apply to any question in this
environment.

The course step fetches the folder of Part 1 of the course, and nothing else of the repository, into
`~/.qwl/courses`, where QWL looks for courses. It takes the course as it is on the repository's main
branch, so a correction to a lesson reaches you at your next session without a new version of QWL.

A failed step never stops a session from starting. If GitHub cannot be reached, the session starts
without QWL, and Step 4 says so.

</details>

## Step 3: Add your IBM credentials

Open **Environment variables** and add these two lines, putting your own values after the `=` signs.
QWL reads them when it contacts IBM.

```text
QISKIT_IBM_TOKEN=your-IBM-Quantum-API-key
QISKIT_IBM_INSTANCE=your-instance-CRN
```

Click **Done** to return to the dialog.

Anyone who uses this environment can see these values, so don't share it. Never paste the key into a
conversation or a workload, and if it is ever exposed, delete it in IBM Quantum Platform and create a
new one.

Click **Add environment** to save the environment.

## Step 4: Verify the setup

After you click **Add environment**, you are back at a new session with your environment selected:
its name shows in the cloud menu under the message box. In the repository menu next to it, check that
your repository is chosen, or choose **No repository** if you are not using one. Then paste this
prompt:

```text
Use your QWL MCP tools, not the command line, to call qwl_status. Report the QWL version, submit_enabled, ibm_account.usable and the installed packages. If no qwl_ tools are available, say so and stop.
```

Expect the QWL version to match `QWL_REF` in your setup script (`QWL_REF=vX.Y.Z` means version X.Y.Z),
`submit_enabled` and `ibm_account.usable` to be `true`, with both IBM variables "set and well formed",
and `qiskit-ibm-runtime` among the packages. Sometimes a new session starts without the QWL tools. If
Claude finds no qwl_ tools, click **New** in the sidebar to start another session, check
that the cloud menu shows your environment, and paste the prompt there. (Claude may suggest turning
on a QWL connector in your settings; there is none, so ignore that.) If a value is wrong, see
**Troubleshooting**.

When all of the above looks right, paste:

```text
Create a Bell state and run it on the least busy quantum computer.
```

Claude should validate and simulate it, list the backends, and show a plan with an approval code.
Nothing runs on hardware until you say yes.

## Updating QWL

Your environment keeps the QWL version its setup script names in `QWL_REF`, so it does not change by
itself. To hear about new versions, open the [QWL repository](https://github.com/JavaFXpert/qwl) on GitHub
and choose **Watch** → **Custom** → **Releases**; GitHub then emails you when one comes out. Each release
on the [releases page](https://github.com/JavaFXpert/qwl/releases) says what changed.

To update:

1. In a session in that environment, click the **⋯** after the conversation's name at the top of the
   page and choose **Edit environment**.
2. Open **Setup script** and replace the whole script with the one in Step 2 of this guide as it is
   now. It names the latest release in `QWL_REF`, and it has any step added since you set up.
   Changing only the `QWL_REF` line would leave such steps out. Click **Done**.
3. Open **Network access** and compare **Allowed domains** with the list in Step 1. Add any domain
   that is missing. Click **Done**, then save the environment.
4. Start a new session in it. Because the script changed, the setup runs again and installs the new
   version.
5. Paste the first prompt from Step 4 and check that the QWL version it reports is the new one.

Each release's notes say whether the script or the domains changed. To install a release other than
the latest, set the `QWL_REF` line to its tag (`QWL_REF=vX.Y.Z`) after replacing the script.

Change the existing environment rather than creating a new one: your IBM key and repository stay as
they are. Create a new environment only to try a new version beside the old one, or to start clean
after a broken setup.

## What protects you

Running on a quantum computer spends QPU time, so several things stand between a request and a run:

* **The approval code.** `qwl_submit` refuses a quantum computer without the code that `qwl_plan`
  gave for exactly that workload and machine.
* **The skill's rule.** Claude shows the plan and waits for your yes, once per run.
* **The session's permission mode.** In **Auto**, a separate check reviews each action before it
  runs and can refuse it.
* **A usage limit at IBM**, if your plan offers one. It is the only control that does not depend on
  Claude at all.

Your key is a variable of the session's machine, so code that Claude writes could reach IBM without
QWL. The rules are what stand in the way there. [AGENTS-SETUP.md](AGENTS-SETUP.md#what-protects-you)
has the full account.

## Which model to use

Use the latest Opus model at **Medium** or **High** effort, for simulator work and for runs on a
real quantum computer alike. Both are set in the row under the
message box, to the right of the repository menu.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| "submitting to a QPU is switched off" | The running server has no `--allow-submit` | Put the flag back in the setup script (Step 2), then start a new session |
| `submit_enabled` still `false` after a fix | The server started before the change | Start a new session; a running server is not restarted |
| `qwl_*` tools missing | The session started without the QWL server connected (this happens now and then), or the setup script failed | Click **New** in the sidebar, check that the cloud menu shows the same environment, and send the message there. If no session gets the tools, check the session's setup log. Claude can still use the `qwl` command line meanwhile: the skill falls back to it |
| IBM call blocked by the network proxy | An IBM domain is not in **Allowed domains** | Add the domain `qwl_status` names for that feature to **Allowed domains** (Step 1) |
| Account or credentials error | Variable missing or malformed | Ask Claude for `qwl_status`; fix the value in **Environment variables** yourself (Step 3; reach it through **⋯** → **Edit environment** at the top of a session). [When IBM rejects the credentials](AGENTS-SETUP.md#when-ibm-rejects-the-credentials) lists the cases |
| `qwl_dry_run` unavailable | IBM offers dry runs on some plans only, never in session mode | Skip it; the plan still validates against the machine |

## Where next

* **Take the course with Claude as your companion (experimental).** In a session in this environment, say
  `Start the Foundations course`. Claude takes you through it one step at a time: you ask for each
  circuit, predict what it will do, and see it run. Your place is kept for as long as the session
  lasts. In a later session, say where you are, such as `Continue the Foundations course from
  lesson 2`, and that lesson begins. The same words take a lesson again.
  Part 1 has six lessons, each about fifteen minutes. The companion is unfinished: it can drop or sum up
  parts of a lesson, and its later lessons are new. [courses/](courses/README.md) says where it stands.
* [The course](tutorials/README.md), to read: quantum computing from the first qubit, one request to
  Claude at a time.
* [TUTORIAL.md](TUTORIAL.md): the QWL language itself, for people who want to write it by hand.
* [AGENTS-SETUP.md](AGENTS-SETUP.md): QWL on your own computer or from another agent, the tools in
  full, and what protects you.
