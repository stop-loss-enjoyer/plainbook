#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Two rules of the code itself, read off its source: the standard library is
the whole toolbox, and nothing points back up at the server."""
import ast
import os
import sys
import unittest

PACKAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "plainbook")


def imports():
    """(file, module) of every import, the ones inside a function included;
    a module of the package is written "plainbook.<name>"."""
    for name in sorted(os.listdir(PACKAGE)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(PACKAGE, name), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    yield name, a.name
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    base = f"plainbook.{base}".rstrip(".")
                if base == "plainbook":
                    for a in node.names:
                        yield name, f"plainbook.{a.name}"
                else:
                    yield name, base


class Source(unittest.TestCase):
    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "Python 3.10 and up")
    def test_nothing_outside_the_standard_library_is_imported(self):
        """A package that looks harmless today is an install failure in five
        years, and the journal no longer opens (invariant 6)."""
        foreign = [(f, m) for f, m in imports()
                   if m.split(".")[0] not in sys.stdlib_module_names | {"plainbook"}]
        self.assertEqual(foreign, [])

    def test_only_the_entry_imports_the_server(self):
        """A module reading the server drags the port and the routes into the
        arithmetic, and it can no longer be tested alone."""
        up = [f for f, m in imports()
              if m.startswith("plainbook.server") and f != "__main__.py"]
        self.assertEqual(up, [])


if __name__ == "__main__":
    unittest.main()
