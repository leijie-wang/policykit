"""A small, platform-neutral vocabulary for structured messages.

A governance process has things to say that one line of text says badly: what
was decided, by how many, on whose request, by when, and what happens next.
Before this, a policy could only post a sentence, so every example read like a
log line -- and the engine was never exercised against the part of a platform
people actually look at.

The vocabulary is deliberately tiny and says nothing about Slack. A block is
a dict with a `type` and its own fields, the adapter renders it, and a policy
that moves to another platform keeps its messages. Slack's Block Kit is far
richer than this; the five types here are the ones a decision needs, and
adding a sixth should require showing a governance reason for it.

    heading   one short title line
    text      a paragraph; platform mention/emphasis markup is passed through
    fields    label/value pairs, rendered side by side
    divider   a rule between sections
    note      small print -- which policy, which run, who to ask

`text` is always required alongside blocks: it is what appears in a
notification and in a client that cannot render the blocks, and a message
nobody can read on their phone is not an improvement.
"""

TYPES = ("heading", "text", "fields", "divider", "note")
MAX_BLOCKS = 30
MAX_TEXT = 3000
MAX_FIELDS = 10


class MessageError(ValueError):
    pass


def validate(blocks):
    """Check the structure here, platform-neutrally, and return a clean copy.

    Checked in the engine rather than in the adapter so that every platform
    rejects the same thing, and so the rehearsal sandbox is as strict as the
    deployment -- the lesson of the vote payload that passed rehearsal and
    failed in Slack.
    """
    if blocks is None:
        return None
    if not isinstance(blocks, (list, tuple)) or not blocks:
        raise MessageError("blocks must be a non-empty list, or None")
    if len(blocks) > MAX_BLOCKS:
        raise MessageError(f"A message takes at most {MAX_BLOCKS} blocks")
    clean = []
    for index, block in enumerate(blocks):
        where = f"block {index}"
        if not isinstance(block, dict):
            raise MessageError(f"{where} must be an object")
        kind = block.get("type")
        if kind not in TYPES:
            raise MessageError(
                f"{where} has type {kind!r}; use one of {', '.join(TYPES)}"
            )
        if kind == "divider":
            clean.append({"type": "divider"})
            continue
        if kind == "fields":
            pairs = block.get("fields")
            if not isinstance(pairs, dict) or not pairs:
                raise MessageError(f"{where} needs a non-empty 'fields' object")
            if len(pairs) > MAX_FIELDS:
                raise MessageError(f"{where} takes at most {MAX_FIELDS} fields")
            for label, value in pairs.items():
                if not isinstance(label, str) or not isinstance(value, str):
                    raise MessageError(f"{where} fields must be text to text")
                if not label or len(label) + len(value) > MAX_TEXT:
                    raise MessageError(f"{where} has an empty or oversized field")
            clean.append({"type": "fields", "fields": dict(pairs)})
            continue
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            raise MessageError(f"{where} needs non-empty 'text'")
        if len(text) > MAX_TEXT:
            raise MessageError(f"{where} text is over {MAX_TEXT} characters")
        clean.append({"type": kind, "text": text})
    return clean


def plain(blocks):
    """The blocks as one string, for a transport that cannot render them.

    Used by adapters without rich messages, and by tests that want to assert
    on content without knowing any platform's block format.
    """
    lines = []
    for block in blocks or []:
        if block["type"] == "divider":
            continue
        if block["type"] == "fields":
            lines += [f"{k}: {v}" for k, v in block["fields"].items()]
        else:
            lines.append(block["text"])
    return "\n".join(lines)
