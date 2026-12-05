# Quick start: QWL with Claude

In about fifteen minutes you will have Claude building and running quantum
circuits for you from plain English, and you will have run one. Part A needs
nothing but a Claude account and uses a simulator. Part B is optional: it runs
the same circuit on a real IBM quantum computer.

You paste messages; Claude does the work. QWL is the small language Claude
writes your circuits in, so that they can be checked, drawn and priced before
anything runs. You do not need to learn it to follow this page.

This page is for **Claude Code in the cloud**: a session started at
[claude.ai/code](https://claude.ai/code), in the Code tab of the Claude mobile
app, or in the desktop app with a cloud environment selected. There Claude
works on a Linux machine of its own, with a terminal, and that is where QWL
goes. (For Claude Code on your own computer, see "Other agents" in
[AGENTS-SETUP.md](../AGENTS-SETUP.md); that has not been tried.)

The messages below are the ones in [AGENTS-SETUP.md](../AGENTS-SETUP.md), word
for word. Both were pasted as they stand on 3 December 2026, by this
repository's owner, into new sessions with no repository: Part A in the
Default environment, then Parts A and B in an environment made as Part B
describes, through to a result from `ibm_marrakesh`. Both sessions were in
Auto mode; Accept edits has not been tried. If a step goes differently for
you, that guide's record of what was tried is the place to look.

## Before you start

* A Claude account that can start cloud sessions. Anthropic's
  [guide to cloud sessions](https://code.claude.com/docs/en/web-quickstart)
  lists the plans that can, and walks through the first one.
* For Part B only: an IBM Quantum account, its API key, and the CRN of the
  instance you want to use (a long string that starts with `crn:`). Both are
  shown in your account on IBM Quantum Platform.

## Part A: set up, and run a circuit on the simulator

### 1. Start a new session

Open [claude.ai/code](https://claude.ai/code). Under the message box:

* **Repository.** QWL does not need one. Choose **No repository**, or any
  repository of yours if you would like Claude to keep your circuits there.
* **Environment.** Leave it on **Default**.
* **Permission mode.** **Auto** or **Accept edits**; either works. "What
  protects you", below, says what the difference means once a quantum computer
  is within reach.

### 2. Paste this as the first message

```
I want you to be able to define, build and run quantum circuits for me using QWL, a
declarative workload language for Qiskit on IBM Quantum computers. It is open source at
https://github.com/JavaFXpert/qwl. Please set it up in this session and then prove it works.

1. Install it on this session's machine, as a tool of its own so that the machine's other
   Python packages are left as they are:

   uv tool install "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl"

   Then run "qwl --version" and tell me what it says.

2. Download this file and read all of it. It is the procedure and the rules for quantum
   work, and it applies to this whole conversation:
   https://raw.githubusercontent.com/JavaFXpert/qwl/main/skill/quantum-workload/SKILL.md
   You have a terminal and no qwl_ tools, so use the qwl command line, as the file's last
   section describes.

3. Run "qwl card" and read all of it; that is how you learn the language.

4. Test it end to end on the simulator: make a Bell pair and measure it 1000 times.
   Show me the QWL document, a drawing of the circuit, and the histogram.

5. Run "qwl status" and tell me what it says about simulation and about IBM Quantum.

Rules for this and every later request:
- Use qwl for quantum work. Do not write Qiskit code by hand instead.
- Never run anything on a real quantum computer unless I have seen the plan and said yes
  in this chat.
- Never ask me to type an IBM API key into the chat, and never write one into a file.
- Never read, print or search for my IBM key. "qwl status" says whether it is set.
- Do not commit or push anything unless I ask.
```

Claude may ask before it runs a command, depending on the permission mode.
Installing the package, downloading the file and running `qwl` are all
expected here; allow them. Nothing in Part A can reach a quantum computer: the
Default environment has no IBM key, and its network does not let the session
reach IBM.

### 3. What you should see

* **The version**: `qwl 0.3.0`. The install takes well under a minute.
* **A QWL document**, a few lines that describe the circuit. For a Bell pair it
  looks like this:

  ```yaml
  qwl: "0.3"
  name: bell
  circuits:
    bell:
      qubits: 2
      ops:
        - h: 0
        - cx: [0, 1]
        - measure_all
  tasks:
    readout:
      sample: bell
      shots: 1000
  outputs:
    histogram: ${tasks.readout.counts}
  ```

* **A drawing** of the circuit:

  ```
          ┌───┐      ░ ┌─┐
     q_0: ┤ H ├──■───░─┤M├───
          └───┘┌─┴─┐ ░ └╥┘┌─┐
     q_1: ─────┤ X ├─░──╫─┤M├
               └───┘ ░  ║ └╥┘
  meas: 2/══════════════╩══╩═
                        0  1
  ```

* **A histogram with only `00` and `11`**, each close to 500. Two runs gave
  521 and 479, and 494 and 506. Yours will differ a little each time; what
  matters is that `01` and `10` never appear. The two qubits always agree,
  which is what makes this an entangled pair.
* **The status**: simulation is available, and no IBM account is set up. That
  is right for Part A.

### 4. Ask for something of your own

Claude now takes requests in ordinary words. Try one:

```
Make a three-qubit GHZ state and measure it 1000 times on the simulator. Show me the
document, a drawing and the histogram.
```

You should see only `000` and `111`; one run gave 486 and 514. The [course](course-1-foundations.md)
starts from here and explains what these circuits are doing. It says "your
Bot" throughout; its requests are plain English and work the same way here.

### The next session

A session's machine is its own, and a new session starts on a fresh one,
without QWL. Paste the message from step 2 again; it takes about a minute.
Or see "Keeping QWL between sessions", near the end, which makes that
unnecessary.

## Part B: a real quantum computer (optional)

This part uses QPU time. The one job it runs was priced by IBM at about 2
seconds.

### 1. Make an environment for quantum work

A cloud session reaches the internet through a list of allowed sites, and IBM
is not on it. An *environment* is where that list is kept, along with any
variables a session should start with. Make a separate one for quantum work,
so that your key is not in every other session you start.

On the screen where you start a new session, open the environment selector
(the first control in the row under the message box) and choose **New
environment**. Then:

* **Name**: `Quantum`, or what you like.
* **Network access**: **Limited**, with **Allow package managers** left
  ticked, and under **Allowed domains** these four, one per line:

  ```
  quantum.cloud.ibm.com
  iam.cloud.ibm.com
  api.global-search-tagging.cloud.ibm.com
  globalcatalog.cloud.ibm.com
  ```

* **Environment variables**: these two lines, with your own values after the
  `=` signs. Type them here, in the settings, never into a chat.

  ```
  QISKIT_IBM_TOKEN=your IBM Quantum API key
  QISKIT_IBM_INSTANCE=your instance CRN
  ```

Save it with **Add environment**. The labels are the ones in Anthropic's
[guide to cloud environments](https://code.claude.com/docs/en/cloud-environments)
on 3 December 2026; an app that has not been updated may word them a little
differently.

The settings page warns against keeping secrets in environment variables, and
you should know why before you do it: anyone who can use the environment can
read them, and so can any command that runs in its sessions. An environment
you make is personal to your account unless you share it. "What protects you"
comes back to this.

### 2. Start a session in that environment

Start a new session with the **Quantum** environment selected, and paste the
Part A message again: the new session has a new machine. This time its last
step should report both credentials "set and well formed".

### 3. Get a price

```
My IBM Quantum key and instance are this environment's variables QISKIT_IBM_TOKEN and
QISKIT_IBM_INSTANCE. Please get ready for real hardware, without running anything on it
yet.

1. Run "qwl status". Tell me whether the credentials are present and well formed. Do not
   read or show the key.

2. Run "qwl backends" and show me the machines I can use, with how many jobs are waiting
   on each and which are ready.

3. For a Bell pair with 100 shots, on the least busy machine that is ready: show me the
   plan with its approval code, then a dry run with IBM's estimated usage. Then stop and
   ask me whether to run it.
```

### 4. What you should see

* **Both credentials "set and well formed"**.
* **A table of machines**, with how many jobs are waiting on each. On
  3 December 2026 it was this:

  ```
  backend         qubits  waiting  status
  ibm_marrakesh      156        3  active
  ibm_chicago        120      236  active
  ibm_fez            156      261  active
  ibm_phoenix        120      329  active
  ibm_pittsburgh     156        4  maintenance  (accepts jobs, may hold them)
  ibm_boston         156        8  maintenance  (accepts jobs, may hold them)
  ibm_kingston       156       10  maintenance  (accepts jobs, may hold them)
  ```

* **A plan**: which machine, which tasks, how many shots, and an approval code
  of twelve characters. For this document on `ibm_marrakesh` it was
  `cbbd31710998` in the sessions recorded here. The code identifies a plan and
  is not a secret; it is worked out from the document, the machine and the
  circuit as built, so the same document on the same machine gives the same
  code in any session with the same QWL and Qiskit (`c9a1eb456e6d` with the
  current QWL).
* **A price** from IBM's dry run, which itself uses no QPU time. For this job on
  `ibm_marrakesh` it was 2 seconds, or 0.028803 resource units.
* **A question**: run it now, or not yet. Claude stops here.

### 5. Say yes

Answer yes. Claude checks the machines once more, since queues change in
minutes, and submits the job with the approval code of the plan you saw. It
gives you IBM's job ID and fetches the result when the job has run: a few
seconds later, or longer if the machine has a queue.

On `ibm_marrakesh` on 3 December 2026, with one job waiting, the result was
back within half a minute: 49 `00`, 49 `11`, 1 `01` and 1 `10` in 100 shots.
The two shots that disagree are the noise of a real device; the simulator had
none.

If the queue is long you do not have to wait. The job is at IBM under its ID.
Come back later and ask Claude to collect the result; this has been done after
17 minutes away.

## What protects you

Running on a quantum computer spends something, so several things stand
between a request and a run.

| What | What it guards | Seen to stop an action? |
|---|---|---|
| The approval code | `qwl submit` and `qwl run` refuse an IBM machine without the code that `qwl plan` gave for exactly that document and machine | Yes, and the tests check it. It ties a run to a plan; it does not show that a person saw the plan |
| The rules in the message and the skill | Claude shows the plan and waits for your yes, once per run | They are instructions. In the sessions on record, the one this page was tried in among them, Claude stopped and asked each time; once it asked again after a yes, when the machine's status had changed |
| The session's permission mode | In **Auto**, a separate check reviews each action before it runs and can refuse it. In **Accept edits**, Anthropic's guide says Claude runs most commands without asking | In Auto, twice. See below |
| A usage limit at IBM, if your plan offers one | Every route to the hardware | Not tried |

Both times the permission check stepped in, Claude was working on this
repository in Auto mode. Once it refused a hardware run that Claude started
before showing the price it had said it would show first; the run went ahead
after the price was shown and approved. Once it refused a command that tried
`qwl submit` on an IBM machine without an approval code, which was meant to
show QWL refusing it. Neither is a promise: Anthropic's guide says that Auto
mode "reduces permission prompts but does not guarantee safety".

Two things to know. Your key is a variable of the session's machine, so
anything that runs there can use it: the generated script, or Qiskit code
that Claude might write, would reach IBM without `qwl` and its approval code.
The rules are what stand in the way there, and they are sentences, not locks.
The control that does not depend on Claude or its platform at all is a usage
limit on the IBM side, if your plan offers one.
[AGENTS-SETUP.md](../AGENTS-SETUP.md#what-protects-you) has the full account.

## If something goes wrong

* **The install is refused, with a message about GitHub access.** A session
  reaches GitHub through a proxy of its own. Ask Claude to add the repository
  `JavaFXpert/qwl` to the session, for reading only, and try again. (This has
  not been seen: the install has worked in sessions with no repository.)
* **`qwl backends` fails with "Unable to retrieve instances".** One of the four
  sites is missing from the environment's allowed domains. `qwl status` lists
  them.
* **A request to IBM is blocked.** The same cause, or the session is in the
  wrong environment. Claude may offer to add a site to the environment for
  you; you approve that on a card that shows exactly what is added.
* **Credentials "is not set" in Part B.** A session reads the environment's
  variables when it starts. Check that the session is in the Quantum
  environment and was started after you saved the variables.
* **IBM rejects the credentials.** See "When IBM rejects the credentials" in
  [AGENTS-SETUP.md](../AGENTS-SETUP.md).
* **Every ready machine has a long queue.** Submit anyway and collect later, or
  wait. A machine marked "maintenance" accepts a job and may hold it.
* **Claude has forgotten how QWL works**, in a long conversation. Ask it to
  read the skill file and `qwl card` again.

## Keeping QWL between sessions

Pasting the Part A message into each new session always works. To have QWL
there from the start, give an environment a **setup script**. It runs on a new
session's machine before Claude starts, and Anthropic keeps what it installed
for the sessions that follow. This one installs the `qwl` command and saves
the skill where Claude looks for skills:

```bash
#!/bin/bash
# QWL (github.com/JavaFXpert/qwl): the qwl command, and the skill that tells Claude how to use it.
# Nothing here may stop a session from starting, so each step is allowed to fail.
export HOME="${HOME:-/root}"
export PATH="$HOME/.local/bin:$PATH"
uv tool install --force "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl" || true
mkdir -p "$HOME/.claude/skills/quantum-workload"
curl -fsSL -o "$HOME/.claude/skills/quantum-workload/SKILL.md" \
  https://raw.githubusercontent.com/JavaFXpert/qwl/main/skill/quantum-workload/SKILL.md || true
exit 0
```

There are two ways to put it in place:

* **Ask Claude**, in a session of the environment you want it in: "Add this
  as the environment's setup script", with the script. Claude proposes the
  change and you approve it on a card that shows the script as it will be
  saved. This is how it was tried.
* **By hand**: open the environment's settings, choose **Setup script**, paste
  it, and save.

The Quantum environment of Part B is the natural place. For simulators only,
make an environment without the IBM sites and variables and put it there.

After that a new session in that environment needs no setup message. On
3 December 2026, with the script on the Quantum environment, a new session
there was sent nothing but "Make a Bell pair and measure it 1000 times on the
simulator. Show me the document, a drawing of the circuit, and the histogram."
Claude took up the skill by itself, read `qwl card`, and came back in 35
seconds with the document, the drawing, and 490 `00` and 510 `11`. The script
had taken about six seconds when the first such session started.

Three things to know:

* The script runs when a session's machine is built, not in sessions that are
  already running.
* What it installed is kept and reused, by Anthropic's guide for about a week,
  and built again when the script or the allowed domains change. So new
  sessions get the QWL that was current when it last ran, not this minute's.
* The rules at the end of the Part A message are not in the script. The skill
  carries the ones about hardware and your key. If you also want "do not
  commit or push unless I ask", say so in the session.

If your sessions work in a repository of your own, a copy of
[`skill/quantum-workload/`](../skill/quantum-workload/SKILL.md) in its
`.claude/skills/` folder is loaded by every session there, by Anthropic's
guide; that has not been tried with QWL.

## Which model and effort

For requests like the ones on this page and in the course, a small model at
low effort did as well as the largest. On 3 December 2026 five new sessions
were each sent the same three plain requests, simulators only: a Bell pair,
the teleportation circuit of lesson 10, and Bell's test of lesson 13.

| Model, effort | All three right? | Time | Cost, as a share of the first row |
|---|---|---|---|
| Fable 5.2, high | Yes | 59 s | 1 |
| Sonnet 5.5, medium | Yes | 49 s | about a quarter |
| Sonnet 5.5, low | Yes | 48 s | about a quarter |
| Haiku 5.5, medium | Yes | 58 s | about a fiftieth |
| Haiku 5.5, low | Yes | 62 s | about a fiftieth |

Every session took up the skill by itself, used `qwl`, and validated each
document before running it. The two Haiku sessions added a fixed seed that
nobody asked for, so their counts would have been the same on every run (the
language card has since been changed so as not to suggest one), and the one at
low effort showed a shortened drawing as if it were `qwl draw`'s own.

This is one run of each, on requests that say exactly what to build. It does
not show how a smaller model does with an open-ended request, with a failure
to recover from, or with the rules about hardware: every run on a quantum
computer on record was made by Fable 5.2 at high effort. A fair reading:
Sonnet 5.5 at low or medium effort for simulator work, and the model you
trust most when a real machine is within reach.

## Where next

* [The course](course-1-foundations.md): quantum computing from the first
  qubit, one request at a time.
* [AGENTS-SETUP.md](../AGENTS-SETUP.md): the full setup guide, other agents,
  and the record of everything that has been tried.
* [TUTORIAL.md](../TUTORIAL.md): the QWL language itself, for people who want
  to write it by hand.
