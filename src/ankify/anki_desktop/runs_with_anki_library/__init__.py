"""Code for the separate Python environment that holds Anki's own library.

`import_and_sync.py` runs there as a script. ankify is not installed in that
environment, so the modules of this folder import only the standard library, the
`anki` package, and each other.
"""
