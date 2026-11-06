"""In-app search language (spec §8.2, plan §5.1).

    python AND (django OR fastapi) -стажёр 'data engineer' "Данил" back*

Precedence: OR < AND (also implicit) < NOT/-. Each atom becomes `search_vector @@ tsquery` with
both `russian` and `english` configurations, so word forms match like the collection filter.
`'phrase'` — the words in a row, with word forms; `"exact"` — literally these words in a row
(case-insensitive): the phrase query narrows by the index, a regex on the texts checks the words.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, func, literal, not_, or_
from sqlalchemy.sql.elements import ColumnElement as _CE

_TOKEN_RE = re.compile(
    r"""\s*(?:(?P<lp>\()|(?P<rp>\))|"(?P<exact>[^"]*)"|'(?P<phrase>[^']*)'|(?P<neg>-)(?=["'(])"""
    r"""|(?P<word>[^\s()"]+))"""
)
_WORD_CHARS_RE = re.compile(r"[\w+#.-]+")


class QuerySyntaxError(ValueError):
    def __init__(self, message: str, position: int) -> None:
        super().__init__(f"{message} (позиция {position + 1})")
        self.position = position


@dataclass(frozen=True)
class Term:
    text: str
    prefix: bool = False
    phrase: bool = False
    exact: bool = False  # `"..."`: no word forms; always with `phrase`


@dataclass(frozen=True)
class Not:
    node: "Node"


@dataclass(frozen=True)
class And:
    nodes: tuple["Node", ...]


@dataclass(frozen=True)
class Or:
    nodes: tuple["Node", ...]


Node = Term | Not | And | Or


@dataclass(frozen=True)
class _Tok:
    kind: str  # lp rp exact phrase word and or not
    value: str
    pos: int


def _tokenize(query: str) -> list[_Tok]:
    tokens, pos = [], 0
    while pos < len(query):
        if query[pos:].strip() == "":
            break
        m = _TOKEN_RE.match(query, pos)
        if not m or (m["word"] or "").startswith("'"):
            raise QuerySyntaxError("непарная кавычка", pos)
        start = m.start(m.lastgroup) if m.lastgroup else pos
        if m["neg"]:  # `-"фраза"`, `-(a OR b)`
            tokens.append(_Tok("not", "-", start))
        elif m["lp"]:
            tokens.append(_Tok("lp", "(", start))
        elif m["rp"]:
            tokens.append(_Tok("rp", ")", start))
        elif m["exact"] is not None:
            tokens.append(_Tok("exact", m["exact"], start))
        elif m["phrase"] is not None:
            tokens.append(_Tok("phrase", m["phrase"], start))
        else:
            word = m["word"]
            upper = word.upper()
            if upper in ("AND", "OR", "NOT"):
                tokens.append(_Tok(upper.lower(), word, start))
            elif word.startswith("-") and len(word) > 1:
                tokens.append(_Tok("not", "-", start))
                tokens.append(_Tok("word", word[1:], start + 1))
            else:
                tokens.append(_Tok("word", word, start))
        pos = m.end()
    if query.count('"') % 2:
        raise QuerySyntaxError("непарная кавычка", query.rfind('"'))
    return tokens


