from .guard import GuardResult, Verdict, check

__version__ = "0.2.0"

__all__ = ["GuardResult", "Verdict", "check", "check_cascade", "CascadeResult"]


def __getattr__(name):
    # Cascade pulls in torch/transformers; import it only when asked for.
    if name in ("check_cascade", "CascadeResult"):
        from . import cascade

        return getattr(cascade, name)
    raise AttributeError(name)
