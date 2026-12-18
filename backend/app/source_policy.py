"""Conservative policy for the bundled business-function repair exercises.

This is defense in depth, not a Python sandbox. Docker remains mandatory for model
source. Restricting imports/introspection also prevents trivial test-runner tampering.
An arbitrary real repository will need a different policy and isolated workers.
"""

import ast

SAFE_CALLS = {
    'sum', 'len', 'min', 'max', 'abs', 'round', 'int', 'float', 'str', 'bool',
    'sorted', 'all', 'any', 'range', 'enumerate', 'zip', 'list', 'tuple', 'dict',
    'set', 'ValueError', 'TypeError',
}
FORBIDDEN_NODES = (
    ast.Import, ast.ImportFrom, ast.ClassDef, ast.AsyncFunctionDef, ast.Await,
    ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith, ast.Delete,
)


def validate_source(source: str) -> None:
    if not isinstance(source, str) or len(source) > 24000:
        raise ValueError('Source exceeds the repair policy size limit.')
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        raise ValueError('Candidate source must be valid Python.') from error

    helpers = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    for statement in tree.body:
        if isinstance(statement, ast.FunctionDef):
            if statement.decorator_list:
                raise ValueError('Decorators are outside the bundled repair policy.')
            for default in [*statement.args.defaults, *statement.args.kw_defaults]:
                if default is not None:
                    try:
                        ast.literal_eval(default)
                    except (ValueError, TypeError):
                        raise ValueError('Function defaults must be literal values.') from None
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if not all(isinstance(target, ast.Name) for target in targets):
                raise ValueError('Module assignments must declare constants.')
            try:
                ast.literal_eval(statement.value)
            except (ValueError, TypeError):
                raise ValueError('Module constants must be literal values.') from None
        elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
            pass  # Module docstring.
        else:
            raise ValueError('Only business functions and literal constants are allowed at module scope.')

    for node in ast.walk(tree):
        if isinstance(node, FORBIDDEN_NODES):
            raise ValueError('Imports, classes, global state, and context managers are outside the repair policy.')
        if isinstance(node, ast.Name) and node.id.startswith('__'):
            raise ValueError('Python introspection is outside the repair policy.')
        if isinstance(node, ast.Attribute) and node.attr != 'get':
            raise ValueError('Only dictionary .get() attribute access is allowed in bundled repairs.')
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in SAFE_CALLS | helpers:
                continue
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'get':
                continue
            raise ValueError('Candidate calls a function outside the bundled business repair policy.')
