"""Compatibility shim: masking now lives in ``neurons.privacy``. Every public name is re-exported here."""

from neurons.privacy import *  # noqa: F401,F403
from neurons.privacy import mask  # noqa: F401
