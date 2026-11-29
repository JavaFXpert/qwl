# Using QWL from an AI agent

This is how to let an AI agent (Grok Bot, Claude, or any agent that speaks the
Model Context Protocol) take a request in English and define, check, simulate
and run a quantum workload, with QWL as the step in between.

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
| The tools | `qwl mcp`, an MCP server with eight tools | this package (`src/qwl/mcp_server.py`) |
| The language card | one page that teaches the agent QWL | `qwl card`, or the `qwl_card` tool |
| The skill | the procedure and the rules the agent follows | `skill/quantum-workload/SKILL.md` |

## 1. Put the package where the agent's machine can install it

The agent's machine needs to run `qwl`. The package lives in the private
repository `github.com/JavaFXpert/qwl`. On the agent's machine:

```
pip install "qwl[ideal] @ git+https://github.com/JavaFXpert/qwl"     # define, validate, simulate
pip install "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl"       # also device simulators and IBM QPUs
```

The repository is private, so the machine doing the install needs read access
to it: a deploy key or a fine-grained token kept in that machine's secret
store, never in the command you type into a chat.

Or, with no install step, as a start command for the server:

```
uvx --from "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl" qwl mcp
```

## 2. Start the server

```
qwl mcp                    # agents can define, validate, draw, simulate and plan
qwl mcp --allow-submit     # agents can also submit to IBM QPUs, after your approval in chat
```

The server speaks MCP over standard input and output. Without `--allow-submit`
the `qwl_submit` tool refuses, whatever the agent sends, so you can try
everything else before hardware is reachable at all.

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

## 3. Grok Bot

Grok Bot runs on a cloud computer of its own and can start a stdio MCP server
there from a command. What follows is drawn from published descriptions of Grok
Bot; it has not been tried on a Bot. Treat the first run as the test.

1. **Add the server.** In chat, ask the Bot to add a *custom MCP server* named
   `qwl` with the start command from step 1 or 2 (the `uvx` form needs nothing
   installed first). Say "custom server" so it does not look for a catalog
   plugin.
2. **Add your IBM key as a secret.** Use the Bot's secret input, so the key is
   masked and stays out of the transcript, and attach it to the `qwl` server
   entry as the environment variable `QISKIT_IBM_TOKEN` (and
   `QISKIT_IBM_INSTANCE`). Never type the key into the chat.
3. **Add the skill.** Paste the whole of `skill/quantum-workload/SKILL.md`, including the header between the
   `---` lines, into the Bot's chat and ask it to save it as a skill. (Grok Bot skills are created inside the
   Bot; I found no documented way to drop the file in directly.)
4. **Set an approval rule** on the `qwl_submit` tool, so the Bot must come back
   to you before any QPU run even if it believes it has your approval.
5. **Try it without hardware first.** Start the server without
   `--allow-submit` and ask: "Make a Bell pair and measure it 1000 times on the
   simulator." You should get a histogram with only `00` and `11`, and the QWL
   document. Then switch to `--allow-submit`.

Things to know on Grok Bot: servers you add are available to every Bot on the
account, so the approval rule matters; and whether the Bot's computer can reach
`quantum.cloud.ibm.com` and `iam.cloud.ibm.com` is something the first dry run
will show.

## 4. Other agents

* **Claude Code / Grok Build and other coding agents:** copy
  `skill/quantum-workload/` into the project's skills folder and add the MCP
  configuration above. If MCP is not available, the skill's last section uses
  the `qwl` command line instead.
* **Claude in the cloud:** validation and simulation work in a default cloud
  environment. Reaching IBM needs the two IBM hosts added to the environment's
  allowed domains and the key provided as an environment variable or secret.

## The tools

| Tool | Does | Contacts IBM | Uses QPU time |
|---|---|---|---|
| `qwl_card` | Returns the language card | no | no |
| `qwl_validate` | Checks a document; errors say where and how to fix | no | no |
| `qwl_draw` | Text drawings of the circuits | no | no |
| `qwl_simulate` | Runs on a local simulator, returns the outputs | no | no |
| `qwl_plan` | What would run where; returns the `approval_code` | no | no |
| `qwl_dry_run` | IBM validates and prices the jobs | yes | no |
| `qwl_submit` | Starts the run in the background; returns a `run_id` | yes | **yes** |
| `qwl_collect` | Job IDs, progress, outputs; resume an interrupted run | only to resume | only to resume |

A document is passed as YAML text (`document`) or as a file on the server's
machine (`path`, for workloads that use their own code or files). Workloads and
runs are kept under `~/.qwl/agent` (change with `--home` or `QWL_HOME`).

## What protects you

1. **Off by default.** `qwl_submit` works only if you started the server with
   `--allow-submit`.
2. **Plan binds submit.** `qwl_submit` needs the `approval_code` that `qwl_plan`
   returned for exactly that document, inputs and backend. An agent cannot plan
   one workload and submit another.
3. **The skill's rule.** The agent is told to wait for your explicit yes.
4. **Your agent's own approval rule** on `qwl_submit`.

The second point stops a changed workload from being submitted; it does not by
itself prove a person saw the plan. That is what points 1, 3 and 4 are for, and
point 4 is the one enforced outside the model. Use it.

A workload can name Python functions and programs to run (`compute`, `launch`).
An agent that can write workloads can therefore run code on its machine, as any
agent with a terminal can. Run the server where that is acceptable.
