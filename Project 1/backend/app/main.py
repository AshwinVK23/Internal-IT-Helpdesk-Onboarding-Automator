from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db import models
from app.db.database import Base, engine
from app.routers import audit, auth, onboarding, tickets
from app.services.sla import run_sla_breach_job


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        run_sla_breach_job,
        "interval",
        minutes=5,
        id="sla_breach_check",
        replace_existing=True,
    )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Internal IT Helpdesk & Onboarding Automator", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(tickets.router)
app.include_router(onboarding.router)
app.include_router(audit.router)


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
