"""Fast local contract tests. Cross-service checks are opt-in."""

from test_choices import Choices
from test_s01 import DiscoverTest
from test_s02 import InvokeTest
from test_selection import Select

__all__ = ["Choices", "DiscoverTest", "InvokeTest", "Select"]
