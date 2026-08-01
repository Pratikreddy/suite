# API v2 dependency contract

API v2 uses the real ASGI stack already installed in Suite's current runtime:
FastAPI 0.137.1, Starlette 1.2.1, Uvicorn 0.48.0, and Pydantic 2.13.4.
The repository-root `requirements.lock` is the only production lock. This file
records the boundary; it is not a second dependency source.

The root `./suite` command launches one Uvicorn worker through the closed
`web` service manifest. Release verification must keep these versions locked,
run the bound-server security suite, and refuse a development-server fallback.
