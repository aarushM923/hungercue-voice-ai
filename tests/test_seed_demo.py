from hungercue.db.repo import Repo
from scripts.seed_demo import SHELTERS, VOLUNTEERS, seed


async def test_seed_adds_demo_rows_once(repo: Repo) -> None:
    assert await seed(repo) == (3, 3)
    await seed(repo)  # running it again must not create duplicates
    assert len(await repo.active_shelters()) == 3
    # Only numbers from the 555-01xx range reserved for fiction: nobody real gets a text.
    assert all("55501" in x["phone"] for x in SHELTERS + VOLUNTEERS)
