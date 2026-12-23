"""Stand-ins for DynamoDB, S3 and Step Functions, strict enough to test conditional writes."""
import copy
import io
import json
import re
import threading

from botocore.exceptions import ClientError


def _refused(name="ConditionalCheckFailedException"):
    return ClientError({"Error": {"Code": name, "Message": "no"}}, "Fake")


def _no_floats(v):
    """Like boto3, which refuses Python floats."""
    assert not isinstance(v, float), "floats must be Decimal"
    for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
        _no_floats(x)


class Dynamo:
    """One table. Understands exactly the expressions the app writes, and fails on anything else."""

    def __init__(self):
        self.items, self.lock = {}, threading.Lock()

    @staticmethod
    def _k(key):
        assert set(key) == {"pk", "sk"}
        return key["pk"], key["sk"]

    def _holds(self, item, condition, names, values):
        if condition is None:
            return True
        item = item or {}
        names, values = names or {}, values or {}
        env, n = {"NONE": object()}, 0

        def bind(v):
            nonlocal n
            n += 1
            env[f"v{n}"] = v
            return f"v{n}"

        def attr(m):
            name = names[m[0]] if m[0].startswith("#") else m[0]
            return bind(item[name] if name in item else object())

        def exists(m):
            name = names[m[2]] if m[2].startswith("#") else m[2]
            return str((name in item) == (m[1] == "exists"))

        expr = re.sub(r"attribute_(exists|not_exists)\((#?\w+)\)", exists, condition)
        expr = re.sub(r"#\w+", attr, expr)
        expr = re.sub(r":\w+", lambda m: bind(values[m[0]]), expr)
        expr = re.sub(r"IN \(([^)]*)\)", r"in [\1]", expr)
        expr = expr.replace(" AND ", " and ").replace(" OR ", " or ").replace(" = ", " == ")
        return bool(eval(expr, {"__builtins__": {}}, env))  # noqa: S307 - our own expressions, in tests

    def get_item(self, Key, ConsistentRead=False):
        item = self.items.get(self._k(Key))
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, Item, ReturnValues="NONE", **kw):
        assert not kw
        _no_floats(Item)
        with self.lock:
            old = self.items.get(self._k({k: Item[k] for k in ("pk", "sk")}))
            self.items[(Item["pk"], Item["sk"])] = copy.deepcopy(Item)
        return {"Attributes": old} if old and ReturnValues == "ALL_OLD" else {}

    def delete_item(self, Key, ConditionExpression=None, ReturnValues="NONE"):
        with self.lock:
            old = self.items.get(self._k(Key))
            if not self._holds(old, ConditionExpression, {}, {}):
                raise _refused()
            self.items.pop(self._k(Key), None)
        return {"Attributes": old} if old and ReturnValues == "ALL_OLD" else {}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeNames, ExpressionAttributeValues,
                    ConditionExpression=None, ReturnValues="NONE"):
        text = UpdateExpression + " " + (ConditionExpression or "")
        assert set(re.findall(r"#\w+", text)) == set(ExpressionAttributeNames), "unused or missing name"
        assert set(re.findall(r":\w+", text)) == set(ExpressionAttributeValues), "unused or missing value"
        _no_floats(ExpressionAttributeValues)
        with self.lock:
            old = self.items.get(self._k(Key))
            if not self._holds(old, ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
                raise _refused()
            new = {**Key, **copy.deepcopy(old or {})}
            sets, _, removes = UpdateExpression.partition(" REMOVE ")
            for part in sets.removeprefix("SET ").split(", "):
                name, value = part.split(" = ")
                new[ExpressionAttributeNames[name]] = copy.deepcopy(ExpressionAttributeValues[value])
            for name in filter(None, removes.split(", ")):
                new.pop(ExpressionAttributeNames[name], None)
            self.items[self._k(Key)] = new
        return {"Attributes": copy.deepcopy(new)}

    def query(self, KeyConditionExpression, ConsistentRead=False):
        parts = KeyConditionExpression.get_expression()
        if parts["operator"] == "AND":
            pk = parts["values"][0].get_expression()["values"][1]
            prefix = parts["values"][1].get_expression()["values"][1]
        else:
            pk, prefix = parts["values"][1], ""
        return {"Items": [copy.deepcopy(v) for (p, s), v in sorted(self.items.items()) if p == pk and s.startswith(prefix)]}


class S3:
    def __init__(self):
        self.files = {}

    class exceptions:
        class NoSuchKey(Exception):
            pass

    def upload_file(self, path, _bucket, key, ExtraArgs=None):
        with open(path, "rb") as f:
            self.files[key] = f.read()

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.files[Key] = Body

    def download_file(self, _bucket, key, dest):
        with open(dest, "wb") as f:
            f.write(self.files[key])

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise self.exceptions.NoSuchKey()
        return {"Body": io.BytesIO(self.files[Key])}

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": k} for k in self.files if k.startswith(Prefix)]}

    def head_object(self, Bucket, Key):
        if Key not in self.files:
            raise _refused("404")
        return {}

    def delete_object(self, Bucket, Key):
        self.files.pop(Key, None)

    def delete_objects(self, Bucket, Delete):
        for o in Delete["Objects"]:
            self.files.pop(o["Key"], None)

    def get_paginator(self, _name):
        files = self.files

        class Pages:
            def paginate(self, Bucket, Prefix):
                return [{"Contents": [{"Key": k} for k in list(files) if k.startswith(Prefix)]}]
        return Pages()

    def generate_presigned_url(self, method, Params, ExpiresIn):
        return f"https://s3/{method}/{Params['Key']}?expires={ExpiresIn}"


class Sfn:
    """Collects started pipelines; names are unique, like in AWS."""

    def __init__(self):
        self.started, self.names, self.broken = [], set(), False

    def start_execution(self, stateMachineArn, name, input):
        if self.broken:
            raise _refused("ServiceUnavailable")
        if name in self.names:
            raise _refused("ExecutionAlreadyExists")
        self.names.add(name)
        self.started.append(json.loads(input))
