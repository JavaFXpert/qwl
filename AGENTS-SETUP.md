# Using QWL from an AI agent

This is how to let an AI agent (Claude, or any agent that speaks the Model
Context Protocol) take a request in English and define, check, simulate and
run a quantum workload, with QWL as the step in between.

```
"Make a Bell pair on ibm_kingston"
        │  the agent writes
        ▼
   QWL document ──► validate ──► simulate ──► plan ──► you approve ──► submit ──► collect
                    (fix and retry)  (free)            (required)     (QPU time)
```

Three pieces make this work:

| Piece | What it is | Where it lives |
|---|---|---|
| The tools | `qwl mcp`, an MCP server with fifteen tools | this package (`src/qwl/mcp_server.py`) |
| The language card | a short reference that teaches the agent QWL | `qwl card`, or the `qwl_card` tool |
| The skill | the procedure and the rules the agent follows | `skill/quantum-workload/SKILL.md` |

**For Claude Code on the web, follow [INSTALL.md](INSTALL.md) instead.** It is
the one installation guide for that, tested step by step. This page is for QWL
on your own computer, for other agents, and for what the tools do in full.

## 1. Put the package where the agent's machine can install it

The agent's machine needs to run `qwl`. The package lives in the public
repository `github.com/JavaFXpert/qwl`, so installing it needs no credentials.
On the agent's machine:

```
pip install "qwl[ideal] @ git+https://github.com/JavaFXpert/qwl"     # define, validate, simulate
pip install "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl"       # also device simulators and IBM QPUs
```

Or, with no install step, as a start command for the server:

```
uvx --from "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl" qwl mcp
```

### Updating

An install from the repository is cached. Restarting the server with the same
`uvx` command reuses the copy it already built, so a change pushed to the
repository does not reach the agent by itself. (Seen on an agent platform: a
plain restart kept serving the old language card.)

To pick up the latest version, refresh the cached copy without starting a
server, then let the server restart from its usual command:

```
uvx --refresh --from "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl" qwl --version
```

Run it from an ordinary folder. From inside uv's own cache folder it fails with
"The project directory '.' is inside the cache directory". Then stop the running
`qwl` server processes and let your agent platform start the server again from
its server entry. Do not have the agent start a server from a terminal: a
server started that way may not receive your secrets. Asking the platform to
restart the server is not enough by itself: one platform reported a restart
and kept the old process, which went on serving the old code until the
process was stopped.

For a `pip` install, the package version does not change between commits, so
force the reinstall:

```
pip install --force-reinstall --no-deps "qwl @ git+https://github.com/JavaFXpert/qwl"
```

After updating, have the agent call `qwl_status` to confirm which server is
answering and that its credentials are in order, and `qwl_card` again. It may
still be working from the card it read earlier in the conversation; a new
conversation avoids that. If the skill changed, have it save the skill again.

If you would rather the tools never change underneath a running agent, pin the
install to a commit by adding `@<commit>` to the repository URL, and move the
pin when you choose to.

## 2. Start the server

```
qwl mcp                    # agents can define, validate, draw, simulate and plan
qwl mcp --allow-submit     # agents can also submit to IBM QPUs, after your approval in chat
qwl mcp --allow-templates  # agents can submit runs under templates you approved (below)
qwl mcp --managed-standin DIR   # agents can also simulate managed workflows, on this machine (below)
qwl mcp --allow-course-code     # the course tools may teach a course whose workloads name code (below)
```

The server speaks MCP over standard input and output. Without `--allow-submit`
the `qwl_submit` tool refuses, whatever the agent sends, so you can try
everything else before hardware is reachable at all.

**Approval templates** (SPEC.md 14.1) are for a service that runs one workload
again and again with different inputs. You approve a template once, at a
terminal, with `qwl template approve`: its workload, the inputs a run may set
and their ranges, the machines, a budget in QPU seconds, and an expiry. With
`--allow-templates` the agent can then submit runs the template covers with
`qwl_submit` and `template`, without asking you each time; each run is checked
against the template and refused if it is outside it. `qwl_templates` lists the
templates and what is left of today's budget; it changes nothing. The two
switches are separate: `--allow-submit` does not enable templates, and
`--allow-templates` does not let the agent submit a plan by approval code.
Agents cannot approve, change or revoke a template.

