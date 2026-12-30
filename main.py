"""
main.py — application entry point.
Registers all routers and mounts static files.
To add a new feature: create a router in routers/ and add one line here.

Run with:  uvicorn main:app --reload
"""
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from routers.chat         import router as chat_router
from routers.appointments import router as appointments_router
from routers.orders       import router as orders_router
from routers.contact      import router as contact_router
from routers.sessions     import router as sessions_router
from routers.phone        import router as phone_router
from routers.inventory    import router as inventory_router
from routers.tts          import router as tts_router
from routers.widget       import router as widget_router
from routers.admin        import router as admin_router

app = FastAPI(title="Happy Paws AI Support Platform", version="2.0",
              docs_url=None, redoc_url=None, openapi_url=None)

MAX_BODY_BYTES = 200_000


# No CORS headers on purpose: the widget runs in an iframe on our own address, so
# scripts on other websites never need to call this API directly.
@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH"):
        size = request.headers.get("content-length", "0")
        if not size.isdigit() or int(size) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Request too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Browsers check for a newer version each time, so text and translations never get out of step
    response.headers.setdefault("Cache-Control", "no-cache")
    if request.url.path.startswith("/admin"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path != "/widget":    # only the widget may be shown inside other websites
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    return response

@app.exception_handler(HTTPException)
async def on_http_error(request: Request, exc: HTTPException):
    """People opening a missing page get a proper 404 page; our own scripts still get JSON."""
    if exc.status_code == 404 and "text/html" in request.headers.get("accept", ""):
        return FileResponse("static/404.html", status_code=404)
    return await http_exception_handler(request, exc)

# ── Register all routers ───────────────────────────────────────────────────────
app.include_router(chat_router)
app.include_router(appointments_router)
app.include_router(orders_router)
app.include_router(contact_router)
app.include_router(sessions_router)
app.include_router(phone_router)
app.include_router(inventory_router)
app.include_router(tts_router)
app.include_router(widget_router)
app.include_router(admin_router)

# ── Serve frontend ─────────────────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
def index():
    """Sample store website with the chat widget (also at /demo)."""
    return FileResponse("static/demo.html")

@app.get("/chat")
def chat_page():
    """The chat on its own full page."""
    return FileResponse("static/index.html")
