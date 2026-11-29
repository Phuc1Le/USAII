"""Incremental removal of the same decision lines used by chat persistence."""

import re

DECISION_RE = re.compile(r"^[\s*_>-]*decision\s*:\s*", re.IGNORECASE)
_PREFIX_RE = re.compile(r"^[\s*_>-]*")


class DecisionLineFilter:
    """Hold ambiguous prefixes; stream ordinary lines; discard decision lines."""

    def __init__(self):
        self.pending = ""
        self.mode = "prefix"

    def feed(self, chunk: str) -> str:
        visible = []
        for char in chunk:
            if char == "\n":
                if self.mode != "hidden":
                    visible.append(self.pending + char)
                self.pending = ""
                self.mode = "prefix"
            elif self.mode == "visible":
                visible.append(char)
            elif self.mode == "prefix":
                self.pending += char
                if DECISION_RE.match(self.pending):
                    self.pending = ""
                    self.mode = "hidden"
                else:
                    candidate = _PREFIX_RE.sub("", self.pending)
                    # Retain a partial marker, or a full word awaiting its colon.
                    partial = len(candidate) <= 8 and re.fullmatch(
                        "decision"[:len(candidate)], candidate, re.IGNORECASE
                    ) is not None
                    awaiting_colon = re.fullmatch(r"decision\s*", candidate, re.IGNORECASE)
                    if not partial and not awaiting_colon:
                        visible.append(self.pending)
                        self.pending = ""
                        self.mode = "visible"
        return "".join(visible)

    def finish(self) -> str:
        """Flush an incomplete ordinary prefix only after successful completion."""
        tail = self.pending
        self.pending = ""
        self.mode = "prefix"
        return tail
