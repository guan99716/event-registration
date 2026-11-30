from fastapi import FastAPI
from app.api.auth import auth_router
from app.api.event import event_router

app = FastAPI()

app.include_router(auth_router)
app.include_router(event_router)


@app.get("/health")
def check_health():
    return {"status": "ok"}
