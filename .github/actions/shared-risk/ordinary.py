"""Prove a narrow change is local by comparing the entire Python syntax tree.

These functions run on parsed text, never on application objects. Match locations
and values, not PR numbers, labels, authors, file sizes, or words in a PR title.
"""

import ast
import re
from copy import deepcopy


def literal(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip()


def one_arg(node, name):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
            and len(node.args) == 1 and not node.keywords and not isinstance(node.args[0], ast.Starred))


def console_escape(tree, existing_import):
    """Undo added Rich escaping only at existing display sinks. Preserve all data expressions."""
    imports = [item for item in tree.body if isinstance(item, ast.ImportFrom)
               and ast.unparse(item) == "from rich.markup import escape"]
    if len(imports) != 1:
        return
    changed = False
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        if ast.unparse(call.func) == "console.print":
            args = call.args
        elif ast.unparse(call.func) == "progress.update":
            args = [k.value for k in call.keywords if k.arg == "description"]
        else:
            continue
        for message in args:
            if not isinstance(message, ast.JoinedStr):
                continue
            for field in message.values:
                if not isinstance(field, ast.FormattedValue) or not one_arg(field.value, "escape"):
                    continue
                value = field.value.args[0]
                if one_arg(value, "str"):
                    value = value.args[0]
                elif isinstance(value, ast.Subscript) and one_arg(value.value, "str"):
                    value.value = value.value.args[0]
                field.value = value
                changed = True
    if changed and not existing_import and not any(isinstance(n, ast.Name) and n.id == "escape" for n in ast.walk(tree)):
        tree.body.remove(imports[0])


def captions(path, tree):
    """Only literal labels, never field identities, confirmation prompts or data sources."""
    for node in tree.body:
        if path == "job_export.py" and isinstance(node, ast.Assign) and len(node.targets) == 1:
            if ast.unparse(node.targets[0]) == "EXPORT_COLUMNS" and isinstance(node.value, ast.List):
                for item in node.value.elts:
                    if isinstance(item, ast.Tuple) and len(item.elts) == 2 and literal(item.elts[0]):
                        title = item.elts[0]
                        if re.fullmatch(r"[\w \u3000（）()/：·-]{1,80}", title.value) and title.value[0].isalnum():
                            title.value = "<column>"
        if not isinstance(node, ast.FunctionDef):
            continue
        if path == "web/resume_info.py":
            for stmt in node.body:
                if (node.name == "format_uploaded_at" and isinstance(stmt, ast.Return)
                        and isinstance(stmt.value, ast.Call) and ast.unparse(stmt.value.func) == "time.strftime"
                        and stmt.value.args and literal(stmt.value.args[0])
                        and re.fullmatch(r"[%YymdHMS年月日时分秒: /._-]{1,60}", stmt.value.args[0].value)):
                    stmt.value.args[0].value = "<format>"
            if node.name == "format_file_size":
                for stmt in ast.walk(node):
                    if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.JoinedStr):
                        for part in stmt.value.values:
                            if literal(part) and re.fullmatch(r" *[KMGTiB字节]{1,5}", part.value):
                                part.value = "<unit>"
        if path == "web/resume_upload.py" and node.name == "_table_to_markdown":
            # Keep the same cells and extraction logic, allow a placeholder for an empty cell.
            for loop in ast.walk(node):
                if isinstance(loop, ast.For) and ast.unparse(loop.target) == "cell":
                    for i, stmt in enumerate(loop.body):
                        if isinstance(stmt, ast.If) and ast.unparse(stmt) == "if cell_text:\n    cells.append(cell_text)":
                            loop.body[i] = stmt.body[0]
                if isinstance(loop, ast.If) and ast.unparse(loop.test) == "any(cells)":
                    loop.test = ast.Name(id="cells", ctx=ast.Load())


