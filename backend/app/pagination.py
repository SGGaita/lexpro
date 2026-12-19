"""skip/limit paging for list endpoints.

The body stays a JSON array (so existing clients keep working); the total number of
matching rows is returned in the ``X-Total-Count`` header.
"""
from dataclasses import dataclass

from fastapi import Query, Response
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

MAX_LIMIT = 500
TOTAL_HEADER = "X-Total-Count"


@dataclass
class Page:
    skip: int
    limit: int


def page_params(
    skip: int = Query(0, ge=0, description="Rows to skip"),
    limit: int = Query(100, ge=1, le=MAX_LIMIT, description=f"Rows to return (max {MAX_LIMIT})"),
) -> Page:
    return Page(skip=skip, limit=limit)


async def paginate(db: AsyncSession, query: Select, page: Page, response: Response):
    """Run ``query`` for one page and set the total-count header. Two queries, whatever the size."""
    total = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    response.headers[TOTAL_HEADER] = str(total or 0)
    result = await db.execute(query.offset(page.skip).limit(page.limit))
    return result.all()
