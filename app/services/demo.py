"""La demo: cada visita trabaja sobre su propia copia de los datos.

Todas las visitas entran como la misma empresa. Si compartieran la base, la
primera que acepta la propuesta se la quita a las demas. Por eso cada una
recibe un archivo SQLite copiado de una base recien sembrada, y su token dice
cual es. La base del servidor (DATABASE_URL) no se toca.
"""

import shutil
import time
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from threading import Lock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.database import Base
from app.core.security import create_access_token
from app.models.proposal import CompensationProposal
from app.models.user import User
from app.services.proposals import respond

COMPANY_EMAIL = "sofia@quadra.com"
# Cada copia pesa unos 200 KB. Pasado el tope se borra la mas vieja.
MAX_VISITS = 300

_lock = Lock()
# Dia en que este proceso sembro la base. Se rehace cada dia para que los
# vencimientos, que son relativos a hoy, no queden viejos.
_seeded_on: date | None = None


@lru_cache(maxsize=MAX_VISITS)
def _factory(path: Path) -> sessionmaker[Session]:
    engine = create_engine(f"sqlite:///{path}", poolclass=NullPool)
    return sessionmaker(
        bind=engine, autocommit=False, autoflush=False, info={"demo": True}
    )


def _visit_path(visit: str) -> Path:
    return Path(get_settings().demo_dir) / f"visita-{visit}.db"


def open_session(visit: str) -> Session | None:
    """Sesion sobre la copia de una visita, o None si ya no existe."""
    path = _visit_path(visit)
    return _factory(path)() if path.exists() else None


def start_visit() -> str:
    """Crea la copia de una visita nueva y devuelve su token de acceso."""
    global _seeded_on
    folder = Path(get_settings().demo_dir)
    base = folder / "base.db"
    visit = uuid.uuid4().hex
    with _lock:
        if _seeded_on != date.today() or not base.exists():
            folder.mkdir(parents=True, exist_ok=True)
            _seed(base)
            _seeded_on = date.today()
        _drop_old_visits(folder)
        shutil.copyfile(base, _visit_path(visit))

    with _factory(_visit_path(visit))() as db:
        user = _company_user(db)
        return create_access_token(user.id, user.role.value, demo_visit=visit)


def _company_user(db: Session) -> User:
    return db.scalars(select(User).where(User.email == COMPANY_EMAIL)).one()


def _seed(base: Path) -> None:
    # Se importan aca porque la API depende de este modulo para abrir sesiones.
    from app.api.companies import get_my_chains
    from scripts import seed_base, seed_demo

    draft = base.with_suffix(".tmp")
    draft.unlink(missing_ok=True)
    engine = create_engine(f"sqlite:///{draft}", poolclass=NullPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, info={"demo": True}
    )
    seed_base.run(factory)
    seed_demo.run(fresh=False, session_factory=factory)

    # La visita encuentra una propuesta ya compensada, con su acta, y otra
    # lista para aceptar. Pedir las cadenas es lo que materializa propuestas.
    with factory() as db:
        user = _company_user(db)
        first = get_my_chains(user, db)[0]
        proposal = db.get_one(CompensationProposal, first.proposal_id)
        respond(db, proposal, user.company_id, "accept")
        db.commit()
        get_my_chains(user, db)
    draft.replace(base)


def _drop_old_visits(folder: Path) -> None:
    """Borra las copias cuyo token ya vencio y las que pasan el tope."""
    expired = time.time() - get_settings().access_token_expire_minutes * 60
    visits = sorted(folder.glob("visita-*.db"), key=lambda p: p.stat().st_mtime)
    extra = len(visits) - MAX_VISITS + 1
    for i, path in enumerate(visits):
        if i < extra or path.stat().st_mtime < expired:
            path.unlink(missing_ok=True)