def integer_validation(stmt):
    """Represent bounded query parsing with the same parameter name and fallback as int()."""
    if (not isinstance(stmt, ast.Try) or stmt.finalbody or stmt.orelse or len(stmt.handlers) != 1
            or len(stmt.body) != 1 or not isinstance(stmt.body[0], ast.Assign)):
        return stmt
    handler = stmt.handlers[0]
    if ast.unparse(handler) != "except ValueError as exc:\n    return _json_response({'error': str(exc)}, 400)":
        return stmt
    a = stmt.body[0]
    if len(a.targets) != 1 or not isinstance(a.targets[0], ast.Name):
        return stmt
    name, call = a.targets[0].id, a.value
    if (name not in {"limit", "days", "offset", "page", "page_size"} or not isinstance(call, ast.Call)
            or ast.unparse(call.func) != "_integer_param" or len(call.args) != 2
            or not literal(call.args[0]) or call.args[0].value != name
            or not isinstance(call.args[1], ast.Constant) or type(call.args[1].value) is not int):
        return stmt
    limits = {k.arg: k.value.value for k in call.keywords
              if isinstance(k.value, ast.Constant) and type(k.value.value) is int}
    if (len(call.keywords) == 2 and set(limits) == {"minimum", "maximum"}
            and 0 <= limits["minimum"] <= call.args[1].value <= limits["maximum"] <= 1000):
        return ast.parse(f"{name} = int(request.params.get('{name}', {call.args[1].value}))").body[0]
    return stmt


def health_shape(fn):
    """Reject unexpected JSON shapes without changing the probe, endpoint or timeout."""
    for block in ast.walk(fn):
        if not isinstance(block, (ast.FunctionDef, ast.Try, ast.With, ast.If)):
            continue
        for i, stmt in enumerate(block.body[:-1]):
            if (not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1
                    or not isinstance(stmt.targets[0], ast.Name) or not isinstance(stmt.value, ast.Call)):
                continue
            var = stmt.targets[0].id
            if var not in {"data", "payload", "result"}:
                continue
            if (ast.unparse(stmt.value.func) in {"self._get_json", "response.json"}
                    and ast.unparse(block.body[i+1]) == f"return {var} if isinstance({var}, dict) else None"):
                block.body[i:i+2] = [ast.Return(value=stmt.value)]
                break


def response_error(stmt):
    return (isinstance(stmt, ast.Raise) and (stmt.cause is None or ast.unparse(stmt.cause) == "None")
            and isinstance(stmt.exc, ast.Call) and ast.unparse(stmt.exc.func) == "AIRequestError"
            and not stmt.exc.keywords and len(stmt.exc.args) == 2
            and literal(stmt.exc.args[0]) and stmt.exc.args[0].value == "invalid_response"
            and literal(stmt.exc.args[1]))


def page_limit(fn):
    """A finite cap may replace an unbounded model-list loop. Compare the entire loop body."""
    if len(fn.body) < 3:
        return
    bound, loop, error = fn.body[-3:]
    if (isinstance(bound, ast.Assign) and len(bound.targets) == 1 and ast.unparse(bound.targets[0]) == "max_pages"
            and isinstance(bound.value, ast.Constant) and type(bound.value.value) is int and 1 <= bound.value.value <= 100
            and isinstance(loop, ast.For) and not loop.orelse and ast.unparse(loop.target) in {"_page", "_"}
            and ast.unparse(loop.iter) == "range(max_pages)" and response_error(error)
            and not any(isinstance(n, ast.Name) and n.id in {"max_pages", loop.target.id}
                        for item in loop.body for n in ast.walk(item))):
        fn.body[-3:] = [ast.While(test=ast.Constant(value=True), body=loop.body, orelse=[])]


