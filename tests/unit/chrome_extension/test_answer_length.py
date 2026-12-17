import pytest

from ankify.chrome_extension.answer_length import count_fitting


@pytest.mark.parametrize(
    ("lengths", "max_characters", "count"),
    [
        ([], 10, 0),
        ([5, 5], 10, 2),
        ([5, 5, 1], 10, 2),
        ([50, 1], 10, 1),
        ([50, 50], None, 2),
    ],
)
def test_count_fitting(lengths, max_characters, count):
    assert count_fitting(lengths, max_characters) == count
