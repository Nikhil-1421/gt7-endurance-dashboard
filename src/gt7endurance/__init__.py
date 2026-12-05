__version__ = "0.3.0"

# which release a download was built as: the release build writes the tag into the package.
# from source there is none
try:
    from gt7endurance._build import BUILD as __build__
except ImportError:
    __build__ = ""
