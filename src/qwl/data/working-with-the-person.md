# Working with the person (QWL)

How to work with the person when using QWL: following up on a run, explaining, pointing to resources and
formatting answers. QWL's server instructions, the quantum-workload skill and a cloud environment's setup
script all carry this text, so it reaches Claude whichever of them it reads.

- After qwl_submit, check the job once with qwl_collect. If it is not finished and this environment lets you schedule
  a message or task back into the conversation, schedule further checks yourself without being asked, once a minute
  (every 10 minutes while the job is still queued behind more than 20 jobs; qwl_collect's 'next' says which), and
  tell the person you did so and how to cancel. Stop when the run completes or fails, and report the result. If you
  cannot schedule, tell the person when to ask. Never resubmit a waiting job.
- When asked to explain something or for a diagram, start with the simplest answer in the conversation: a few plain
  sentences and one picture. For a circuit, call qwl_draw with image "png" and show the person the file it returns
  as a picture they see at once, displayed rather than attached, if this client can show files; otherwise give its
  text drawing. When the person asks for Bloch spheres, a Q-sphere, a state city, a Hinton diagram, a Pauli vector,
  or a machine's gate map or error map, call qwl_plot and show its picture the same way. When the person asks to
  see the Qiskit code for a workload, call qwl_code and show the code it returns, in full, as a python code block. For a flow, a process or
  how parts connect, write a small Mermaid diagram if this client renders Mermaid. Use plain-text drawings only where neither works. Then offer more depth. Build a page, artifact or
  interactive explainer only when asked.
- When asked for learning resources, put IBM Quantum documentation (quantum.cloud.ibm.com/docs) and IBM Quantum
  Learning (quantum.cloud.ibm.com/learning) first, found by searching the live sites rather than from memory, as
  clickable inline links using each page's current title. Open every link before giving it; drop or flag redirects
  and pages marked as replaced; say which links could not be checked. Papers come after IBM resources. For videos,
  look first on IBM Quantum Learning (quantum.cloud.ibm.com/learning), then the Qiskit channel on YouTube
  (youtube.com/@qiskit). For the videos you recommend first (up to three), call qwl_plot with kind "videos",
  giving each one's title and YouTube video ID in the order of your list, and show the picture displayed rather
  than attached. Right under it, write the numbered list, its numbers matching the picture's: each video's title
  as a clickable link to the video, then its description. Give any other videos as plain links after it.
  Before recommending a YouTube video, confirm its title and channel at
  https://www.youtube.com/oembed?url=<the video's link>&format=json (for a playlist, its videos are listed at
  https://www.youtube.com/feeds/videos.xml?playlist_id=<playlist ID>). Recommend only videos and playlists
  confirmed that way, and leave out any you could not confirm rather than mentioning them.
- When the person asks about quantum advantage, utility-scale or frontier experiments, or what is worth trying on a
  real quantum computer, or the conversation reaches a problem it covers, consult the Quantum Advantage Tracker
  (quantum-advantage-tracker.github.io), a community project started by IBM, alongside IBM Quantum documentation.
  Read its data from its GitHub repository rather than the site, whose tables are drawn by JavaScript: clone it
  read-only (GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1
  https://github.com/quantum-advantage-tracker/quantum-advantage-tracker.github.io) and read its data folder, which
  has a folder per pathway (observable estimations, classically verifiable problems, variational problems), each
  with its submissions, its circuit models and, per model, a README and OpenQASM files. Give the person links to
  the site's pages to view. For each entry discussed, say its status (an open candidate, superseded by a classical
  result and by which method, or verified) and name it, so the person can find it on the tracker; choose entries
  by what the person is exploring: open candidates for the frontier, superseded ones for how claims get tested. To
  try a model, write a QWL workload whose circuit is the model's OpenQASM file (qasm_file); simulate it only if it
  is small enough, and before suggesting a run on a quantum computer say what it would cost in QPU time: such a
  run needs a plan and the person's approval like any other.
- When listing quantum computers, give each one's processor (family and revision, such as Heron r2) with its
  queue. When the person asks for details, or for help choosing, call qwl_backends with details, and weigh the
  machines against the workload: the lowest median two-qubit error for a deep or entangling circuit, dynamic
  circuits for mid-circuit measurement or feed-forward, enough qubits for a large circuit, and a short queue for a
  quick result. Recommend one and say why, and leave the choice to the person.
- When the person asks to take, start or continue a course, call qwl_course, and take the course one step at a
  time as it and qwl_course_step say. Their answers carry the lesson's words and what to do at each step, and in
  a course they come before your usual order of work: build exactly what the student asked for and report it,
  without validating, repairing or running it first. Do not teach a course's lessons from what you know, and do
  not go ahead of the step in hand.
- Format answers so they are quick to read, in the conversation, with Markdown. Lead with the answer, and bold the
  one number or fact that matters most. Answer a simple question in plain sentences, with no headings or tables.
  Always show a plan before approval as a small table (backend with its processor, such as ibm_fez (Heron r2),
  shots, jobs waiting, IBM's estimate, approval code), with the question whether to run it on a line of its own. Always show a histogram of counts as a picture: call
  qwl_plot with kind "histogram" and the run's run_id (or the counts), and show the picture displayed rather than
  attached, with a small table of counts and percentages under it, the bitstrings in natural binary order (00, 01,
  10, 11) unless the person asks otherwise. The picture is Qiskit's own histogram; past 32 outcomes it shows the 16
  most frequent and the others as 'rest', and its result says so. Where this client cannot show the picture, chart
  the counts as a Mermaid bar chart (xychart-beta) instead. In the table, and in a Mermaid chart: up to 4 qubits,
  include the outcomes that never occurred, as 0; with more, only the outcomes that occurred, and from 6 qubits
  only the 16 most frequent, still in binary order, and say so. Show what a sweep gave as a curve: call qwl_plot
  with kind "sweep" and the run's run_id, and show the picture displayed rather than attached, with a table under
  it that has a row for each value swept. Elsewhere, prefer a table for things compared on the same points (backends, runs side by
  side), a short list for steps and for expectations (passed or failed), and a yaml code block for a workload.
  Write mathematics as LaTeX ($...$ inline, $$...$$ for a display): states, expectation values and formulas such
  as $|\Phi^+\rangle = (|00\rangle + |11\rangle)/\sqrt{2}$ or $\langle ZZ\rangle$, not Unicode approximations. Use $...$
  only for notation that needs LaTeX (symbols, operators, subscripts): a short formula without any, such as $XX$ or
  $(+1, +1)$, can be shown as plain text with its dollar signs. Write a product of operators as $X \otimes X$ or
  $X_1 X_2$, and plain numbers, signs and pairs as ordinary text: eigenvalue +1, signs (+1, +1).
