"""Override hooks-contrib ``hook-websockets.py`` for kuuki-pad.

The stock hook collects every ``websockets`` submodule (asyncio + sync + trio +
legacy server/client). kuuki-pad only uses ``websockets.connect`` (the lazy
top-level alias for ``websockets.asyncio.client``) and ``websockets.protocol``
from the peerjs fork; listing just the async client entry lets normal static
analysis pull its real dependencies and drops the unused variants.
"""

hiddenimports = ["websockets.asyncio.client"]