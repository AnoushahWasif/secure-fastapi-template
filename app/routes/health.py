from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """For load balancers and the Lambda adapter. No auth and nothing about the service's internals."""
    return {"status": "ok"}
