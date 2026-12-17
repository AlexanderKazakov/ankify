"""The limit for the length of one tool answer."""


def count_fitting(lengths: list[int], max_characters: int | None) -> int:
    """How many items from the start of the list fit into `max_characters`.

    The first item always fits, so that one long item cannot block all others.
    """
    if max_characters is None:
        return len(lengths)
    total = 0
    for count, length in enumerate(lengths):
        total += length
        if total > max_characters:
            return max(count, 1)
    return len(lengths)
