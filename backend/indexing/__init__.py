"""Build and search a vector index of a target repository's code.

Steps: walk the files in scope, split them into chunks with Python's ast,
embed the chunks, and store them in a FAISS index under data/index/<repo>/.
The target repository is only read; nothing in it is imported or executed.
"""
