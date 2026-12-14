"""Qiskit's pictures of states, counts and machines, and QWL's own picture of a sweep, saved as PNG files (the
qwl_plot tool).

Nothing here contacts IBM: a real machine's gate or error map is drawn by ``python -m qwl.ibm map``, which
reads the machine and calls ``save_map`` here, in its own process.
"""

from __future__ import annotations

import pathlib

# The pictures of a state, and the most qubits each is drawn for: beyond that a picture of the whole state is
# too large to read (city, Hinton and Pauli vector grow as 4**n) or, for the Q-sphere, too crowded.
STATE_KINDS = {"bloch": 8, "qsphere": 6, "city": 4, "hinton": 4, "paulivec": 4}
MAP_KINDS = ("gate_map", "error_map")
KINDS = (*STATE_KINDS, "histogram", "sweep", *MAP_KINDS, "videos")
MOST_VIDEOS = 3          # thumbnails in one picture: the videos recommended first

STATE_NAMES = {"bloch": "Bloch spheres", "qsphere": "Q-sphere", "city": "state city", "hinton": "Hinton diagram",
               "paulivec": "Pauli vector"}


class PlotError(ValueError):
    """A picture that cannot be drawn, with the reason in words a person can act on."""


def _pyplot():
    import matplotlib

    matplotlib.use("Agg")                     # a machine with no display: draw to files only
    from matplotlib import pyplot

    return pyplot


def _save(figure, path) -> pathlib.Path:
    pyplot = _pyplot()
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        figure.savefig(path, format="png", bbox_inches="tight", dpi=150)
    finally:
        pyplot.close(figure)
    return path


def ideal_state(qc):
    """The state the circuit prepares, on an ideal machine, with its final measurements left out."""
    from qiskit.quantum_info import Statevector

    if qc.parameters:
        raise PlotError(f"the circuit has parameters with no values ({', '.join(sorted(p.name for p in qc.parameters))});"
                        " give the inputs that set them")
    bare = qc.remove_final_measurements(inplace=False)
    try:
        return Statevector.from_instruction(bare)
    except Exception as e:      # a measurement or reset mid-circuit, or a classically controlled gate
        raise PlotError("the circuit's state cannot be drawn: it measures, resets or branches on a result before "
                        f"its end, so it has no single state ({type(e).__name__}: {str(e)[:200]})") from None


def bloch_lengths(state) -> list:
    """The length of each qubit's Bloch vector, qubit 0 first: 1 for a qubit in a state of its own, shorter for
    one entangled with others (0 for each qubit of a Bell pair), so its Bloch sphere shows a short arrow or none."""
    from qiskit.quantum_info import Pauli, partial_trace

    n = state.num_qubits
    lengths = []
    for q in range(n):
        alone = partial_trace(state, [k for k in range(n) if k != q]) if n > 1 else state
        x, y, z = (float(alone.expectation_value(Pauli(p)).real) for p in "XYZ")
        lengths.append(round((x * x + y * y + z * z) ** 0.5, 3))
    return lengths


def save_state(state, kind, path, title=None) -> pathlib.Path:
    """Draw a state as one of ``STATE_KINDS`` and save it as PNG; -> the file's path."""
    from qiskit import visualization as v

    if kind not in STATE_KINDS:
        raise PlotError(f"kind must be one of {list(STATE_KINDS)} for a state, not {kind!r}")
    n = state.num_qubits
    if n > STATE_KINDS[kind]:
        raise PlotError(f"a {STATE_NAMES[kind]} is drawn for up to {STATE_KINDS[kind]} qubits; this state has {n}. "
                        + ("Bloch spheres (up to 8 qubits) or a histogram of the counts suit a larger circuit."
                           if kind != "bloch" else "A histogram of the counts suits a larger circuit."))
    _pyplot()
    if kind == "qsphere":                     # Qiskit's Q-sphere takes no title of its own
        figure = v.plot_state_qsphere(state, show_state_phases=True)
        if title:
            figure.suptitle(title)
        return _save(figure, path)
    draw = {"bloch": v.plot_bloch_multivector, "city": v.plot_state_city, "hinton": v.plot_state_hinton,
            "paulivec": v.plot_state_paulivec}[kind]
    return _save(draw(state, title=title or ""), path)


