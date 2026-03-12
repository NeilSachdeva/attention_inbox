from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.db import engine, SessionLocal
from app.jobs.scheduler import start_scheduler, stop_scheduler
from app.models import Base
from app.routes import accounts, actions, auth, dashboard
from app.routes.auth import ensure_default_user
from app.settings import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        ensure_default_user(db)
    start_scheduler()
    yield
    stop_scheduler()


settings = get_settings()
app = FastAPI(title="Attention Inbox", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.app_secret_key)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(actions.router)
app.include_router(dashboard.router)
