SUITS = {"hearts": 0, "diamonds": 1, "clubs": 2, "spades": 3}
RANK_CHARS = {10: "T", 11: "J", 12: "Q", 13: "K", 14: "A"}
SUIT_CHARS = "hdcs"

HIGH_CARD, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE, QUADS, STRAIGHT_FLUSH = range(9)
CATEGORY_NAMES = ["high card", "pair", "two pair", "three of a kind", "straight",
                  "flush", "full house", "four of a kind", "straight flush"]


def make_card(rank: int, suit: int) -> int:
    return (rank - 2) * 4 + suit


def rank_of(card: int) -> int:
    return (card >> 2) + 2


def suit_of(card: int) -> int:
    return card & 3


def parse_card(card_dict: dict):
    rank, suit = card_dict.get("rank"), card_dict.get("suit")
    if not isinstance(rank, int) or suit not in SUITS:
        return None
    return make_card(rank, SUITS[suit])


def parse_cards(card_dicts) -> list:
    cards = [parse_card(c) for c in (card_dicts or [])]
    return [c for c in cards if c is not None]


def card_str(card: int) -> str:
    r = rank_of(card)
    return RANK_CHARS.get(r, str(r)) + SUIT_CHARS[suit_of(card)]


def _pack(category: int, ranks) -> int:
    score = category
    ranks = list(ranks)[:5]
    ranks += [0] * (5 - len(ranks))
    for r in ranks:
        score = (score << 4) | r
    return score


def category_of(score: int) -> int:
    return score >> 20


def _straight_high(mask: int) -> int:
    if mask & (1 << 14):
        mask |= 1 << 1
    for high in range(14, 4, -1):
        need = 0b11111 << (high - 4)
        if mask & need == need:
            return high
    return 0


def evaluate(cards) -> int:
    rank_counts = [0] * 15
    suit_counts = [0, 0, 0, 0]
    suit_masks = [0, 0, 0, 0]
    mask = 0
    for c in cards:
        r, s = (c >> 2) + 2, c & 3
        rank_counts[r] += 1
        suit_counts[s] += 1
        suit_masks[s] |= 1 << r
        mask |= 1 << r

    flush_mask = 0
    for s in range(4):
        if suit_counts[s] >= 5:
            flush_mask = suit_masks[s]
            high = _straight_high(flush_mask)
            if high:
                return _pack(STRAIGHT_FLUSH, [high])
            break

    quads, trips, pairs, singles = [], [], [], []
    for r in range(14, 1, -1):
        n = rank_counts[r]
        if n == 4:
            quads.append(r)
        elif n == 3:
            trips.append(r)
        elif n == 2:
            pairs.append(r)
        elif n == 1:
            singles.append(r)

    if quads:
        q = quads[0]
        kicker = max([r for r in range(2, 15) if rank_counts[r] and r != q], default=0)
        return _pack(QUADS, [q, kicker])
    if trips and (len(trips) >= 2 or pairs):
        t = trips[0]
        second = max(trips[1] if len(trips) > 1 else 0, pairs[0] if pairs else 0)
        return _pack(FULL_HOUSE, [t, second])
    if flush_mask:
        return _pack(FLUSH, [r for r in range(14, 1, -1) if flush_mask & (1 << r)][:5])
    high = _straight_high(mask)
    if high:
        return _pack(STRAIGHT, [high])
    if trips:
        t = trips[0]
        kickers = [r for r in range(14, 1, -1) if rank_counts[r] and r != t][:2]
        return _pack(TRIPS, [t] + kickers)
    if len(pairs) >= 2:
        p1, p2 = pairs[0], pairs[1]
        kicker = max([r for r in range(2, 15) if rank_counts[r] and r not in (p1, p2)], default=0)
        return _pack(TWO_PAIR, [p1, p2, kicker])
    if pairs:
        p = pairs[0]
        return _pack(PAIR, [p] + [r for r in singles if r != p][:3])
    return _pack(HIGH_CARD, singles[:5])