MOST_OUTCOMES = 32     # past this many outcomes, Qiskit's own number_to_keep: the 16 most frequent and 'rest'


def _counts(counts) -> dict:
    if not counts or not isinstance(counts, dict):
        raise PlotError("there are no counts to draw")
    try:
        return {str(k): int(c) for k, c in counts.items()}
    except (TypeError, ValueError):
        raise PlotError("counts map each outcome (a bit string) to a whole number") from None


def save_histogram(counts, path) -> tuple:
    """Draw counts with Qiskit's plot_histogram as it draws them: the outcomes that occurred, in binary order. A list
    of counts (a sweep: one histogram per point) is drawn as Qiskit draws a list, grouped bars, with a legend naming
    each point. Past ``MOST_OUTCOMES`` outcomes, Qiskit's number_to_keep: the 16 most frequent, and the others
    together as 'rest'. -> (the file's path, {"outcomes": how many occurred, "kept": 16 where the cap applied})."""
    from qiskit.visualization import plot_histogram

    if isinstance(counts, list):
        if not counts:
            raise PlotError("there are no counts to draw")
        data = [_counts(c) for c in counts]
        outcomes = len(set().union(*data))
        options = {"legend": [f"point {i}" for i in range(len(data))]}
    else:
        data = _counts(counts)
        outcomes = len(data)
        options = {}
    if outcomes > MOST_OUTCOMES:
        options["number_to_keep"] = 16
    _pyplot()
    image = _save(plot_histogram(data, **options), path)
    return image, {"outcomes": outcomes, **({"kept": 16} if "number_to_keep" in options else {})}


MOST_SERIES = 6        # lines in one picture of a sweep: more cannot be told apart
MOST_LABELLED = 12     # points whose values are written beside them, when the picture has one line


def pi_label(value, most=16):
    """A number as a multiple of pi, the way angles are written ('0', 'π/8', '3π/4', '-π', '2π'), or None where it
    is not a whole number of pi/n for some n up to ``most``."""
    import fractions
    import math

    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None
    part = fractions.Fraction(value / math.pi).limit_denominator(most)
    if abs(float(part) * math.pi - value) > 1e-9:
        return None
    if part == 0:
        return "0"
    sign, top, bottom = "-" if part < 0 else "", abs(part.numerator), part.denominator
    return f"{sign}{'' if top == 1 else top}π" + (f"/{bottom}" if bottom != 1 else "")


def sweep_labels(x) -> list:
    """How the swept values are written on the picture's axis and in a table: as multiples of pi where every one
    of them is one (and they are not all 0), otherwise as the numbers they are."""
    as_pi = [pi_label(v) for v in x]
    if all(as_pi) and any(v != 0 for v in x):
        return as_pi
    return [f"{v:.4g}" for v in x]


def _numbers(values, what) -> list:
    if not isinstance(values, list) or not values:
        raise PlotError(f"{what} is a list of numbers, one for each value swept")
    try:
        found = [float(v) for v in values]
    except (TypeError, ValueError):
        raise PlotError(f"{what} is a list of numbers, one for each value swept; a sweep on a grid has a list of "
                        "lists, which this picture does not draw") from None
    if any(isinstance(v, bool) for v in values) or not all(f == f and abs(f) != float("inf") for f in found):
        raise PlotError(f"{what} is a list of numbers, one for each value swept")
    return found


