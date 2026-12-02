"""Competitive rank names for ``competitiveTier`` values."""

TIER_NAMES: dict[int, str] = {
    0: "Unranked",
    3: "Iron 1",
    4: "Iron 2",
    5: "Iron 3",
    6: "Bronze 1",
    7: "Bronze 2",
    8: "Bronze 3",
    9: "Silver 1",
    10: "Silver 2",
    11: "Silver 3",
    12: "Gold 1",
    13: "Gold 2",
    14: "Gold 3",
    15: "Platinum 1",
    16: "Platinum 2",
    17: "Platinum 3",
    18: "Diamond 1",
    19: "Diamond 2",
    20: "Diamond 3",
    21: "Ascendant 1",
    22: "Ascendant 2",
    23: "Ascendant 3",
    24: "Immortal 1",
    25: "Immortal 2",
    26: "Immortal 3",
    27: "Radiant",
}
"""The rank name for each ``competitiveTier`` value.

This is the numbering Riot has used since Episode 5, when Ascendant was added. Data from
earlier acts used lower numbers for Immortal and Radiant. Tiers 1 and 2 are unused.
"""


def tier_name(tier: int | None) -> str:
    """Return the rank name for a ``competitiveTier`` value.

    >>> tier_name(24)
    'Immortal 1'

    :param tier: A ``competitiveTier`` from a match player or leaderboard entry.
    :return: The rank name, or ``"Unknown"`` for a missing or unrecognized tier.
    """
    if tier is None:
        return "Unknown"
    return TIER_NAMES.get(tier, "Unknown")