def json_guards(fn):
    """Match one consecutive response parser. Reconstruct the guarded fallback for comparison."""
    def rejects(stmt, test):
        return (isinstance(stmt, ast.If) and not stmt.orelse and ast.unparse(stmt.test) == test
                and len(stmt.body) == 1 and response_error(stmt.body[0]))

    for loop in ast.walk(fn):
        if not isinstance(loop, ast.For):
            continue
        for i in range(len(loop.body) - 4):
            parse, shape, choices, kind, fallback = loop.body[i:i + 5]
            if (not isinstance(parse, ast.Try) or parse.orelse or parse.finalbody or len(parse.handlers) != 1
                    or len(parse.body) != 1 or ast.unparse(parse.body[0]) != "payload_data = response.json()"):
                continue
            catch = parse.handlers[0]
            if (catch.name or not catch.type or ast.unparse(catch.type) != "ValueError" or len(catch.body) != 1
                    or not response_error(catch.body[0]) or catch.body[0].cause is None
                    or not rejects(shape, "not isinstance(payload_data, dict)")
                    or ast.unparse(choices) != "choices = payload_data.get('choices', [])"
                    or not rejects(kind, "not isinstance(choices, list)")
                    or not isinstance(fallback, ast.If) or ast.unparse(fallback.test) != "not choices"
                    or len(fallback.body) < 2 or not isinstance(fallback.body[-1], ast.Continue)):
                continue
            original = ast.parse("choices = payload_data.get('choices', []) if isinstance(payload_data, dict) else []")
            guard = ast.parse("if isinstance(payload_data, dict): pass").body[0]
            guard.body = fallback.body[:-1]
            fallback.body[:-1] = [guard]
            loop.body[i:i + 4] = [parse.body[0], original.body[0]]
            return


def display_text(tree):
    """Compare plain status captions without masking status colors, controls or substitutions."""
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        if ast.unparse(call.func) not in {"console.status", "table.add_column", "progress.add_task", "console.print"}:
            continue
        if not call.args or not literal(call.args[0]):
            continue
        message = call.args[0]
        if ast.unparse(call.func) == "console.print":
            match = re.fullmatch(r"\[(dim|cyan|blue|bold|green)\]([^\[\]]+)\[/\1\]\n?", message.value)
            if not match or not match[2].strip() or re.search(
                    r"确认|授权|继续|发送|投递|删除|覆盖|[?？]|confirm|delete|authoriz|overwrite|send", message.value, re.I):
                continue
            message.value = f"<status-{match[1]}>"
        elif re.fullmatch(r"[\w ，。、…（）()：·-]{1,80}", message.value):
            message.value = "<label>"


def config_guards(fn):
    """Recognize stricter type checks. Preserve valid inputs, defaults and the entire write path."""
    if fn.name == "_validate_ai_provider":
        for stmt in fn.body:
            if (not isinstance(stmt, ast.If) or not isinstance(stmt.test, ast.BoolOp)
                    or not isinstance(stmt.test.op, ast.Or) or len(stmt.test.values) != 2):
                continue
            check, allowed = stmt.test.values
            if (isinstance(allowed, ast.Compare) and len(allowed.ops) == 1 and isinstance(allowed.ops[0], ast.NotIn)
                    and isinstance(allowed.left, ast.Name) and allowed.left.id in {"provider", "service", "auth_mode", "token_field"}
                    and ast.unparse(check) == f"not isinstance({allowed.left.id}, str)"
                    and len(stmt.body) == 1 and isinstance(stmt.body[0], ast.Raise)):
                stmt.test = allowed
    if fn.name == "load_config":
        # Inline temporary variables only when they are local to the validated lookups.
        for i in range(len(fn.body) - 2):
            if [ast.unparse(s) for s in fn.body[i:i + 3]] != [
                "user_ai = user_cfg.get('ai') if isinstance(user_cfg.get('ai'), dict) else {}",
                "service = cfg['ai'].get('service')",
                "preset = AI_SERVICE_PRESETS.get(service, {}) if isinstance(service, str) else {}",
            ]:
                continue
            names = [n.id for n in ast.walk(fn) if isinstance(n, ast.Name)]
            if names.count("service") != 3 or names.count("user_ai") != 3:
                return
            fn.body[i:i + 3] = ast.parse("preset = AI_SERVICE_PRESETS.get(cfg['ai'].get('service'), {})").body
            for cond in ast.walk(fn):
                if isinstance(cond, ast.Compare) and ast.unparse(cond) in {
                        "'model' not in user_ai", "'provider' not in user_ai"}:
                    cond.comparators[0] = ast.parse("user_cfg.get('ai') or {}", mode="eval").body
            break
    if fn.name == "remove_retired_collection_settings":
        for i, stmt in reversed(list(enumerate(fn.body))):
            if (isinstance(stmt, ast.If) and not stmt.orelse
                    and ast.unparse(stmt.test) in {"isinstance(collection, dict)", "isinstance(search, dict)"}
                    and all(isinstance(n, (ast.Expr, ast.If)) for n in stmt.body)
                    and all(ast.unparse(n.func) in {"collection.pop", "search.pop"}
                            for n in ast.walk(ast.Module(body=stmt.body, type_ignores=[])) if isinstance(n, ast.Call))):
                fn.body[i:i + 1] = stmt.body
            if isinstance(stmt, ast.For) and ast.unparse(stmt.iter) == "platforms.values() if isinstance(platforms, dict) else ()":
                stmt.iter = stmt.iter.body


