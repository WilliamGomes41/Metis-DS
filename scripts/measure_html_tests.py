"""List HTML-sensitive test functions without importing application or test code."""
import argparse
import ast
from collections import defaultdict
import re

if __package__:
    from . import check_test_sources as sources
else:
    import check_test_sources as sources


MARKUP = re.compile(
    r"</?[a-zA-Z][\w-]*(?:\s|>|\[|$)|"
    r"(?<!@)\b(?:class|id|type|role|href|action|name|value|title|placeholder|aria-[\w-]+|data-[\w-]+)\s*=\s*['\"]"
)
SURFACE = re.compile(r"(?:^|_)(?:html|page|body|visible|markup|rendered|card|panel|form|response)(?:_|$)")


def classify(test):
    for node in ast.walk(test):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and MARKUP.search(node.value):
            return "markup"
    for node in ast.walk(test):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {"_text", "_visible_text"}:
                return "content"
            if isinstance(node.func, ast.Attribute):
                if node.func.attr in {"get_by_role", "get_by_label", "get_by_text"}:
                    return "content"
                if node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant):
                    if node.args[0].value in {"aria-label", "aria-labelledby", "role"}:
                        return "content"
        if isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
            if isinstance(node.left, (ast.Constant, ast.JoinedStr)) and any(
                (isinstance(item, ast.Name) and SURFACE.search(item.id))
                or (isinstance(item, ast.Attribute) and item.attr == "text")
                for target in node.comparators for item in ast.walk(target)
            ):
                return "content"
    return None


def measure(files):
    routes = defaultdict(lambda: defaultdict(set))
    for path, data in files:
        if not path.split("/")[-1].startswith("test_"):
            continue
        tree = ast.parse(data, filename=path)
        scanner = sources.Scanner(path)
        scanner.visit(tree)
        implementations = {line for _, line in scanner.hits}
        for owner in [tree, *(n for n in tree.body if isinstance(n, ast.ClassDef))]:
            for fn in owner.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not fn.name.startswith("test_"):
                    continue
                name = (owner.name + "." if owner is not tree else "") + fn.name
                for node in ast.walk(fn):
                    if isinstance(node, ast.Assert):
                        kind = "implementation" if node.lineno in implementations else classify(node.test)
                        if kind:
                            routes[path][kind].add(name)
    return routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    files = sources.base_files(sources.ROOT, args.ref) if args.ref else sources.current_files(sources.ROOT)
    routes = measure(files)
    kinds = ("markup", "content", "implementation")
    print(*kinds, "unique_html module")
    totals = [0] * 4
    for route in sorted(routes, key=lambda path: (-len(routes[path]["markup"]), path)):
        groups = routes[route]
        counts = [len(groups[k]) for k in kinds] + [len(groups["markup"] | groups["content"])]
        print(*counts, route)
        totals = [a + b for a, b in zip(totals, counts)]
        if args.list:
            for kind in kinds:
                for name in sorted(groups[kind]):
                    print(kind, route + "::" + name)
    print(*totals, "total")


if __name__ == "__main__":
    main()
