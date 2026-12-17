import asyncio

from ankify.app_users import AppUsers


async def _find_or_create(
    app_users: AppUsers, account_id: str, email: str = "a@example.com"
):
    return await app_users.find_or_create(
        sign_in_provider="google", provider_account_id=account_id, email=email
    )


async def test_same_account_is_the_same_app_user(database):
    app_users = AppUsers(database)

    first = await _find_or_create(app_users, "1")
    second = await _find_or_create(app_users, "1")
    other_account = await _find_or_create(app_users, "2")

    assert first == second
    assert other_account != first


async def test_changed_email_address_keeps_the_app_user(database):
    app_users = AppUsers(database)

    before = await _find_or_create(app_users, "1", "old@example.com")
    after = await _find_or_create(app_users, "1", "new@example.com")

    assert before == after
    assert await database.fetchval("SELECT email FROM app_users") == "new@example.com"


async def test_parallel_first_requests_create_one_app_user(database):
    app_users = AppUsers(database)

    ids = await asyncio.gather(*(_find_or_create(app_users, "1") for _ in range(10)))

    assert len(set(ids)) == 1
    assert await database.fetchval("SELECT count(*) FROM app_users") == 1
