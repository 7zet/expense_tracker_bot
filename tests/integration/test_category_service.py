import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.categories import DEFAULT_CATEGORIES
from app.domain.enums import Language, SpaceType, TransactionKind
from app.services import CategoryService, SpaceService
from tests.integration.factories import make_user

pytestmark = pytest.mark.integration


async def test_seed_defaults_matches_domain_list(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    space = await SpaceService(db_session).create(user, name="X", space_type=SpaceType.PROJECT)
    categories = await CategoryService(db_session).list_for_space(space.id)

    assert [(c.emoji, c.name_uz, c.name_en, c.kind) for c in categories] == [
        (d.emoji, d.name_uz, d.name_en, d.kind) for d in DEFAULT_CATEGORIES
    ]
    groceries = categories[0]
    assert groceries.name(Language.UZ) == "Oziq-ovqat"
    assert groceries.name(Language.EN) == "Groceries"


async def test_categories_are_per_space(db_session: AsyncSession) -> None:
    user = await make_user(db_session)
    spaces = SpaceService(db_session)
    a = await spaces.create(user, name="A", space_type=SpaceType.TEAM)
    b = await spaces.create(user, name="B", space_type=SpaceType.TEAM)
    service = CategoryService(db_session)
    ids_a = {c.id for c in await service.list_for_space(a.id)}
    ids_b = {c.id for c in await service.list_for_space(b.id)}
    assert ids_a.isdisjoint(ids_b)
    assert len(await service.list_for_space(a.id, kind=TransactionKind.INCOME)) == 4
