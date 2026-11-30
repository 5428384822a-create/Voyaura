from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import record_media
from app.auth import get_actor
from app.auth import router as auth_router
from app.config import settings
from app.errors import install_error_handlers
from app.routers import (
    accounts,
    agent,
    check_ins,
    city_memories,
    city_tools,
    health,
    image_generation,
    map_overview,
    media_uploads,
    private_media,
    route_tools,
    system_status,
    trip_records,
    trip_stories,
    trips,
    users,
    version,
    xiaoxi_planning,
)

app = FastAPI(
    title="Voyaura API",
    version="0.1.0",
    description="Map-first travel memories and Xiaoxi companion API.",
)

install_error_handlers(app)


@app.middleware("http")
async def private_response_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(system_status.router, prefix="/api/v1")
app.include_router(health.router)
app.include_router(version.router)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(accounts.router, prefix="/api/v1")
app.include_router(private_media.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(agent.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(users.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(map_overview.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(check_ins.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(city_tools.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(route_tools.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(city_memories.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(media_uploads.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(image_generation.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(trips.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(record_media.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(trip_records.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(trip_stories.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
app.include_router(xiaoxi_planning.router, prefix="/api/v1", dependencies=[Depends(get_actor)])