def same_expr(node, text):
    return ast.dump(node) == ast.dump(ast.parse(text, mode="eval").body)


def invalid_input_guards(fn):
    """Only early failures on malformed configuration. A changed save or authorization still differs."""
    for block in ast.walk(fn):
        if not isinstance(block, (ast.FunctionDef, ast.Try)):
            continue
        for i, stmt in reversed(list(enumerate(block.body))):
            if not isinstance(stmt, (ast.For, ast.If)) or stmt.orelse:
                continue
            if fn.name == "_sanitize_config_for_write" and isinstance(stmt, ast.For):
                if (ast.unparse(stmt.target) == "field" and len(stmt.body) == 1
                        and ast.unparse(stmt.iter) == "('service', 'provider', 'auth_mode', 'token_limit_field')"
                        and isinstance(stmt.body[0], ast.If) and not stmt.body[0].orelse
                        and same_expr(stmt.body[0].test, "field in ai_cfg and ai_cfg[field] is not None "
                                      "and not isinstance(ai_cfg[field], str)")
                        and len(stmt.body[0].body) == 1 and isinstance(stmt.body[0].body[0], ast.Raise)):
                    error = stmt.body[0].body[0]
                    if error.cause is None and one_arg(error.exc, "ValueError") and literal(error.exc.args[0]):
                        del block.body[i]
            if fn.name != "api_config_post":
                continue
            if isinstance(stmt, ast.If) and ast.unparse(stmt.test) == "not isinstance(profile, dict)":
                check = stmt
            elif (isinstance(stmt, ast.For) and ast.unparse(stmt.target) == "field"
                  and ast.unparse(stmt.iter) == "('salary_min', 'salary_max')" and len(stmt.body) == 2
                  and ast.unparse(stmt.body[0]) == "value = profile.get(field, 0)"
                  and isinstance(stmt.body[1], ast.If) and not stmt.body[1].orelse
                  and same_expr(stmt.body[1].test,
                      "isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)")):
                check = stmt.body[1]
            else:
                continue
            if (len(check.body) == 1 and isinstance(check.body[0], ast.Return)
                    and re.fullmatch(r"return _json_response\(\{'error': (?:f'\{field\}|')[\w ]+'\}, 400\)",
                                     ast.unparse(check.body[0]))):
                del block.body[i]


def ordinary_python(path, before, after):
    """Every difference must disappear after the permitted transformations."""
    if ast.dump(before) == ast.dump(after):
        return True
    left, right = deepcopy(before), deepcopy(after)
    for tree in (left, right):
        captions(path, tree)
        display_text(tree)
    console_escape(right, any(isinstance(n, ast.ImportFrom) and ast.unparse(n) == "from rich.markup import escape"
                              for n in left.body))
    for node in ast.walk(right):
        if not isinstance(node, ast.FunctionDef):
            continue
        if path == "config.py":
            config_guards(node)
        if path == "web/server.py" and node.name in {"_sanitize_config_for_write", "api_config_post"}:
            invalid_input_guards(node)
        if path == "web/server.py" and node.name in {
                "api_activity", "api_jobs", "api_history", "api_top_companies", "api_job_search", "api_stats"}:
            node.body = [integer_validation(s) for s in node.body]
        if path in {"browser/client.py", "browser/runtime/__init__.py"} and node.name in {"health", "runtime_health"}:
            health_shape(node)
        if path == "ai/credentials.py" and node.name == "list_ai_models":
            page_limit(node)
        if path == "ai/credentials.py" and node.name == "call_openai_compatible_text":
            json_guards(node)
    return ast.dump(left) == ast.dump(right)
