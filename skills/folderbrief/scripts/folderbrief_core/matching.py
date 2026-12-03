"""Trace literal rules through differently wrapped prose while retaining locations."""
import bisect
import difflib
import re
import unicodedata
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import NamedTuple

PROSE = {".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc", ".pdf"}
SENTENCE_END = re.compile(r"[。！？!?；;]+|(?<=\.)\s+(?=[^\d])")
STRUCTURE = re.compile(r"^\s*(?:#{1,6}\s|[-+*]\s|\d+[.)]\s|>|[|]|`{3,}|~{3,})")
FINISHED = re.compile(r"""[。！？!?；;.:：]["'”’」』)]*$""")
FIELD = re.compile(r"^([^:|=\t]{2,55}?)\s*(?::|=|\|)\s*\S")


def normalized(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"^\s*(?:#{1,6}\s+|[-*+]\s+|>\s*)+", "", text)
    text = " ".join(text.split())
    return re.sub(r" ?:(?![/:]) ?", ":", text)


def label_of(text):
    found = FIELD.match(text)
    return found.group(1).strip() if found else ""


def east_asian(ch):
    return ("\u3400" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff"
            or "\uac00" <= ch <= "\ud7af")


def distinctive(text):
    if len(text) > 500:
        return False
    field = label_of(text)
    words = re.findall(r"[^\W\d_]+", text)
    named = bool(field and (sum(c.isalpha() for c in field) >= 3 or sum(map(east_asian, field)) >= 2))
    return named or sum(map(east_asian, text)) >= 4 or (len(words) >= 2 and sum(map(len, words)) >= 6)


class Rule(NamedTuple):
    text: str
    start: int
    end: int


@dataclass
class Block:
    text: str
    starts: list
    rows: list

    def span(self, start, end):
        return (self.rows[bisect.bisect_right(self.starts, start) - 1],
                self.rows[bisect.bisect_right(self.starts, end - 1) - 1])


def joiner(a, b):
    # CJK wraps can divide a word without inserting a space in the source prose.
    return "" if east_asian(a) and east_asian(b) else " "


def blocks(doc):
    wrap = doc.path.suffix.lower() in PROSE
    group = None
    may_continue = False
    fence = ""
    for i, line in enumerate(doc.lines):
        text = normalized(line)
        stripped = line.lstrip()
        marker = re.match(r"^(`{3,}|~{3,})", stripped) if wrap else None
        in_code = bool(fence or marker)
        if marker:
            token = marker.group(1)
            if not fence:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = ""
        starts_entry = STRUCTURE.match(line) or label_of(text)
        cross_page = (i and doc.path.suffix.lower() == ".pdf"
                      and doc.locator(i).split(".")[0] != doc.locator(i - 1).split(".")[0])
        continues = (text and group and may_continue and not starts_entry and not in_code
                     and not cross_page and len(group.text) + len(text) < 8000)
        if continues:
            gap = joiner(group.text[-1], text[0])
            group.starts.append(len(group.text) + len(gap))
            group.rows.append(i)
            group.text += gap + text
        else:
            if group:
                yield group
            group = Block(text, [0], [i]) if text else None
        may_continue = (wrap and bool(text) and not in_code and not label_of(text)
                        and not stripped.startswith(("#", "|", ">"))
                        and not FINISHED.search(text) and not line.endswith("  "))
    if group:
        yield group


def rules_in(groups):
    result = []
    for group in groups:
        left = 0
        for boundary in [*SENTENCE_END.finditer(group.text), None]:
            right = boundary.start() if boundary else len(group.text)
            segment = group.text[left:right]
            text = segment.strip(" \t。.!?：:，,")
            if text and distinctive(text):
                offset = left + segment.index(text)
                first, last = group.span(offset, offset + len(text))
                result.append(Rule(text, first, last))
            if boundary:
                left = boundary.end()
    return result


def word_char(ch):
    return (ch.isalnum() and not east_asian(ch)) or ch == "_"


def boundaries_ok(haystack, start, end, phrase):
    if start and word_char(phrase[0]) and word_char(haystack[start - 1]):
        return False
    if end < len(haystack) and word_char(phrase[-1]) and word_char(haystack[end]):
        return False
    return not (phrase[-1].isascii() and phrase[-1].isdigit() and end + 1 < len(haystack)
                and haystack[end] in ".," and haystack[end + 1].isdigit())


