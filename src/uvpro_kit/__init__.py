"""UV Pro Kit: program and control a BTECH UV-PRO over Bluetooth."""

import warnings

# benlink's package docstring has an invalid escape; Python warns the first time it compiles.
warnings.filterwarnings("ignore", message=".*invalid escape sequence", category=SyntaxWarning)

__version__ = "0.1.0"