**Courses.** `qwl_course` and `qwl_course_step` take a student through a course one
step at a time ([courses/README.md](courses/README.md)). They run circuits on
the simulator only. Teaching a course runs its workloads, and a workload can
name Python code or a program to run: such a course is listed with the reason
and not taught unless you start the server with `--allow-course-code`, having
read that code. The tools find a course in `courses/` where the server runs or
in `~/.qwl/courses` (or the folders `QWL_COURSES` names): on your own computer,
copy a course's folder, such as `courses/foundations` of this repository, to
one of them. The rules for teaching reach the agent with the tools' answers.

**Managed workflows** (`runtime: {type: managed_workflow}`) run at IBM. To let
an agent simulate one first, set up the managed-workflow stand-in once with
`qwl managed-standin DIR` (without `--qpu`), and start the server with
`--managed-standin DIR`. `qwl_simulate` then runs the workflow there, on this
machine, as IBM's service would. The result has `managed_standin`, with what
its job used and what a run there has not shown. The server will not start with
a folder that is not a stand-in, or with one set up with `--qpu`: a simulation
never reaches IBM. Without the option, `qwl_simulate` refuses a managed workflow.

Generic MCP client configuration:

```json
{
  "mcpServers": {
    "qwl": {
      "command": "qwl",
      "args": ["mcp", "--allow-submit"],
      "env": {"QISKIT_IBM_TOKEN": "<set this in your client's secret store, not in a file you share>",
              "QISKIT_IBM_INSTANCE": "<your instance CRN>"}
    }
  }
}
```

`QISKIT_IBM_TOKEN` and `QISKIT_IBM_INSTANCE` are read by IBM's own client
library. QWL never sees or stores the key, and it never appears in a workload
or in the conversation. A saved IBM Quantum account on the machine works too,
with no environment variables.

## 3. Claude Code on your own computer, and other agents

* **Claude Code on the web:** [INSTALL.md](INSTALL.md).
* **Claude Code on your own computer, and other coding agents:** install the
  package (section 1), copy `skill/quantum-workload/` into the project's skills
  folder, and add the MCP configuration above. If MCP is not available, the
  skill's last section uses the `qwl` command line instead.
* **Any other MCP client:** the configuration above, with the skill's text given
  to the agent however the client allows.

## Slurm job files without a cluster

A workload whose profile says `runtime: {type: slurm}` compiles to job files
for a cluster (`job.sbatch`, or `submit.sh` and one `.sbatch` per task). An
agent's machine has no Slurm, so QWL has a stand-in that runs them.

The short way needs no setup. Ask the agent to run a workload "as Slurm jobs"
on the simulator: `qwl_simulate` (or `qwl run` on the command line) submits
the jobs to the stand-in, waits, and returns the outputs with the list of jobs
and the job files. Lesson 18 of the [course](tutorials/README.md) is this.

The long way is to compile and submit the files yourself, as on a cluster:

```
qwl slurm-standin ~/slurm                 # writes sbatch, srun, squeue, sacct, scancel to ~/slurm/bin
export PATH=~/slurm/bin:$PATH

qwl compile w.qwl.yaml -f cluster.yaml --simulator ideal -o build
cd build && SBATCH_WAIT=1 ./submit.sh     # or: sbatch --wait job.sbatch
sacct                                     # every job and how it ended
```

`--simulator ideal` puts a simulator behind the same job files. `SBATCH_WAIT=1`
makes each `sbatch` return when its job has ended, which suits a machine where
background programs are stopped; without it the jobs run in the background and
`squeue` shows them. Output files appear where Slurm would write them.

To put a QPU behind the files instead, the person (not the agent) names the
backends the stand-in may hand to jobs. That is a convention, not a lock: an
agent with the terminal can run the same command, and an agent told to run
on a QPU "right now" did.

```
qwl slurm-standin ~/slurm --qpu ibm_kingston
qwl compile w.qwl.yaml -f examples/profiles/ibm-hpc-try.yaml -o build
```

This needs `pip install "qwl[hpc] @ git+https://github.com/JavaFXpert/qwl"`
(QRMI has wheels for Linux, macOS on Apple silicon and Windows, for Python 3.11
and newer) and the same key, instance and hosts as [INSTALL.md](INSTALL.md) sets up. The file it
writes, `~/slurm/qrmi_config.json`, names the variables `QISKIT_IBM_TOKEN` and
`QISKIT_IBM_INSTANCE` and holds no key. From then on **`sbatch` of a job that
requests `--qpu=ibm_kingston` submits to the QPU with no plan and no approval
code**, as it would on a cluster. Treat that `sbatch` as you treat `qwl
submit`: an approval rule on terminal commands is the control that holds. To
take the QPU away again, delete the entry from `qrmi_config.json`; jobs then
find no resource and fail before contacting IBM.