class LiteralIndex:
    """Aho–Corasick trie. Each normalized block is scanned once for all old rules."""
    def __init__(self, phrases):
        self.edges = [{}]
        self.fail = [0]
        self.outputs = [[]]
        for phrase in phrases:
            node = 0
            for ch in phrase:
                child = self.edges[node].get(ch)
                if child is None:
                    child = len(self.edges)
                    self.edges[node][ch] = child
                    self.edges.append({})
                    self.fail.append(0)
                    self.outputs.append([])
                node = child
            self.outputs[node].append(phrase)
        queue = deque(self.edges[0].values())
        while queue:
            node = queue.popleft()
            for ch, child in self.edges[node].items():
                queue.append(child)
                back = self.fail[node]
                while back and ch not in self.edges[back]:
                    back = self.fail[back]
                self.fail[child] = self.edges[back].get(ch, 0)
                self.outputs[child].extend(self.outputs[self.fail[child]])

    def matches(self, text):
        node = 0
        for end, ch in enumerate(text, 1):
            while node and ch not in self.edges[node]:
                node = self.fail[node]
            node = self.edges[node].get(ch, 0)
            for phrase in self.outputs[node]:
                start = end - len(phrase)
                if boundaries_ok(text, start, end, phrase):
                    yield phrase, start, end


def near_pairs(before, after):
    """Only suggest a wording alignment when both sides have a clear best candidate."""
    def best(values):
        values.sort(reverse=True)
        if values and values[0][0] >= .65 and (len(values) == 1 or values[0][0] - values[1][0] >= .08):
            return values[0][1]
        return None

    nearby = {}
    matcher = difflib.SequenceMatcher(None, [r.text for r in before], [r.text for r in after])
    for op, a, b, c, d in matcher.get_opcodes():
        if op != "replace" or (b - a) * (d - c) > 1024:
            continue
        left_scores, right_scores = defaultdict(list), defaultdict(list)
        for i in range(a, b):
            for j in range(c, d):
                left, right = before[i].text, after[j].text
                if label_of(left) and label_of(right) and label_of(left) != label_of(right):
                    continue
                score = difflib.SequenceMatcher(None, left, right).ratio()
                left_scores[i].append((score, j))
                right_scores[j].append((score, i))
        choices = {j: best(scores) for j, scores in right_scores.items()}
        for i, scores in left_scores.items():
            j = best(scores)
            if j is not None and choices[j] == i:
                nearby[i] = after[j]
    return nearby


def compare_versions(old, new):
    before = rules_in(blocks(old))
    new_blocks = list(blocks(new))
    after = rules_in(new_blocks)
    old_texts, new_texts = {r.text for r in before}, {r.text for r in after}
    # A sentence may have moved or may now be quoted inside a longer rule.
    removed = old_texts - new_texts
    if removed:
        index = LiteralIndex(removed)
        for block in new_blocks:
            removed.difference_update(t for t, _, _ in index.matches(block.text))
    added = [r for r in after if r.text not in old_texts]
    previous_labels = Counter(label_of(r.text) for r in before)
    by_label = defaultdict(list)
    for rule in after:
        key = label_of(rule.text)
        if key:
            by_label[key].append(rule)
    nearby = near_pairs(before, after)
    changes = {}
    for pos, rule in enumerate(before):
        if rule.text not in removed or rule.text in changes:
            continue
        key = label_of(rule.text)
        matches = by_label.get(key, [])
        if key and previous_labels[key] == len(matches) == 1:
            changes[rule.text] = (rule, matches[0], "field")
        else:
            changes[rule.text] = (rule, nearby.get(pos), "similar" if pos in nearby else "unpaired")
    return changes, added


def find_copies(docs, changes):
    if not changes:
        return []
    index = LiteralIndex(changes)
    found = []
    for doc in docs:
        seen = set()
        for group in blocks(doc):
            for text, start, end in index.matches(group.text):
                first, last = group.span(start, end)
                seen.add((first, last, text))
        found.extend((doc, first, last, text) for first, last, text in sorted(seen))
    return sorted(found, key=lambda hit: (hit[0].name, hit[1], hit[2], hit[3]))
