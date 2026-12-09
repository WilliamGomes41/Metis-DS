"""Read contract for source facts checked by their existing producer."""

from abc import abstractmethod
from collections.abc import Mapping


class VerifiedSourceFacts(Mapping):
    """A read-only projection of an object and its checked source facts."""

    @property
    @abstractmethod
    def proof(self) -> Mapping:
        """Return the facts bound to the projected object."""