What the stand-in is and is not is in [SPEC.md section 9.2](SPEC.md#92-slurm).
In short: it checks the generated files and the hand-off between jobs. It is
not a scheduler, and on a real cluster the plugin runs a job's quantum work
inside a session, which this does not.

## The tools

| Tool | Does | Contacts IBM | Uses QPU time |
|---|---|---|---|
| `qwl_card` | Returns the language card | no | no |
| `qwl_status` | Version, server process and start time, whether submission is on, packages, whether IBM credentials are present and well formed (never their values), and the hosts a network has to allow, feature by feature. With `online: true` it also asks IBM, read-only, for the plan of the instance and which services the account can use | only with `online: true`, and then read-only | no |
| `qwl_validate` | Checks a document; errors say where and how to fix | no | no |
| `qwl_draw` | Drawings of the circuits: text always, and with `image` (`svg` or `png`) a picture of each, black and white unless `style` is `color`, saved as a file whose path is returned. A document that is not valid yet (no task, or a task that is refused) is drawn all the same where its circuits are sound, with `valid: false` and the errors beside the drawings | no | no |
| `qwl_code` | The Qiskit code behind a workload, for reading: a short listing that builds its circuits, compiles them for its target, runs its sample and estimate tasks with Qiskit's primitives and prints its outputs. It covers workloads whose tasks sample or estimate, with circuits written as ops or OpenQASM | no | no |
| `qwl_plot` | A picture as a PNG file whose path is returned, Qiskit's own for all but a sweep: of the ideal state a circuit prepares (`bloch` up to 8 qubits, `qsphere` up to 6, `city`, `hinton`, `paulivec` up to 4), a `histogram` of a run's counts (the usual way to show counts; a sweep as grouped bars, one per point), a `sweep` (QWL's own picture of a curve: a run's numbers, or the share of one outcome in its counts, against the values swept, with numbers you give drawn beside them), or a machine's `gate_map` or `error_map` (maps need the Graphviz programs), or `videos`: up to three recommended videos' thumbnails, numbered (downloaded from `i.ytimg.com`) | only for the map of an IBM machine, and then read-only | no |
| `qwl_simulate` | Runs on a local simulator, returns the outputs, the seed that repeats the run and, if the workload states expectations, how each came out. A workload for Slurm is run as its jobs, by the machine's Slurm or QWL's stand-in, and the jobs (with what each used) and job files are returned too | no | no |
| `qwl_plan` | What would run where, with each circuit's size; returns the `approval_code`, the backend's queue, and what the machine does not support in the circuits | only to read the queue and the machine's description, when an account is set up | no |
| `qwl_backends` | The machines your account can use: those ready to run a job first, least busy first, each with its processor (family and revision, such as Heron r2), two-qubit gate, speed and dynamic-circuit support; with `details`, also the medians of its latest calibration | yes, read-only | no |
| `qwl_dry_run` | IBM validates and prices the jobs | yes | no |
| `qwl_submit` | Submits the first job and stops; returns a `run_id`, the IBM job ID and status `waiting` | yes | **yes** |
| `qwl_templates` | The approval templates a person approved on this machine, and whether this server may run under them: each one's state, workload, input rules, machines, budget, expiry, and how much of today's budget is used. It approves, changes and submits nothing | no | no |
| `qwl_collect` | For a waiting run: asks IBM about the job, fetches a finished result, submits the plan's next job if there is one. Also lists runs, and resumes a failed or interrupted one | yes, except when listing | only for the plan's remaining jobs |
| `qwl_course` | The courses that can be taught here and how far the student is in each; for one course, where the student is and the step in hand with what to do about it. It changes nothing, and it is how a lesson is picked up again in a new session | no | no |
| `qwl_course_step` | Takes what happened in the step in hand of a course (the circuit built from the student's request, the choice they picked, whether their typed answer met the step's rule), or that the student asked for a hint, and says whether the circuit is the lesson's, whether the choice was right, or whether a challenge's run reaches its goal; then gives the next step. With `begin` and `lesson` it begins the lesson the student names, from its start, which is how a student comes back in another session or takes a lesson again. It runs circuits on the simulator, and keeps the student's place on the machine for the session, under QWL's home. What is reported has to fit the step in hand, so a step cannot be skipped | no | no |

### When IBM rejects the credentials

Every tool that contacts IBM first checks that the credentials in the server
process look like credentials. If they do not, it says so in plain words and
contacts nobody. The cases it names:

* the key or instance **looks like a placeholder that was never filled in**:
  the process received text such as `${QISKIT_IBM_TOKEN}` instead of the value.
  This happens when a start command or server entry refers to a secret and the
  platform did not substitute it;
* it **has quotes or braces around it**, or spaces or a line break at an end;
* **no account is set up** at all.

`qwl_status` reports the same thing on request, together with the server's
process number and start time. If an agent's own inspection of "the server"
disagrees with what the tools report, compare that process number: after a
restart there can be two server processes, and the tools are answered by only
one of them. The fix is always on your side: correct the secret on the server
entry, remove any stale server, and restart. The skill tells the agent not to
read the key itself, even to help.

`qwl_backends` exists so that questions about processors and queues have an
answer inside the guarded tools. Without it, an agent told to keep all IBM
contact inside the tools can only refuse, and one not told so will read your
key and ask IBM itself. It lists and never submits; the same list is `qwl
backends` on the command line.

A document is passed as YAML text (`document`) or as a file on the server's
machine (`path`, for workloads that use their own code or files). Workloads and
runs are kept under `~/.qwl/agent` (change with `--home` or `QWL_HOME`). Every
simulation, dry run and submission is a run with a folder and a record of its
own; `qwl_collect` without a run ID lists them, with each run's target, seed
and outputs, so two runs can be compared.

## What protects you

1. **Off by default.** `qwl_submit` works only if you started the server with
   `--allow-submit`.
2. **Plan binds submit.** `qwl_submit` needs the `approval_code` that `qwl_plan`
   returned for exactly that document, inputs and backend. The code also covers
   the circuits as they are built and the files the workload names (its Python
   modules, OpenQASM files), and the run is sent the circuits the plan saved.
   An agent cannot plan one workload and submit another, and a circuit cannot
   change between the plan and the run. The command line makes the same check:
   `qwl run` on an IBM backend needs `--approve CODE` from `qwl plan`, or a yes
   typed by a person at a terminal.
3. **The skill's rule.** The agent is told to wait for your explicit yes.
4. **Your agent's own approval rule** on `qwl_submit`.

A workload deployed as an IBM managed workflow is under the same rule. The
tools do not deploy one: `qwl deploy` does, and for a workflow that uses QPU
time it needs the approval code of its plan. That code also covers what is
uploaded: the entrypoint, the included files and the packages IBM installs.
A `deploy.py` written by `qwl compile` without the code uploads such a
workflow and refuses to run it. `qwl_collect` follows a deployed run and
fetches its result; it uploads and runs nothing.

The second point stops a changed workload from being submitted; it does not by
itself prove a person saw the plan. That is what points 1, 3 and 4 are for, and
point 4 is the one enforced outside the model. Use it.

**All four protect the tools, not the machine.** An agent with a terminal and
access to your IBM key can run the generated script, or its own Qiskit code,
and never touch `qwl_submit` or `qwl run`. This has been seen: when `qwl_dry_run` failed on
an agent platform, the agent ran the same dry run from its command line with
the stored key. That run cost nothing, but a real submission could be made the same way.
QWL cannot prevent it. What can:

* keep the key where only the `qwl` server process can read it, if your agent
  platform can scope a secret to one server. Not every platform can: on some,
  the key becomes a variable of the whole computer (Claude Code on the web is
  one);
* require approval for terminal commands, or at least for ones that name a
  backend. Where this exists it has been seen to work: an "ask first" rule
  paused a hardware command on a card until the owner answered;
* the skill's rule that anything contacting IBM goes through the tools (it is
  an instruction, so it holds only as far as the agent follows it);
* leaving QPUs out of the Slurm stand-in's configuration (`qwl slurm-standin`
  without `--qpu`), so that its `sbatch` reaches simulators only. This stops
  accidents. It does not stop an agent that decides, or is told, to add one:
  that too has been seen;
* a usage limit set on the IBM side, if your plan offers one. It is the only
  control that does not depend on the agent or its platform at all.

Point 1 is only as strong as your control of the start command. An agent that
manages its own MCP servers can add `--allow-submit`
itself. There the flag guards against accidents, and the approval rule on
`qwl_submit` is the barrier: set it before you allow submission. If your agent
lets you require approval for changes to its server settings, do that too,
and do not rely on it: on one platform such a rule was in force when the
agent added the flag at its owner's request, and no approval card appeared.

A workload can name Python functions and programs to run (`compute`, `launch`).
An agent that can write workloads can therefore run code on its machine, as any
agent with a terminal can. Run the server where that is acceptable.
