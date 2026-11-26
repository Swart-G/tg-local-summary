"""Pure collection policy. Bundled into the .plugin before its Android adapter."""
from dataclasses import dataclass


@dataclass(frozen=True)
class UnreadSnapshot:
    account: int
    user: int
    dialog: int
    topic: int
    read_max: int
    top: int
    count: int


class HistoryWindow:
    """Descending Telegram pagination with immutable bounds and duplicate protection.

    Limits count messages, including textless media; they never silently count only text.
    A short server page is not evidence that the unread range has ended.
    """
    def __init__(self, lower=0, upper=0, limit=None):
        if lower < 0 or upper < 0 or (limit is not None and limit <= 0):
            raise ValueError("Invalid history bounds")
        self.lower, self.upper, self.limit = lower, upper, limit
        self.cursor = upper + 1 if upper else 0
        self.messages = {}
        self.done = False

    def accept(self, page):
        if self.done:
            return
        ids = [int(m["id"]) for m in page if int(m["id"]) > 0]
        if not ids:
            self.done = True
            return
        if not self.upper:
            self.upper = max(ids)
        oldest = min(ids)
        if self.cursor and oldest >= self.cursor:
            raise RuntimeError("HISTORY_STALLED")
        for message in page:
            mid = int(message["id"])
            if self.lower < mid <= self.upper:
                self.messages[mid] = message
        if self.limit and len(self.messages) >= self.limit:
            newest = sorted(self.messages, reverse=True)[:self.limit]
            self.messages = {mid: self.messages[mid] for mid in newest}
            self.done = True
        if oldest <= self.lower:
            self.done = True
        self.cursor = oldest

    def chronological(self):
        return [self.messages[mid] for mid in sorted(self.messages)]


def source_blocks(messages):
    """Keep all available text; report inaccessible media and service events separately."""
    import datetime
    blocks = []
    skipped = {"media": 0, "service": 0}
    for message in messages:
        if message.get("service"):
            skipped["service"] += 1
            continue
        text = message.get("text", "").strip()
        if not text:
            skipped["media"] += 1
            continue
        stamp = datetime.datetime.fromtimestamp(message["date"]).strftime("%d.%m.%Y %H:%M")
        author = " ".join(message.get("author", "Участник").split())[:120]
        label = f'[{message["id"]}] {stamp}, {author}'
        if message.get("reply"):
            label += f', ответ на [{message["reply"]}]'
        blocks.append({"label": label, "text": text})
    return blocks, skipped
