"""A classical step that fails once, to test that an interrupted loop resumes where it stopped."""
import pathlib


def step(total, index, log, fail_flag):
    with open(log, "a") as fh:
        fh.write(f"{index}\n")
    if index == 2 and pathlib.Path(fail_flag).exists():
        raise RuntimeError("simulated interruption during iteration 3")
    return {"total": total + index + 1, "done": index >= 4}
