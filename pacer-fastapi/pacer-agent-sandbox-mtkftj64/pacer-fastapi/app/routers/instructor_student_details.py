from fastapi import Path, Depends
from sqlalchemy.orm import Session

@router = type("Router")  # stub - need proper router instance from instructor


def get_who_is(this): return this


