# Changelog

Changes to QWL, newest first. The language version (`qwl: "0.3"`) is unchanged by everything
listed under "Unreleased": documents that were valid stay valid.

## Unreleased

### Every run is kept

`qwl run` kept one state directory per workload, so each run replaced the results of the one
before, and a run of an edited document was refused with a message that pointed towards deleting
the directory.

* Every run now has a directory of its own, `.qwl/<name>/runs/<run id>/`, with a record
  (`run.json`: ID, times, status, target, inputs, seed), its event log, task results and
  outputs. `.qwl/<name>/latest` points at the newest run. Nothing a run wrote is replaced.
* `--resume` continues the latest run of this document and these inputs that did not finish;
  `--resume RUN_ID` names the run. A run of another version of the document or of other inputs
  is never picked up, and is no longer a reason to refuse: a plain run is always a new run.
* `qwl collect` and the `qwl_collect` tool list local runs and simulations beside hardware
  runs, with run ID, time, target, seed, status and outputs.
* Slurm: each run's jobs read and write only that run's directory. `submit.sh` makes a new
  run directory for every submission; `QWL_STATE_DIR` still chooses it from outside.
* `qwl runs prune --keep N | --older-than AGE` removes finished runs when asked. Nothing is
  removed automatically.

**What changes for existing workloads.** Results are now in `.qwl/<name>/latest/outputs.json`
(or the run's own folder), not `.qwl/<name>/outputs.json`. Generated Slurm job files no longer
export `QWL_STATE_DIR` from `runtime.state_dir`: that folder now holds `runs/` and `latest`.
A script started with `QWL_STATE_DIR` set behaves as before, with one difference: starting a
new run in a directory that already holds one moves the earlier run's files into `earlier/`
there instead of deleting them. `--force` no longer deletes anything either.

### Every run has a seed, and records it

Two runs of the same workload on a simulator used to give different answers, with nothing to
repeat either of them by, unless the document set `target.seed`.

* A run of a document with no `target.seed` now chooses a seed, writes it to the run record
  (`run.json` in the state directory) and prints it after the run. `qwl run --seed N`, the
  generated script's `--seed N` and the `seed` argument of the `qwl_simulate` tool repeat a
  recorded run exactly.
* The seed reaches everything random in a run: simulator sampling, the transpiler,
  `initial: {random: {}}` of a `minimize` that has no seed of its own, and Python's and NumPy's
  global random generators.
* A `compute` function that has a parameter named `seed` is now given one, unless the workload
  passes `seed` in `args`.
* A seed written in the document always wins and behaves as before.

**What changes for existing workloads.** Nothing changes for a workload that sets `target.seed`,
except that a `minimize` with `initial: {random: {}}` (no seed of its own) and a `compute`
function with a `seed` parameter now follow that seed instead of drawing fresh values. A workload
without a seed still gives different results from run to run, as before; the difference is that
each run can now be repeated. To get one fixed result every time, write `target: {seed: N}`.
