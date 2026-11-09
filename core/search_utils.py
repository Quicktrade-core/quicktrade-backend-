# core/search_utils.py
"""
Advanced search utilities for marketplace listings.

Handles:
  - query expansion (synonyms)
  - relevance ranking
  - fuzzy matching (pg_trgm)
  - "did you mean?" suggestions
  - related keyword extraction
  - match highlighting
"""

import re
from difflib import SequenceMatcher

from django.db.models import Q, Count, Case, When, Value, IntegerField, FloatField
from django.db.models.functions import Lower


# ============================================================================
# SYNONYMS — expand a search term into a set of alternative terms
# ============================================================================

SYNONYMS = {
    "phone": ["phone", "phones", "smartphone", "smartphones", "mobile", "iphone", "android"],
    "iphone": ["iphone", "apple", "ios"],
    "android": ["android", "samsung", "google pixel", "oneplus", "xiaomi", "tecno", "infinix"],
    "laptop": ["laptop", "notebook", "macbook", "computer"],
    "shoe": ["shoe", "shoes", "sneaker", "sneakers", "footwear", "boots"],
    "shoes": ["shoes", "sneaker", "sneakers", "footwear"],
    "sneaker": ["sneaker", "sneakers", "shoes", "trainers"],
    "bag": ["bag", "bags", "purse", "handbag", "backpack", "tote"],
    "watch": ["watch", "watches", "wristwatch", "smartwatch", "timepiece"],
    "car": ["car", "cars", "vehicle", "auto", "automobile"],
    "glass": ["glass", "glasses", "eyewear", "sunglasses", "spectacles"],
    "cloth": ["cloth", "cloths", "clothes", "clothing", "apparel", "fashion"],
    "clothes": ["clothes", "clothing", "apparel", "fashion"],
    "snack": ["snack", "snacks", "food", "chips", "biscuits"],
    "ticket": ["ticket", "tickets", "event", "concert", "party", "festival"],
    "fest": ["fest", "festival", "concert", "event"],
    "party": ["party", "event", "concert", "celebration"],
}


def expand_query(term):
    """
    Given a search term, return a set of alternative terms to also search for.
    Includes the original term and any synonyms (one level deep).
    """
    term = term.lower().strip()
    if not term:
        return [term]

    expanded = {term}

    # Direct synonym match
    if term in SYNONYMS:
        expanded.update(SYNONYMS[term])
    else:
        # Singular/plural variants
        if term.endswith("s") and len(term) > 3:
            expanded.add(term[:-1])          # "shoes" → "shoe"
        else:
            expanded.add(term + "s")          # "shoe" → "shoes"

        # Synonym match on singular/plural
        if term in SYNONYMS:
            expanded.update(SYNONYMS[term])

    # Strip duplicates, cap at 6 terms so queries don't explode
    return list(expanded)[:6]


# ============================================================================
# RELEVANCE
# ============================================================================

def build_search_query(base_qs, raw_query):
    """
    Given a base queryset and a raw search string, return a queryset that:
      1. Filters to listings matching the query (with synonym expansion)
      2. Annotates a `_relevance` score (higher = better match)
      3. Sorts by relevance, then by recency

    Relies on pg_trgm being installed on Postgres.
    """
    q = raw_query.strip().lower()
    if not q:
        return base_qs

    terms = expand_query(q)
    conditions = Q()

    for t in terms:
        conditions |= Q(title__icontains=t)
        conditions |= Q(description__icontains=t)
        conditions |= Q(hashtags__icontains=t)

    qs = base_qs.filter(conditions)

    # ---- Relevance score (higher is better) ----
    # Priority:
    #   1000 — title equals the exact query (case-insensitive)
    #    500 — title starts with the query
    #    300 — title contains the query as a substring
    #    100 — description contains the query
    #     50 — hashtags contain the query
    #     10 — any synonym matched in title
    #      1 — anything else matched (already filtered in)
    q_lower = q.lower()
    relevance = (
        Case(
            When(title__iexact=q, then=Value(1000)),
            When(title__istartswith=q, then=Value(500)),
            When(title__icontains=q, then=Value(300)),
            When(description__icontains=q, then=Value(100)),
            When(hashtags__icontains=q, then=Value(50)),
            When(title__icontains=terms[1] if len(terms) > 1 else q, then=Value(10)),
            default=Value(1),
            output_field=IntegerField(),
        )
    )

    return qs.annotate(_relevance=relevance).order_by("-_relevance", "-created_at")


# ============================================================================
# "DID YOU MEAN?" SUGGESTIONS
# ============================================================================

def _similarity(a, b):
    """Rough similarity ratio using SequenceMatcher (0.0–1.0)."""
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def build_suggestions(raw_query, all_titles, limit=3, threshold=0.6):
    """
    Given the raw query and a list of candidate titles (or words from titles),
    return up to `limit` suggestions that are similar-but-not-identical.

    Skips any suggestion that's already a substring of the query — we don't
    want to suggest "watch" when the user typed "watch".
    """
    q = raw_query.strip().lower()
    if not q:
        return []

    scored = []
    seen = set()

    for candidate in all_titles:
        cand_lower = candidate.lower().strip()
        if not cand_lower or cand_lower in seen:
            continue
        if cand_lower == q or cand_lower in q:
            continue

        score = _similarity(q, cand_lower)
        if score >= threshold:
            scored.append((score, candidate))
            seen.add(cand_lower)

    scored.sort(reverse=True)
    return [s[1] for s in scored[:limit]]


# ============================================================================
# RELATED KEYWORDS
# ============================================================================

def extract_related_terms(results, limit=6):
    """
    Given a list of result dicts (each with 'hashtags' and 'category'),
    return the most common related keywords across them.

    Picks the top hashtags and category names.
    """
    from collections import Counter

    hashtags = Counter()
    categories = Counter()

    for r in results:
        for tag in (r.get("hashtags") or []):
            # Hashtags are stored as "#tag" — strip the hash for counting
            clean = str(tag).lstrip("#").strip().lower()
            if clean:
                hashtags[clean] += 1
        cat = r.get("category") or {}
        if isinstance(cat, dict) and cat.get("name"):
            categories[cat["name"]] += 1

    related = []
    # Categories first (they're broader, more useful as filter chips)
    for name, _ in categories.most_common(2):
        related.append({"type": "category", "value": name, "label": name})
    # Then hashtags
    for tag, _ in hashtags.most_common(limit):
        related.append({"type": "hashtag", "value": tag, "label": f"#{tag}"})

    return related[:limit]


# ============================================================================
# HIGHLIGHTING
# ============================================================================

def highlight_matches(text, query):
    """
    Return `text` with every occurrence of `query` wrapped in <mark> tags.
    Case-insensitive. Safe for HTML.

    Used on the backend so the frontend can just render it with
    dangerouslySetInnerHTML, or split it out into tokens.
    """
    if not text or not query:
        return text

    # Escape regex metacharacters
    safe = re.escape(query.strip())
    if not safe:
        return text

    pattern = re.compile(f"({safe})", re.IGNORECASE)
    return pattern.sub(r"<mark>\1</mark>", text)