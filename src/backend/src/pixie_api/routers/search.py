from typing import Annotated

from fastapi import APIRouter, Path, Query

from pixie_api.deps import ClipDep, CurrentUserDep, CursorQuery, SessionDep
from pixie_api.errors import ApiError
from pixie_api.repositories import posts as posts_repo
from pixie_api.repositories import search as repo
from pixie_api.routers.pagination import id_page
from pixie_api.schemas.posts import TagPage
from pixie_api.schemas.search import SearchResults, SearchType
from pixie_api.services import hashtags
from pixie_api.services.clip import ClipRejectedError, ClipUnavailableError

router = APIRouter(tags=["search"])
HITS = 20
IMAGE_HITS = 30


@router.get("/search")
async def search(
    session: SessionDep,
    clip: ClipDep,
    _user: CurrentUserDep,
    q: Annotated[str, Query(max_length=200)] = "",
    type: Annotated[SearchType, Query()] = "hashtag",  # noqa: A002
) -> SearchResults:
    query = q.strip()
    if type == "hashtag":
        tag = hashtags.clean_query(query)
        hits = await repo.hashtags(session, tag, HITS) if tag else []
        return SearchResults(type=type, query=tag, hashtags=hits)
    if type == "user":
        name = query.lstrip("@").strip()
        users = await repo.users(session, name, HITS) if name else []
        return SearchResults(type=type, query=name, users=users)
    if not query:
        return SearchResults(type=type, query=query)
    # AI keresés: a szöveg CLIP-beágyazása, majd koszinusz-hasonlóság a képvektorokkal
    try:
        vec = await clip.embed_text(query)
    except ClipRejectedError:
        raise ApiError(422, "Invalid query", "a keresőkifejezés nem dolgozható fel") from None
    except ClipUnavailableError:
        raise ApiError(503, "AI search unavailable", "a CLIP szolgáltatás nem elérhető") from None
    return SearchResults(type=type, query=query, images=await repo.images(session, vec, IMAGE_HITS))


@router.get("/tags/{tag}/posts")
async def tag_posts(
    tag: Annotated[str, Path(min_length=1, max_length=64)],
    session: SessionDep,
    user: CurrentUserDep,
    cursor: CursorQuery = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
) -> TagPage:
    norm = hashtags.clean_query(tag)
    page = await id_page(
        session, user.id, cursor, limit, lambda b, n: posts_repo.tag_post_ids(session, norm, b, n)
    )
    return TagPage(
        tag=norm,
        post_count=await posts_repo.tag_post_count(session, norm),
        items=page.items,
        next_cursor=page.next_cursor,
    )
