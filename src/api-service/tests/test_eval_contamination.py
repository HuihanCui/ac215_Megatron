"""Evaluation questions must not be copied into application code or prompts.

A question that appears verbatim in a router example or a regular expression is answered by
memorisation, not by the general workflow, so its score would overstate how the assistant
handles new questions. This guard compares every user turn in ``eval/*.jsonl`` against the
application source and fails on any long shared phrase. It catches literal copies, including
text written with ``\\uXXXX`` escapes or ``\\s+`` between words. A regex that interleaves
alternatives such as ``(?:does|can)`` can still hide a copy, and paraphrased tuning is out of
reach of any string check, so code review remains necessary.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER_TEXT_KEYS = {"question", "ask", "log", "user"}
# Known exceptions, each tied to a fix. This list should only shrink.
KNOWN_EXCEPTIONS = {
    # journal.corrected_exercise holds the offline backend's fixed correction commands, and one
    # of them is the start of a multilingual journey turn. The live evaluation runs the Vertex
    # path, where the intake model classifies undo and correction in any wording and the fixed
    # commands are never consulted (tests/test_journal_journey.py checks free wording).
    ("healthops/journal.py", "assistant_multilingual_journeys.synthetic.jsonl:journal-correct-zh"),
}
WORDS = 7  # Latin-script phrase length; shorter spans are ordinary domain vocabulary.
HAN_CHARS = 8  # Han characters have no spaces, so compare character runs instead.
HAN = r"\u3400-\u4dbf\u4e00-\u9fff"


def user_turns(value, found):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in USER_TEXT_KEYS and isinstance(item, str):
                found.append(item)
            else:
                user_turns(item, found)
    elif isinstance(value, list):
        for item in value:
            user_turns(item, found)
    return found


def eval_turns():
    cases = []
    for path in sorted((ROOT / "eval").glob("*.jsonl")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip():
                case = json.loads(line)
                label = f"{path.name}:{case.get('id', number)}"
                cases.extend((label, text) for text in user_turns(case, []))
    return cases


def decode_escapes(text):
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)


def phrases(text):
    text = text.casefold()
    words = re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text)
    found = {" ".join(words[i : i + WORDS]) for i in range(len(words) - WORDS + 1)}
    for run in re.findall(f"[{HAN}]+", text):
        found |= {run[i : i + HAN_CHARS] for i in range(len(run) - HAN_CHARS + 1)}
    return found


def source_phrases(path):
    text = decode_escapes(path.read_text())
    # Read "my\s+steps" or "(?:a|b)" as plain words so regex-encoded copies are caught too.
    return phrases(re.sub(r"\\[sbwd][+*?]?|\(\?:|[()|?*+\\^$\[\]{}]", " ", text))


def test_eval_bank_is_loaded():
    turns = eval_turns()
    assert len(turns) > 300
    assert any(re.search(f"[{HAN}]", text) for _, text in turns)


def test_phrase_matching_sees_escaped_and_regex_copies(tmp_path):
    escaped_han = "\\u524d\\u4e00\\u665a\\u7761\\u5f97\\u600e\\u4e48\\u6837"  # eight characters
    source = tmp_path / "module.py"
    source.write_text(
        f'A = r"how did my\\s+resting heart rate change from (?:x|y)"\nB = "{escaped_han}"\n'
    )
    found = source_phrases(source)
    assert phrases("How did my resting heart rate change from May 1?") & found
    assert phrases(decode_escapes(escaped_han) + "?") <= found
    # Six shared words are ordinary vocabulary, not a copied question.
    assert not phrases("Did my resting heart rate change today?") & found


def test_no_eval_question_is_copied_into_application_code():
    index = {}
    for path in sorted((ROOT / "healthops").rglob("*.py")):
        for phrase in source_phrases(path):
            index.setdefault(phrase, path.relative_to(ROOT).as_posix())
    matches = {
        (index[phrase], label, phrase)
        for label, text in eval_turns()
        for phrase in phrases(text)
        if phrase in index
    }
    copies = {
        f"{name}: '{phrase}' from {label}"
        for name, label, phrase in matches
        if (name, label) not in KNOWN_EXCEPTIONS
    }
    assert not copies, "Evaluation text copied into application code:\n" + "\n".join(sorted(copies))
    # An exception that no longer matches has been fixed: remove it from the list.
    stale = KNOWN_EXCEPTIONS - {(name, label) for name, label, _ in matches}
    assert not stale, f"Remove fixed entries from KNOWN_EXCEPTIONS: {sorted(stale)}"
