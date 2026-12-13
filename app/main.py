
from fastapi import FastAPI
from app.api.routes import router

app = FastAPI(
    title="Jobnova Job Source Agent",
    description=(
        "AI-powered discovery and verification "
        "of employer job listing pages."
    ),
    version="1.0.0"
)

app.include_router(router)


@app.get("/")
async def root():
    return {
        "message": "Welcome to Jobnova Job Source Agent",
        "documentation": "/docs",
        "health": "/health"
    }
