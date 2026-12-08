"""The engine API version the sidecar is written against (``vstudio.project.API_VERSION``).

The desk ships with the engine of the same commit, so the two always match in a packaged app. A development
checkout pointed at another engine (VSTUDIO_ENGINE_PATH) fails the start with ``engine-mismatch`` and says which
versions met, instead of answering with a reduced copy of the engine inside the sidecar.
"""

ENGINE_API_VERSION = 1


class EngineMismatch(ImportError):
    code = "engine-mismatch"

    def __init__(self, found):
        self.found = found
        super().__init__(f"engine-mismatch: this desk needs video engine API {ENGINE_API_VERSION}, the engine at hand "
                         f"has {found if found is not None else 'none (older than the handshake)'}; use the engine "
                         f"of the same commit as the desk")


def engine_api_version():
    import vstudio.project as P
    return getattr(P, "API_VERSION", None)


def check():
    """Raise EngineMismatch unless the importable engine speaks ENGINE_API_VERSION; -> the version."""
    found = engine_api_version()
    if found != ENGINE_API_VERSION:
        raise EngineMismatch(found)
    return found
