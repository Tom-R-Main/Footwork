"""jevdual: a dual-process browser agent on top of browser-use.

System 1 is TypeSafe Jev, one speculative fan-out request per step. System 2 is
the stock browser-use LLM path. Hot paths run natively when ``jevdual._core`` is
importable and ``JEVDUAL_PURE_PY`` is not ``1``.
"""

# DemoGeek also imports the SDK directly, bypassing any executable wrapper.
from jevdual._build_info import SOURCE_COMMIT
from jevdual._native import BACKEND

__all__ = ["BACKEND", "__version__"]
__version__ = "0.0.1"

if SOURCE_COMMIT is not None:
    import os

    os.environ.update(
        CUA_DRIVER_EMBEDDED="1",
        CUA_DRIVER_RS_UPDATE_CHECK="false",
        CUA_DRIVER_RS_TELEMETRY_ENABLED="false",
        CUA_TELEMETRY="0",
        DO_NOT_TRACK="1",
    )
