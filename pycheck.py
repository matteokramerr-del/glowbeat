import sys

# Prints this Python's path if Glowbeat can use it: version 3.12 or newer, 64 bit.
if sys.version_info >= (3, 12) and sys.maxsize > 2 ** 32:
    print(sys.executable)
