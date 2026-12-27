from fastapi import APIRouter, HTTPException, status

from app.core.config import get_settings
from app.schemas.auth import TokenResponse
from app.services.demo import start_visit

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/start", response_model=TokenResponse)
def start_demo() -> TokenResponse:
    """Entra a la demo como la empresa de muestra, con datos propios.

    Lo que haga esta visita no lo ve ninguna otra. No existe en produccion.
    """
    if get_settings().environment == "production":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No encontrado")
    return TokenResponse(access_token=start_visit())
