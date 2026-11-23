
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.users import UserCreate, UserListResponse, UserResponse
from app.services.users import create_user, get_all_users, get_user_by_id


router = APIRouter(tags=["Users"])


@router.post(
    "/",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user_api(
    payload: UserCreate,
    db: AsyncSession = Depends(get_session),
):
    return await create_user(db, payload)

# Get All Users
@router.get("/", response_model=UserListResponse)
async def get_all_users_api(
    db: AsyncSession = Depends(get_session),
):
    users = await get_all_users(db)
    return UserListResponse(count=len(users), items=users)


# Get User By ID
@router.get("/{user_id}", response_model=UserResponse)
async def get_user_by_id_api(
    user_id: int,
    db: AsyncSession = Depends(get_session),
):
    return await get_user_by_id(db, user_id)
