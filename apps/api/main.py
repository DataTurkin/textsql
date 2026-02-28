import uvicorn
from fastapi import FastAPI
from apps.api.utils.logging import setup_logging
from apps.api.routers import ask, context, execute, generate

app = FastAPI(title="TextSQL API", version="0.1.0")
setup_logging()
app.include_router(context.router, prefix="/v1")
app.include_router(generate.router, prefix="/v1")
app.include_router(execute.router, prefix="/v1")
app.include_router(ask.router, prefix="/v1")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