def save_sweep(series, path, x=None, x_name=None, y_label=None, title=None, shares=False) -> tuple:
    """Draw the numbers of a sweep against the values that were swept: one line for each of ``series``
    ({"name", "values"}; with "beside": True, crosses with no line, for numbers to compare the lines with).
    ``x`` is the values swept (without it, the points are numbered from 0). -> (the file's path, {"x": the
    values, "labels": how they are written, "series": [{"name", "values"}]})."""
    if not isinstance(series, list) or not series:
        raise PlotError("there are no numbers to draw")
    if len(series) > MOST_SERIES:
        raise PlotError(f"at most {MOST_SERIES} lines go in one picture of a sweep; this would have {len(series)}")
    drawn = []
    for i, one in enumerate(series, 1):
        if not isinstance(one, dict) or not str(one.get("name") or "").strip():
            raise PlotError(f"series {i} needs a 'name' and its 'values'")
        drawn.append({"name": str(one["name"]).strip(), "values": _numbers(one.get("values"), f"'{one['name']}'"),
                      "beside": bool(one.get("beside"))})
    n = len(drawn[0]["values"])
    for one in drawn:
        if len(one["values"]) != n:
            raise PlotError(f"the series have different numbers of points ('{drawn[0]['name']}': {n}, "
                            f"'{one['name']}': {len(one['values'])}); they are drawn against the same values")
    numbered = x is None
    x = list(range(n)) if numbered else _numbers(x, "'x'")
    if len(x) != n:
        raise PlotError(f"'x' has {len(x)} values and the series have {n} points")
    labels = [str(i) for i in x] if numbered else sweep_labels(x)
    pyplot = _pyplot()
    figure, ax = pyplot.subplots(figsize=(7, 4.2))
    colors = ("#1f4e9c", "#c0392b", "#2e8b57", "#8e44ad", "#d68910", "#566573")
    lines = [one for one in drawn if not one["beside"]]
    if any(v < 0 for one in drawn for v in one["values"]):
        ax.axhline(0, color="#999999", linewidth=0.8, zorder=0)
    for one, color in zip(drawn, colors):
        if one["beside"]:
            ax.plot(x, one["values"], "x", color=color, markersize=7, markeredgewidth=1.6, zorder=2, label=one["name"])
        else:
            ax.plot(x, one["values"], "-", color=color, linewidth=1, alpha=0.45, zorder=1)
            ax.plot(x, one["values"], "o", color=color, markersize=6, zorder=3, label=one["name"])
    if len(lines) == 1 and n <= MOST_LABELLED:
        for at, value in zip(x, lines[0]["values"]):
            ax.annotate(f"{value:.3f}", (at, value), textcoords="offset points", xytext=(0, 9), ha="center", fontsize=8)
    if n <= 17:
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
    low = min(v for one in drawn for v in one["values"])
    high = max(v for one in drawn for v in one["values"])
    if shares:
        low, high = min(low, 0.0), max(high, 1.0)
    pad = (high - low) * 0.12 or 0.5
    ax.set_ylim(low - pad * 0.6, high + pad)
    ax.set_xlabel(x_name or ("point of the sweep" if numbered else "value swept"))
    if y_label:
        ax.set_ylabel(y_label)
    if title:
        ax.set_title(title, fontsize=10)
    ax.grid(True, color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    if len(drawn) > 1:
        ax.legend(frameon=False, fontsize=8, loc="best")
    shown = {"x": x, "labels": labels, "series": [{"name": one["name"], "values": one["values"]} for one in drawn]}
    return _save(figure, path), shown


def fake_backend(name):
    """A fake device from qiskit-ibm-runtime (``fake_manila`` and the like), or None for any other name."""
    if not str(name).lower().startswith("fake"):
        return None
    import warnings

    from qiskit_ibm_runtime.fake_provider import FakeProviderForBackendV2

    from qiskit_ibm_runtime import fake_provider

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if str(name).startswith("Fake") and isinstance(getattr(fake_provider, str(name), None), type):
            return getattr(fake_provider, str(name))()          # a class name, as simulators are named: FakeManilaV2
        known = {b.name: b for b in FakeProviderForBackendV2().backends()}
    found = known.get(str(name).lower())
    if found is None:
        raise PlotError(f"no fake device named {name!r}; there are {', '.join(sorted(known))}")
    return found


def save_map(backend, kind, path) -> pathlib.Path:
    """Draw a machine's qubits and couplings (gate_map) or its error rates (error_map) and save it as PNG."""
    from qiskit.visualization import plot_error_map, plot_gate_map

    if kind not in MAP_KINDS:
        raise PlotError(f"kind must be one of {list(MAP_KINDS)} for a machine, not {kind!r}")
    _pyplot()
    try:
        if kind == "error_map":
            figure = plot_error_map(backend)
        else:
            figure = plot_gate_map(backend)
            if max(figure.get_size_inches()) < 5:       # a small machine comes out the size of an icon
                _pyplot().close(figure)
                figure = plot_gate_map(backend, figsize=(5, 5))
    except Exception as e:      # a machine Qiskit has no layout for, or no error rates reported
        if "Graphviz" in str(e):
            raise PlotError("machine maps need the Graphviz programs, which are not installed where QWL runs. "
                            "The person installs them (on Debian or Ubuntu: apt-get install -y graphviz; in a "
                            "Claude Code cloud environment, by the line for it in QWL's setup script).") from None
        raise PlotError(f"Qiskit could not draw the {kind.replace('_', ' ')} of {backend.name} "
                        f"({type(e).__name__}: {str(e)[:200]})") from None
    return _save(figure, path)


YOUTUBE_ID = r"[A-Za-z0-9_-]{11}"
THUMBNAIL = "https://i.ytimg.com/vi/{}/hqdefault.jpg"      # YouTube's thumbnail of a video, 480 by 360


def _download(url, path) -> pathlib.Path:
    """Fetch ``url`` into ``path`` through the machine's proxy and certificates; -> the path."""
    import os
    import ssl
    import urllib.request

    bundle = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    context = ssl.create_default_context(cafile=bundle if bundle and os.path.isfile(bundle) else None)
    request = urllib.request.Request(url, headers={"User-Agent": "qwl"})
    with urllib.request.urlopen(request, timeout=30, context=context) as answer:
        pathlib.Path(path).write_bytes(answer.read())
    return pathlib.Path(path)


def save_videos(videos, path, folder) -> pathlib.Path:
    """One picture of up to ``MOST_VIDEOS`` videos' thumbnails side by side, each numbered (1., 2., ...) with its
    title under it, in the order given, so that a numbered list of links written under the picture matches it.
    Each video is {"title", "youtube_id"} (its thumbnail is downloaded from i.ytimg.com) or {"title", "image"} (a
    thumbnail file already on this machine). -> the file's path."""
    import re
    import textwrap

    if not isinstance(videos, list) or not videos:
        raise PlotError("give 'videos': one to three videos, each with a title and a youtube_id or an image")
    if len(videos) > MOST_VIDEOS:
        raise PlotError(f"at most {MOST_VIDEOS} videos go in one picture; give the others as plain links")
    pictures = []
    pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
    for i, video in enumerate(videos, 1):
        if not isinstance(video, dict) or not str(video.get("title") or "").strip():
            raise PlotError(f"video {i} needs a 'title'")
        if video.get("youtube_id"):
            ident = str(video["youtube_id"])
            if not re.fullmatch(YOUTUBE_ID, ident):
                raise PlotError(f"video {i}: {ident!r} is not a YouTube video ID (11 letters, digits, - or _)")
            try:
                pictures.append(_download(THUMBNAIL.format(ident), pathlib.Path(folder) / f"thumbnail-{ident}.jpg"))
            except Exception as e:
                raise PlotError(f"video {i}: its thumbnail could not be downloaded from i.ytimg.com "
                                f"({type(e).__name__}: {str(e)[:200]}); the network has to allow i.ytimg.com") from None
        elif video.get("image"):
            found = pathlib.Path(str(video["image"])).expanduser()
            if not found.is_file():
                raise PlotError(f"video {i}: no file {found}")
            pictures.append(found)
        else:
            raise PlotError(f"video {i} needs a 'youtube_id' or an 'image'")
    pyplot = _pyplot()
    from matplotlib import image as mpimg

    figure, axes = pyplot.subplots(1, len(pictures), figsize=(4.2 * len(pictures), 3.9), squeeze=False)
    for i, (ax, picture, video) in enumerate(zip(axes.flat, pictures, videos), 1):
        try:
            ax.imshow(mpimg.imread(picture))
        except Exception as e:
            pyplot.close(figure)
            raise PlotError(f"video {i}: {picture.name} is not a picture that can be read ({type(e).__name__})") from None
        ax.set_axis_off()
        lines = textwrap.wrap(str(video["title"]).strip(), 34)
        label = "\n".join(lines[:2]).rstrip(" |-:,") + ("…" if len(lines) > 2 else "")
        ax.set_title(f"{i}. {label}", y=-0.05, va="top", fontsize=11, loc="left")
    figure.subplots_adjust(wspace=0.06)
    return _save(figure, path)

