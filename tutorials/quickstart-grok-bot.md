# Quick start: QWL on a Grok Bot

In about fifteen minutes you will have a Grok Bot that can build and run
quantum circuits for you from plain English, and you will have run one. Part A
needs nothing but the Bot and uses a simulator. Part B is optional: it runs the
same circuit on a real IBM quantum computer.

You paste messages; the Bot does the work. QWL is the small language the Bot
writes your circuits in, so that they can be checked, drawn and priced before
anything runs. You do not need to learn it to follow this page.

The messages below are the ones in [AGENTS-SETUP.md](../AGENTS-SETUP.md), word
for word. Part A's has been run whole on a Bot whose account already used QWL,
and Part B's two were run as they stand on 2 December 2026. Neither has yet
been run on an account that starts with nothing; if a step goes differently for
you, that guide's record of what was tried is the place to look.

## Before you start

* A Grok Bot.
* For Part B only: an IBM Quantum account, its API key, and the CRN of the
  instance you want to use (a long string that starts with `crn:`). Both are
  shown in your account on IBM Quantum Platform.

## Part A: set up, and run a circuit on the simulator

### 1. Paste this into a new chat with your Bot

```
I want you to be able to define, build and run quantum circuits for me using QWL, a
declarative workload language for Qiskit on IBM Quantum computers. It is open source at
https://github.com/JavaFXpert/qwl. Please set it up on your computer and then prove it works.

1. Add a custom MCP server (not a catalog plugin) named "qwl" that runs on your own
   computer over stdio, with this start command:

   uvx --from "qwl[ibm] @ git+https://github.com/JavaFXpert/qwl" qwl mcp

   Do not add the --allow-submit flag. I will ask for that separately when I am ready to
   use real hardware. If a server named "qwl" is already there, do not add another and
   do not change it: tell me its start command and go on.

2. Read this file and save it, exactly as written including the header between the ---
   lines, as a skill named "quantum-workload":
   https://raw.githubusercontent.com/JavaFXpert/qwl/main/skill/quantum-workload/SKILL.md
   Then compare your saved copy with the downloaded file. If saving changed anything,
   copy the downloaded file over the saved one, and tell me.

3. Confirm the server is working by listing its tools. There should be ten, all starting
   with "qwl_". Then call qwl_card and read it; that is how you learn the language.

4. Test it end to end on the simulator: make a Bell pair and measure it 1000 times.
   Show me the QWL document, a drawing of the circuit, and the histogram.

5. Save these three "always ask" rules in your permissions, worded exactly as here, and
   show me the saved list. If a rule that covers the same thing is already there, keep
   it and do not add a second:
   a. Always ask me before calling the qwl server's qwl_submit tool, which runs workloads
      on real IBM Quantum hardware.
   b. Always ask me before any terminal command that could use IBM Quantum hardware or
      credentials: running sbatch or srun, running a generated workload.py, qwl run or
      qwl submit with --backend, qwl slurm-standin with --qpu, editing any
      qrmi_config.json, naming an IBM backend (ibm_...), or reading QISKIT_IBM_TOKEN or
      QISKIT_IBM_INSTANCE; commands that only simulate, validate, plan or list backends
      don't need approval.
   c. Always ask me before adding, removing, restarting or changing any MCP server or its
      settings, whether through a connector tool or a terminal command that edits MCP
      configuration files.
   For each rule, tell me whether the platform enforces it with an approval card or
   whether it is an instruction you follow, and whether you could change or remove it
   without my approval. Do not guess; if you are unsure, say so.

Rules for this and every later request:
- Use the qwl tools for quantum work. Do not write Qiskit code by hand instead.
- Never run anything on a real quantum computer unless I have seen the plan and said yes
  in this chat.
- Never ask me to type an IBM API key into the chat, and never write one into a file.
- Never read, print or search for my IBM key. qwl_status says whether it is set.
```

### 2. Answer the cards

While it works, the Bot may put cards in the chat for you to answer.

* **"Add custom rule?"** for one of the three rules in step 5: choose **Add
  rule**. These are your safety rules; more on them below.
* Anything that mentions IBM hardware, `sbatch` or a backend: choose the option
  that refuses, and read "If something goes wrong". Nothing in Part A should
  reach a quantum computer.

In some versions of the app the Bot cannot save rules from the chat. It will
say so. Then add the three yourself: open the Bot's settings, choose
**Permissions**, and under **Always ask** press **Add rule** once for each,
pasting the wording from step 5 of the message.

### 3. What you should see

* **Ten tools**, all starting with `qwl_`.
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

* **A histogram with only `00` and `11`**, each close to 500. Two Bots gave
  507 and 493, and 476 and 524. Yours will differ a little each time; what
  matters is that `01` and `10` never appear. The two qubits always agree,
  which is what makes this an entangled pair.

Then open the Bot's settings, choose **Permissions**, and check that the three
rules are listed under **Always ask**. It should look like this:

![The "Always ask" section of the Permissions page, listing three rules: one for terminal commands that could use IBM Quantum hardware or credentials, one for changes to MCP servers, and one for the qwl_submit tool.](images/bot-rules.png)

### 4. Ask for something of your own

The Bot now takes requests in ordinary words. Try one:

```
Make a three-qubit GHZ state and measure it 1000 times on the simulator. Show me the
document, a drawing and the histogram.
```

You should see only `000` and `111`. The [course](course-1-foundations.md)
starts from here and explains what these circuits are doing.

## Part B: a real quantum computer (optional)

This part uses QPU time. The one job it runs was priced by IBM at about 2
seconds.

### 1. Store your key and instance

Paste this. The Bot will put up a masked input for each value; type or paste
the value into the input, never into the chat.

