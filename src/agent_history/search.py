from __future__ import annotations

from collections.abc import Sequence

from agent_history.models import SessionRecord


def _token_score(token: str, target: str) -> int | None:
    """Return a positive fuzzy match score for `token` in `target`, or None if no match."""
    if not token:
        return 0
    if not target:
        return None
    low_target = target.lower()
    idx = low_target.find(token)
    if idx != -1:
        bonus = 100
        if idx == 0 or low_target[idx - 1] in (" ", "/", "-", "_", "."):
            bonus += 30
        if low_target == token:
            bonus += 50
        return bonus - min(idx, 40)

    # Subsequence fuzzy match with consecutive-character bonus.
    pos = 0
    score = 0
    streak = 0
    for ch in token:
        found = low_target.find(ch, pos)
        if found == -1:
            return None
        if found == pos:
            streak += 1
            score += 12 + streak * 4
        else:
            streak = 0
            if found == 0 or low_target[found - 1] in (" ", "/", "-", "_", "."):
                score += 10
            else:
                score += 4
        pos = found + 1
    return score


def score_session(query: str, session: SessionRecord) -> int | None:
    """Score a session against a whitespace-separated fuzzy query."""
    tokens = [tok for tok in query.strip().lower().split() if tok]
    if not tokens:
        return 0

    fields: tuple[tuple[str, int], ...] = (
        (session.title, 4),
        (session.tag, 3),
        (session.display_cwd, 2),
        (session.git_branch, 2),
        (session.session_id, 2),
        (session.preview, 1),
    )

    total = 0
    for token in tokens:
        best: int | None = None
        for text, weight in fields:
            matched = _token_score(token, text)
            if matched is not None:
                weighted = matched * weight
                if best is None or weighted > best:
                    best = weighted
        if best is None:
            return None
        total += best
    return total


def filter_and_rank_sessions(
    sessions: Sequence[SessionRecord],
    *,
    query: str = "",
    agent_filter: str = "all",
    home_filter: str = "all",
) -> list[SessionRecord]:
    """Filter by agent/home and rank by fuzzy score then recency."""
    scored: list[tuple[int, float, SessionRecord]] = []
    for session in sessions:
        if agent_filter != "all" and session.agent != agent_filter:
            continue
        if home_filter != "all" and session.tag != home_filter and session.home_name != home_filter:
            continue
        match_score = score_session(query, session)
        if match_score is None:
            continue
        scored.append((match_score, session.updated_at, session))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored]
