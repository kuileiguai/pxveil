"""Route modules, one per audience.

Each module owns an ``APIRouter`` and imports shared state from
``server.runtime``. Only ``admin`` reaches sideways into ``stage``, for the
console preview that intentionally reuses the business path.
"""