class _Parser:
    def __init__(self, tokens: list[_Tok], length: int) -> None:
        self.tokens, self.i, self.length = tokens, 0, length

    def peek(self) -> _Tok | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self) -> _Tok:
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def parse(self) -> Node:
        node = self.or_()
        if (tok := self.peek()) is not None:
            raise QuerySyntaxError(f"лишний символ {tok.value!r}", tok.pos)
        return node

    def or_(self) -> Node:
        nodes = [self.and_()]
        while (tok := self.peek()) and tok.kind == "or":
            self.take()
            nodes.append(self.and_())
        return nodes[0] if len(nodes) == 1 else Or(tuple(nodes))

    def and_(self) -> Node:
        nodes = [self.unary()]
        while (tok := self.peek()) and tok.kind not in ("or", "rp"):
            if tok.kind == "and":
                self.take()
            nodes.append(self.unary())
        return nodes[0] if len(nodes) == 1 else And(tuple(nodes))

    def unary(self) -> Node:
        tok = self.peek()
        if tok is None:
            raise QuerySyntaxError("запрос обрывается", self.length)
        if tok.kind == "not":
            self.take()
            return Not(self.unary())
        return self.atom()

    def atom(self) -> Node:
        tok = self.take()
        if tok.kind == "lp":
            node = self.or_()
            close = self.peek()
            if close is None or close.kind != "rp":
                raise QuerySyntaxError("не закрыта скобка", tok.pos)
            self.take()
            return node
        if tok.kind in ("phrase", "exact"):
            if not tok.value.strip():
                raise QuerySyntaxError("пустая фраза", tok.pos)
            return Term(tok.value.strip(), phrase=True, exact=tok.kind == "exact")
        if tok.kind == "word":
            prefix = tok.value.endswith("*")
            word = tok.value.rstrip("*")
            if not _WORD_CHARS_RE.search(word):
                raise QuerySyntaxError(f"пустое слово {tok.value!r}", tok.pos)
            return Term(word, prefix=prefix)
        raise QuerySyntaxError(f"ожидалось слово, а не {tok.value!r}", tok.pos)


def parse_query(query: str) -> Node | None:
    tokens = _tokenize(query)
    if not tokens:
        return None
    return _Parser(tokens, len(query)).parse()


def _tsquery(term: Term) -> ColumnElement:
    if term.phrase:
        return func.phraseto_tsquery("russian", term.text).op("||")(
            func.phraseto_tsquery("english", term.text)
        )
    if term.prefix:
        lexemes = _WORD_CHARS_RE.findall(term.text.lower())
        pattern = " & ".join(f"{re.sub(r'[^\w]', '', w) or 'x'}:*" for w in lexemes)
        return func.to_tsquery("russian", pattern).op("||")(func.to_tsquery("english", pattern))
    return func.plainto_tsquery("russian", term.text).op("||")(
        func.plainto_tsquery("english", term.text)
    )


def exact_pattern(text: str) -> str:
    """A Postgres regex: the words of `text` in a row, not inside longer words."""
    body = r"\s+".join(re.escape(w) for w in text.split())
    return rf"(?<![[:alnum:]_]){body}(?![[:alnum:]_])"


def _term_condition(term: Term, vector: _CE, texts: Sequence[_CE]) -> ColumnElement[bool]:
    query = _tsquery(term)
    found = vector.bool_op("@@")(query)
    if not term.exact:
        return found
    # A phrase of stop words only gives an empty tsquery that matches nothing — then regex only.
    pattern = literal(exact_pattern(term.text))
    return and_(
        or_(func.numnode(query) == 0, found),
        or_(*(text.op("~*")(pattern) for text in texts)),
    )


def compile_query(node: Node, vector: _CE, texts: Sequence[_CE]) -> ColumnElement[bool]:
    """`texts` — where `"exact"` terms look: the same fields as `vector` covers."""
    match node:
        case Term():
            return _term_condition(node, vector, texts)
        case Not(inner):
            return not_(compile_query(inner, vector, texts))
        case And(nodes):
            return and_(*(compile_query(n, vector, texts) for n in nodes))
        case Or(nodes):
            return or_(*(compile_query(n, vector, texts) for n in nodes))
    raise TypeError(node)


def positive_terms(node: Node, negated: bool = False) -> list[Term]:
    match node:
        case Term():
            return [] if negated else [node]
        case Not(inner):
            return positive_terms(inner, not negated)
        case And(nodes) | Or(nodes):
            return [t for n in nodes for t in positive_terms(n, negated)]
    return []


def rank_expression(node: Node, vector: _CE) -> ColumnElement[float]:
    """ts_rank_cd over the OR of all non-negated terms."""
    terms = positive_terms(node)
    if not terms:
        return literal(0.0)
    query = _tsquery(terms[0])
    for term in terms[1:]:
        query = query.op("||")(_tsquery(term))
    return func.ts_rank_cd(vector, query)