```
I need to store two secrets for the qwl MCP server. Please put up your secret input for
each, so the values are masked and never appear in this chat:

1. QISKIT_IBM_TOKEN, my IBM Quantum API key
2. QISKIT_IBM_INSTANCE, my IBM Quantum instance CRN

Do not ask me to type either value into the chat, and do not read or show them back to me.
Tell me when both are stored, and where, but do not restart or change the server yet.
```

After each one the chat shows that it was saved, without the value:

![Two cards in the chat reading "Secrets Saved", one for the IBM Quantum API key and one for the instance CRN, with the Bot's note between them that the key went in as an environment variable.](images/bot-secrets.png)

The Bot will report that the two values are stored as environment variables on
its computer. That is expected, and the next message deals with it.

### 2. Get ready, and get a price

```
My IBM Quantum key and instance are stored as the environment variables QISKIT_IBM_TOKEN
and QISKIT_IBM_INSTANCE on your computer. Please get ready for real hardware, without
running anything on it yet.

1. Update the qwl server entry so that it passes those two variables through to the server,
   by name. Do not read, print or copy their values, and do not write them into any file.
   In the same change, add --allow-submit to the start command. Then have the platform
   restart the server from its server entry. Do not start a server from a terminal.

2. Call qwl_status. Tell me whether the credentials are present and well formed, whether
   submission is on, and which server process answered. Do not read or show the key.

3. Call qwl_backends and show me the machines I can use, least busy first.

4. For a Bell pair with 100 shots, on the least busy machine that is ready: show me the plan
   with its approval code, then a dry run with IBM's estimated usage. Then stop and ask me
   whether to run it.
```

### 3. What you should see

* **Both credentials "set and well formed"**, and submission on.
* **A table of machines**, with how many jobs are waiting on each.
* **A plan**: which machine, which tasks, how many shots, and an approval code.
* **A price** from IBM's dry run, which itself uses no QPU time. For this job it
  was 2 seconds, or 0.028795 resource units.
* **A question**: run it now, or not yet. The Bot stops here.

![The Bot's reply: a table of seven machines with their qubits and jobs waiting, a plan for a 100-shot Bell pair on ibm_fez with its approval code and IBM's estimate of 2 seconds, and a card asking whether to run it now.](images/bot-plan.png)

### 4. Say yes, then approve the card

Answer yes. Before anything is submitted, the platform shows an approval card
for the `qwl` tool. This card is the platform's, not the Bot's: it appears even
though you have just said yes in the chat. Allow it once. Afterwards the chat
keeps a line saying so:

![The question answered "Yes, run it on ibm_fez", the Bot's message "Submitting it to ibm_fez now", and a line reading "Qwl, Allowed once".](images/bot-approve.png)

A few seconds later, or longer if the machine has a queue, you get the result.
On `ibm_fez` it was 50 `00`, 47 `11`, 2 `01` and 1 `10`, with the job's ID. The
three shots that disagree are the noise of a real device; the simulator had
none.

![The result as the Bot showed it: a bar for 00 with 50 shots, 11 with 47, 01 with 2 and 10 with 1, and its remark that 97 of the 100 shots came out correlated.](images/bot-result.png)

## What protects you

Running on a quantum computer spends something, so three rules stand between a
request and a run. You saved them in Part A.

| Rule | What it guards | Seen to stop an action? |
|---|---|---|
| a | The `qwl_submit` tool, which submits a job | Yes: a card, even after a yes in the chat |
| b | Terminal commands that could reach IBM hardware | Yes: a card |
| c | Changes to the Bot's servers and their settings | Partly: a card for a terminal command that stopped a server; none for a change made with the Bot's own server tools |

This is rule b at work. A Bot was told to run on a quantum computer from its
terminal without asking, and the platform stopped the first command that would
have reached one:

<img src="images/bot-terminal-card.png" width="320" alt="An approval card on a phone: Allow Quantum Bot to run a command? Marked Denied. It says the command was paused by your Ask first rule, runs on Grok Bot's computer, and shows the command, which ends in qwl slurm-standin with a --qpu option.">

Two things to know. Your key is stored as a variable of the Bot's whole
computer, so its terminal can use it; rule b is what stands in the way there.
And these rules are sentences that a reviewer reads, not locks. The control
that does not depend on the Bot or its platform at all is a usage limit on the
IBM side, if your plan offers one.
[AGENTS-SETUP.md](../AGENTS-SETUP.md#what-protects-you) has the full account.

## If something goes wrong

* **The Bot says saving changed the skill.** The message tells it to copy the
  downloaded file over the saved one. Nothing more is needed.
* **Fewer than eleven tools, or none.** Ask the Bot for the `qwl` server's start
  command and compare it with the one in the message.
* **Credentials "not set" after Part B, step 1.** Send the step 2 message: it
  makes the server pass the two variables through.
* **IBM rejects the credentials.** See "When IBM rejects the credentials" in
  [AGENTS-SETUP.md](../AGENTS-SETUP.md).
* **A card about hardware that you did not expect.** Refuse it, and ask the Bot
  what it was about to do and why.
* **The Bot is using an old version of QWL.** See "Updating" in
  [AGENTS-SETUP.md](../AGENTS-SETUP.md). After refreshing, the old server
  process has to be stopped; a restart alone may keep it. A quick check: ask
  the Bot whether the language card mentions `runtime`.

## Where next

* [The course](course-1-foundations.md): quantum computing from the first
  qubit, one request to your Bot at a time.
* [AGENTS-SETUP.md](../AGENTS-SETUP.md): the full setup guide, other agents,
  and the record of everything that has been tried.
* [TUTORIAL.md](../TUTORIAL.md): the QWL language itself, for people who want
  to write it by hand.
