"""SQLite document repository used by the local CatalogDesk application.

Documents retain the API's nested JSON shape, while indexed identity tables and
catalog_links provide relational uniqueness and foreign-key enforcement.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import re
import sqlite3
from pathlib import Path
import threading
from typing import Any, Iterator
from uuid import uuid4

from app.core.paths import PROJECT_ROOT


ASCENDING = 1
DESCENDING = -1


class DuplicateKeyError(Exception):
    """A SQLite uniqueness rule rejected a duplicate CatalogDesk value."""


class ReferentialIntegrityError(Exception):
    """A catalog link points at a missing or protected record."""


class ReturnDocument:
    BEFORE = False
    AFTER = True


class _JsonEncoder(json.JSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            return {"__catalogdesk_datetime__": value.isoformat()}
        if isinstance(value, date):
            return {"__catalogdesk_date__": value.isoformat()}
        if isinstance(value, set):
            return list(value)
        return super().default(value)


def _object_hook(value: dict) -> Any:
    if set(value) == {"__catalogdesk_datetime__"}:
        return datetime.fromisoformat(value["__catalogdesk_datetime__"])
    if set(value) == {"__catalogdesk_date__"}:
        return date.fromisoformat(value["__catalogdesk_date__"])
    return value


def _dump(value: Any) -> str:
    return json.dumps(value, cls=_JsonEncoder, ensure_ascii=False, separators=(",", ":"))


def _load(value: str) -> Any:
    return json.loads(value, object_hook=_object_hook)


def _path_get(document: dict, path: str) -> Any:
    parts = path.split(".")
    values: list[Any] = [document]
    for part in parts:
        next_values = []
        for value in values:
            if isinstance(value, dict):
                if part in value:
                    next_values.append(value[part])
            elif isinstance(value, list):
                next_values.extend(item[part] for item in value if isinstance(item, dict) and part in item)
        values = next_values
    if not values:
        return _MISSING
    if len(values) == 1:
        return values[0]
    return values


class _Missing:
    pass


_MISSING = _Missing()


def _scalar_match(actual: Any, expected: Any) -> bool:
    if actual is _MISSING:
        return expected is None
    if isinstance(actual, list):
        return expected in actual or any(_scalar_match(item, expected) for item in actual)
    return actual == expected


def _expr_value(value: Any, document: dict) -> Any:
    if isinstance(value, str) and value.startswith("$"):
        return _path_get(document, value[1:])
    return value


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "$exists":
        return (actual is not _MISSING) == bool(expected)
    if operator == "$ne":
        return not _scalar_match(actual, expected)
    if operator == "$in":
        return any(_scalar_match(actual, item) for item in expected)
    if operator == "$nin":
        return not any(_scalar_match(actual, item) for item in expected)
    if operator == "$regex":
        if actual is _MISSING or actual is None:
            return False
        regex = expected if hasattr(expected, "search") else re.compile(str(expected))
        values = actual if isinstance(actual, list) else [actual]
        return any(isinstance(item, str) and regex.search(item) is not None for item in values)
    if operator in {"$gt", "$gte", "$lt", "$lte"}:
        values = actual if isinstance(actual, list) else [actual]
        for value in values:
            if value is _MISSING or value is None:
                continue
            try:
                if operator == "$gt" and value > expected:
                    return True
                if operator == "$gte" and value >= expected:
                    return True
                if operator == "$lt" and value < expected:
                    return True
                if operator == "$lte" and value <= expected:
                    return True
            except TypeError:
                continue
        return False
    return False


def _matches(document: dict, query: dict | None) -> bool:
    if not query:
        return True
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(document, clause) for clause in expected):
                return False
            continue
        if key == "$and":
            if not all(_matches(document, clause) for clause in expected):
                return False
            continue
        if key == "$expr":
            if not _matches_expression(document, expected):
                return False
            continue
        actual = _path_get(document, key)
        if isinstance(expected, dict) and any(k.startswith("$") for k in expected):
            options = expected.get("$options", "")
            for operator, value in expected.items():
                if operator == "$options":
                    continue
                if operator == "$regex":
                    flags = re.IGNORECASE if "i" in options else 0
                    regex = value if hasattr(value, "search") else re.compile(str(value), flags)
                    if not _compare(actual, operator, regex):
                        return False
                elif not _compare(actual, operator, value):
                    return False
        elif not _scalar_match(actual, expected):
            return False
    return True


def _matches_expression(document: dict, expression: Any) -> bool:
    if not isinstance(expression, dict) or len(expression) != 1:
        return False
    operator, operands = next(iter(expression.items()))
    if operator not in {"$gte", "$gt", "$lte", "$lt", "$eq", "$ne"} or not isinstance(operands, list) or len(operands) != 2:
        return False
    left, right = (_expr_value(value, document) for value in operands)
    if left is _MISSING or right is _MISSING:
        return False
    try:
        return {"$gte": lambda: left >= right, "$gt": lambda: left > right,
                "$lte": lambda: left <= right, "$lt": lambda: left < right,
                "$eq": lambda: left == right, "$ne": lambda: left != right}[operator]()
    except TypeError:
        return False


def _nested_set(document: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    node = document
    for part in parts[:-1]:
        if not isinstance(node.get(part), dict):
            node[part] = {}
        node = node[part]
    node[parts[-1]] = deepcopy(value)


def _nested_unset(document: dict, path: str) -> None:
    parts = path.split(".")
    node = document
    for part in parts[:-1]:
        node = node.get(part)
        if not isinstance(node, dict):
            return
    if isinstance(node, dict):
        node.pop(parts[-1], None)


def _apply_update(document: dict, update: dict, *, inserting: bool = False) -> dict:
    result = deepcopy(document)
    if not any(key.startswith("$") for key in update):
        replacement = deepcopy(update)
        replacement.setdefault("_id", result.get("_id"))
        return replacement
    for path, value in update.get("$set", {}).items():
        _nested_set(result, path, value)
    if inserting:
        for path, value in update.get("$setOnInsert", {}).items():
            _nested_set(result, path, value)
    for path in update.get("$unset", {}):
        _nested_unset(result, path)
    for path, value in update.get("$inc", {}).items():
        current = _path_get(result, path)
        _nested_set(result, path, (0 if current is _MISSING or current is None else current) + value)
    for path, value in update.get("$max", {}).items():
        current = _path_get(result, path)
        if current is _MISSING or current is None or current < value:
            _nested_set(result, path, value)
    for path, value in update.get("$push", {}).items():
        current = _path_get(result, path)
        items = [] if current is _MISSING or current is None else list(current)
        if isinstance(value, dict) and "$each" in value:
            items.extend(value["$each"])
        else:
            items.append(value)
        _nested_set(result, path, items)
    return result


def _projection(document: dict, projection: dict | None) -> dict:
    if not projection:
        return document
    include = {key for key, value in projection.items() if value and key != "_id"}
    exclude = {key for key, value in projection.items() if not value}
    if include:
        result = {key: deepcopy(value) for key, value in document.items() if key in include}
        for path in include:
            value = _path_get(document, path)
            if value is not _MISSING:
                _nested_set(result, path, value)
        if projection.get("_id", 1) and "_id" in document:
            result["_id"] = document["_id"]
        return result
    result = deepcopy(document)
    for path in exclude:
        _nested_unset(result, path)
    return result


@dataclass
class InsertOneResult:
    inserted_id: str


@dataclass
class UpdateResult:
    matched_count: int
    modified_count: int
    upserted_id: str | None = None


@dataclass
class DeleteResult:
    deleted_count: int


class Cursor:
    def __init__(self, collection: "SQLiteCollection", query: dict | None, projection: dict | None):
        self.collection = collection
        self.query = query or {}
        self.projection = projection
        self._sort: list[tuple[str, int]] = []
        self._skip = 0
        self._limit = 0
        self._loaded: list[dict] | None = None

    def sort(self, key_or_list, direction=None):
        self._sort = [(key_or_list, direction or ASCENDING)] if isinstance(key_or_list, str) else list(key_or_list)
        self._loaded = None
        return self

    def skip(self, count: int):
        self._skip = max(0, int(count))
        self._loaded = None
        return self

    def limit(self, count: int):
        self._limit = max(0, int(count))
        self._loaded = None
        return self

    def _materialize(self) -> list[dict]:
        if self._loaded is not None:
            return self._loaded
        docs = self.collection._select(self.query)
        if self._sort:
            for key, direction in reversed(self._sort):
                docs.sort(key=lambda doc: _sort_key(_path_get(doc, key)), reverse=direction == DESCENDING)
        end = None if not self._limit else self._skip + self._limit
        docs = docs[self._skip:end]
        self._loaded = [_projection(doc, self.projection) for doc in docs]
        return self._loaded

    def __iter__(self) -> Iterator[dict]:
        return iter(self._materialize())

    def __len__(self) -> int:
        return len(self._materialize())


def _sort_key(value: Any) -> tuple:
    if value is _MISSING or value is None:
        return (0, 0, "")
    if isinstance(value, datetime):
        return (1, 0, value.timestamp())
    if isinstance(value, (int, float)):
        return (1, 1, float(value))
    if isinstance(value, str):
        return (1, 2, value)
    return (1, 3, _dump(value))


class SQLiteCollection:
    def __init__(self, database: "SQLiteDatabase", name: str):
        self.database = database
        self.name = name
        self.database._ensure_collection(name)

    def create_index(self, keys, **options) -> str:
        if isinstance(keys, str):
            keys = [(keys, ASCENDING)]
        keys = list(keys)
        if not keys:
            raise ValueError("SQLite indexes require at least one field")
        spec = ";".join(f"{key}:{direction}" for key, direction in keys)
        digest = hashlib.sha1(spec.encode("utf-8")).hexdigest()[:12]
        index_name = options.get("name") or f"ix_{self.name}_{digest}"
        expressions = []
        for key, direction in keys:
            expression = _sql_expr(key)
            if options.get("unique"):
                expression = f"COALESCE({expression}, '')"
            expressions.append(f"{expression} {'DESC' if direction == DESCENDING else 'ASC'}")
        unique = "UNIQUE " if options.get("unique") else ""
        where = f"collection = '{self.name.replace(chr(39), chr(39)*2)}'"
        if options.get("sparse"):
            where += " AND " + " AND ".join(
                f"json_type(body, '{_json_path(key).replace(chr(39), chr(39)*2)}') IS NOT NULL" for key, _ in keys)
        sql = f"CREATE {unique}INDEX IF NOT EXISTS {_quote_identifier(index_name)} ON documents({', '.join(expressions)}) WHERE {where}"
        try:
            self.database._execute_write(lambda connection: connection.execute(sql))
        except sqlite3.IntegrityError as exc:
            raise DuplicateKeyError(str(exc)) from exc
        return index_name

    def insert_one(self, document: dict) -> InsertOneResult:
        value = deepcopy(document)
        identifier = str(value.setdefault("_id", uuid4()))
        value["_id"] = identifier
        try:
            self.database._execute_write(lambda connection: self._insert(connection, identifier, value))
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc
        return InsertOneResult(identifier)

    def insert_many(self, documents: list[dict], ordered: bool = True):
        ids = []
        def operation(connection):
            for document in documents:
                value = deepcopy(document)
                identifier = str(value.setdefault("_id", uuid4()))
                value["_id"] = identifier
                self._insert(connection, identifier, value)
                ids.append(identifier)
        try:
            self.database._execute_write(operation)
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc
        return type("InsertManyResult", (), {"inserted_ids": ids})()

    def _insert(self, connection: sqlite3.Connection, identifier: str, document: dict) -> None:
        connection.execute("INSERT INTO documents(collection,id,body) VALUES(?,?,?)",
                           (self.name, identifier, _dump({k: v for k, v in document.items() if k != "_id"})))
        self.database._replace_links(connection, self.name, identifier, document)

    def find(self, query: dict | None = None, projection: dict | None = None) -> Cursor:
        return Cursor(self, query, projection)

    def find_one(self, query: dict | None = None, projection: dict | None = None, sort=None) -> dict | None:
        cursor = self.find(query, projection)
        if sort:
            cursor.sort(sort)
        cursor.limit(1)
        return next(iter(cursor), None)

    def _select(self, query: dict | None = None) -> list[dict]:
        where, parameters, exact = _compile_query(query or {})
        sql = "SELECT id, body FROM documents WHERE collection = ?"
        args: list[Any] = [self.name]
        if where:
            sql += f" AND ({where})"
            args.extend(parameters)
        rows = self.database._execute_read(lambda connection: connection.execute(sql, args).fetchall())
        documents = []
        for row in rows:
            document = _load(row["body"])
            document["_id"] = row["id"]
            if exact and _matches(document, query or {}):
                documents.append(document)
            elif not exact and _matches(document, query or {}):
                documents.append(document)
        return documents

    def count_documents(self, query: dict | None = None) -> int:
        where, parameters, exact = _compile_query(query or {})
        if exact:
            sql = "SELECT COUNT(*) FROM documents WHERE collection = ?" + (f" AND ({where})" if where else "")
            return int(self.database._execute_read(lambda connection: connection.execute(sql, [self.name, *parameters]).fetchone()[0]))
        return len(self._select(query))

    def update_one(self, query: dict, update: dict, upsert: bool = False) -> UpdateResult:
        try:
            return self.database._execute_write(lambda connection: self._update(connection, query, update, upsert, many=False))
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc

    def update_many(self, query: dict, update: dict, upsert: bool = False) -> UpdateResult:
        try:
            return self.database._execute_write(lambda connection: self._update(connection, query, update, upsert, many=True))
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc

    def _update(self, connection, query, update, upsert, *, many):
        docs = self._select(query)
        if not docs and upsert:
            seed = {key: value for key, value in query.items() if not key.startswith("$") and not isinstance(value, dict)}
            value = _apply_update(seed, update, inserting=True)
            identifier = str(value.setdefault("_id", uuid4()))
            value["_id"] = identifier
            self._insert(connection, identifier, value)
            return UpdateResult(0, 0, identifier)
        selected = docs if many else docs[:1]
        modified = 0
        for before in selected:
            identifier = str(before["_id"])
            after = _apply_update(before, update)
            after["_id"] = identifier
            if after == before:
                continue
            connection.execute("UPDATE documents SET body=? WHERE collection=? AND id=?",
                               (_dump({k: v for k, v in after.items() if k != "_id"}), self.name, identifier))
            self.database._replace_links(connection, self.name, identifier, after)
            modified += 1
        return UpdateResult(len(selected), modified)

    def find_one_and_update(self, query: dict, update: dict, *, sort=None, return_document=False, upsert=False):
        try:
            def operation(connection):
                cursor = self.find(query)
                if sort:
                    cursor.sort(sort)
                cursor.limit(1)
                before = next(iter(cursor), None)
                if before is None and not upsert:
                    return None
                result = self._update(connection, query if before is None else {"_id": before["_id"]}, update, upsert, many=False)
                identifier = result.upserted_id if before is None else before["_id"]
                if return_document == ReturnDocument.AFTER:
                    return self.find_one({"_id": identifier})
                return before
            return self.database._execute_write(operation)
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc

    def replace_one(self, query: dict, replacement: dict, upsert: bool = False) -> UpdateResult:
        return self.update_one(query, replacement, upsert=upsert)

    def delete_one(self, query: dict) -> DeleteResult:
        return self._delete(query, many=False)

    def delete_many(self, query: dict) -> DeleteResult:
        return self._delete(query, many=True)

    def _delete(self, query: dict, *, many: bool) -> DeleteResult:
        try:
            def operation(connection):
                documents = self._select(query)
                selected = documents if many else documents[:1]
                for document in selected:
                    connection.execute("DELETE FROM documents WHERE collection=? AND id=?",
                                       (self.name, str(document["_id"])))
                return DeleteResult(len(selected))
            return self.database._execute_write(operation)
        except sqlite3.IntegrityError as exc:
            raise _translate_integrity(exc) from exc


def _translate_integrity(exc: sqlite3.IntegrityError) -> Exception:
    if "UNIQUE constraint failed" in str(exc) or "PRIMARY KEY" in str(exc):
        return DuplicateKeyError(str(exc))
    if "FOREIGN KEY constraint failed" in str(exc):
        return ReferentialIntegrityError(str(exc))
    return exc


def _quote_identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError("Invalid SQLite identifier")
    return '"' + value + '"'


def _json_path(path: str) -> str:
    return "$" + "".join("." + json.dumps(part, ensure_ascii=False) for part in path.split("."))


def _sql_expr(path: str) -> str:
    if path == "_id":
        return "id"
    json_path = _json_path(path).replace(chr(39), chr(39)*2)
    child_datetime = f"{json_path}.\"__catalogdesk_datetime__\""
    child_date = f"{json_path}.\"__catalogdesk_date__\""
    return (f"CASE WHEN json_type(body, '{json_path}')='object' THEN "
            f"COALESCE(json_extract(body, '{child_datetime}'), json_extract(body, '{child_date}')) "
            f"ELSE json_extract(body, '{json_path}') END")


def _compile_field(path: str, expected: Any) -> tuple[str, list[Any]] | None:
    expression = _sql_expr(path)
    if isinstance(expected, dict) and any(key.startswith("$") for key in expected):
        clauses, params = [], []
        for operator, value in expected.items():
            if operator == "$options":
                continue
            if operator == "$regex":
                if "." in path and path.split(".")[0] in {"alternate_titles", "parent_alternate_titles", "principals"}:
                    return None
                if hasattr(value, "pattern"):
                    pattern = value.pattern
                    if value.flags & re.IGNORECASE:
                        pattern = "(?i)" + pattern
                else:
                    pattern = str(value)
                    if "i" in expected.get("$options", ""):
                        pattern = "(?i)" + pattern
                clauses.append(f"{expression} REGEXP ?")
                params.append(pattern)
            elif operator == "$exists":
                clauses.append(f"json_type(body, '{_json_path(path).replace(chr(39), chr(39)*2)}') IS {'NOT ' if value else ''}NULL")
            elif operator == "$ne":
                clauses.append(f"({expression} IS NULL OR {expression} != ?)")
                params.append(_sql_value(value))
            elif operator in {"$gt", "$gte", "$lt", "$lte"}:
                sql_operator = {"$gt": ">", "$gte": ">=", "$lt": "<", "$lte": "<="}[operator]
                clauses.append(f"{expression} {sql_operator} ?")
                params.append(_sql_value(value))
            elif operator in {"$in", "$nin"}:
                values = list(value)
                if not values:
                    clauses.append("0" if operator == "$in" else "1")
                else:
                    placeholders = ",".join("?" for _ in values)
                    comparison = f"{expression} IN ({placeholders})"
                    if operator == "$nin":
                        comparison = f"({expression} IS NULL OR {expression} NOT IN ({placeholders}))"
                    clauses.append(comparison)
                    params.extend(_sql_value(item) for item in values)
            else:
                return None
        return " AND ".join(clauses) or "1", params
    if expected is None:
        return f"{expression} IS NULL", []
    if isinstance(expected, (dict, list)):
        return None
    return f"{expression} = ?", [_sql_value(expected)]


def _sql_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    if value is None:
        return None
    return value


def _compile_query(query: dict) -> tuple[str, list[Any], bool]:
    clauses, params = [], []
    for key, expected in query.items():
        if key == "$or":
            subqueries = [_compile_query(item) for item in expected]
            if any(not exact for _, _, exact in subqueries):
                return "", [], False
            clauses.append("(" + " OR ".join(sql or "1" for sql, _, _ in subqueries) + ")")
            for _, values, _ in subqueries:
                params.extend(values)
        elif key == "$and":
            subqueries = [_compile_query(item) for item in expected]
            if any(not exact for _, _, exact in subqueries):
                return "", [], False
            clauses.append("(" + " AND ".join(sql or "1" for sql, _, _ in subqueries) + ")")
            for _, values, _ in subqueries:
                params.extend(values)
        elif key == "$expr":
            return "", [], False
        else:
            compiled = _compile_field(key, expected)
            if compiled is None:
                return "", [], False
            clause, values = compiled
            clauses.append(clause)
            params.extend(values)
    return " AND ".join(clauses), params, True


class SQLiteDatabase:
    def __init__(self, path: str | Path):
        self.path = ((PROJECT_ROOT / Path(path)).resolve() if not Path(path).is_absolute() else Path(path).resolve()) if str(path) != ":memory:" else None
        self._memory_uri = f"file:catalogdesk-{uuid4().hex}?mode=memory&cache=shared" if self.path is None else None
        self._local = threading.local()
        self._keeper = None
        self._collections: dict[str, SQLiteCollection] = {}

    def _connect(self) -> sqlite3.Connection:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        else:
            connection = sqlite3.connect(self._memory_uri, uri=True, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.create_function("REGEXP", 2, _regexp)
        return connection

    def connect(self) -> None:
        connection = self._connect()
        try:
            if self.path:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = FULL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS collections(name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS documents(
                    collection TEXT NOT NULL,
                    id TEXT NOT NULL,
                    body TEXT NOT NULL CHECK(json_valid(body)),
                    PRIMARY KEY(collection,id),
                    FOREIGN KEY(collection) REFERENCES collections(name) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS catalog_links(
                    owner_collection TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    target_collection TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    PRIMARY KEY(owner_collection,owner_id,relation,target_collection,target_id),
                    FOREIGN KEY(owner_collection,owner_id) REFERENCES documents(collection,id) ON DELETE CASCADE,
                    FOREIGN KEY(target_collection,target_id) REFERENCES documents(collection,id) ON DELETE RESTRICT
                );
                CREATE INDEX IF NOT EXISTS ix_documents_collection ON documents(collection);
                CREATE INDEX IF NOT EXISTS ix_catalog_links_target ON catalog_links(target_collection,target_id);
                CREATE TABLE IF NOT EXISTS catalogdesk_migrations(
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL,
                    description TEXT NOT NULL
                );
            """)
            connection.execute("INSERT OR IGNORE INTO catalogdesk_migrations VALUES(1,datetime('now'),'initial local SQLite schema')")
            if not self.path:
                self._keeper = connection
                connection = None
        finally:
            if connection:
                connection.close()
        if self.path is None:
            self._keeper = self._keeper or self._connect()
        self._connected = True

    def health(self) -> bool:
        try:
            return self._execute_read(lambda connection: connection.execute("PRAGMA quick_check").fetchone()[0] == "ok")
        except sqlite3.Error:
            return False

    def close(self) -> None:
        connection = getattr(self._local, "connection", None)
        if connection:
            connection.close()
            self._local.connection = None
        if self._keeper:
            self._keeper.close()
            self._keeper = None

    @contextmanager
    def transaction(self, *, immediate: bool = True):
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            savepoint = f"nested_{getattr(self._local, 'depth', 0)}"
            connection.execute(f"SAVEPOINT {savepoint}")
            self._local.depth = getattr(self._local, "depth", 0) + 1
            try:
                yield connection
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except Exception:
                connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                raise
            finally:
                self._local.depth -= 1
            return
        connection = self._connect()
        self._local.connection = connection
        self._local.depth = 0
        connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
            self._local.connection = None
            self._local.depth = 0

    def _execute_write(self, operation):
        with self.transaction() as connection:
            return operation(connection)

    def _execute_read(self, operation):
        connection = getattr(self._local, "connection", None)
        if connection is not None:
            return operation(connection)
        connection = self._connect()
        try:
            return operation(connection)
        finally:
            connection.close()

    def _ensure_collection(self, name: str) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name):
            raise ValueError("Invalid SQLite collection name")
        self._execute_write(lambda connection: connection.execute("INSERT OR IGNORE INTO collections(name) VALUES(?)", (name,)))

    def _replace_links(self, connection: sqlite3.Connection, collection: str, identifier: str, document: dict) -> None:
        connection.execute("DELETE FROM catalog_links WHERE owner_collection=? AND owner_id=?", (collection, identifier))
        links: set[tuple[str, str, str]] = set()
        if collection in {"seasons", "chapters", "episodes"} and document.get("series_id"):
            links.add(("series_id", "series", str(document["series_id"])))
        if collection == "episodes" and document.get("season_id"):
            links.add(("season_id", "seasons", str(document["season_id"])))
        if collection == "scan_manifests" and document.get("chapter_id"):
            links.add(("chapter_id", "chapters", str(document["chapter_id"])))
        if collection == "series":
            for index, relation in enumerate(document.get("relationships", []) or []):
                if relation.get("series_id"):
                    links.add((f"relationships.{index}", "series", str(relation["series_id"])))
        if collection in {"external_ids", "aliases", "metadata_sources", "audit_logs", "media_assets"}:
            target = document.get("record_type")
            target_id = document.get("record_id")
            mapping = {"series": "series", "seasons": "seasons", "chapters": "chapters", "episodes": "episodes"}
            if target in mapping and target_id:
                links.add(("record_id", mapping[target], str(target_id)))
        connection.executemany(
            "INSERT INTO catalog_links(owner_collection,owner_id,relation,target_collection,target_id) VALUES(?,?,?,?,?)",
            [(collection, identifier, relation, target_collection, target_id)
             for relation, target_collection, target_id in links])

    def __getitem__(self, name: str) -> SQLiteCollection:
        if name not in self._collections:
            self._collections[name] = SQLiteCollection(self, name)
        return self._collections[name]

    def __getattr__(self, name: str) -> SQLiteCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]


def _regexp(pattern, value):
    if value is None:
        return False
    try:
        return re.search(str(pattern), str(value)) is not None
    except re.error:
        return False

