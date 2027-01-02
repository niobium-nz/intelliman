"""Exact ordinary TEST/common operator revision list, not action admission.

Only the existing protected installer selects this private reader. Preserve
positive scoped partial observations on failure for its unchanged containment
controller. Never turn an incomplete response into a complete inventory.
"""
import os
import re
import time
import uuid

import azure_test as azure
from azure_onboarding_window import require_scope
from onboarding_release_schema import COMMON
import poc_operator_native_inventory as wire

_REPO = "niobium-nz/intelliman"
_WORKFLOW = ".github/workflows/install-hosted-operator.yml"
_BAD = "Exact ordinary TEST operator revision inventory is unconfirmed."


def _need(ok):
    if not ok:
        raise ValueError(_BAD)


def _identity(model, row):
    _need(type(row) is dict)
    name = wire._revision_name(row.get("name"))
    _need(type(row.get("id")) is str and row["id"].isascii()
          and row["id"].lower() == (model.app_id + "/revisions/" + name).lower()
          and ("type" not in row or type(row["type"]) is str and row["type"].isascii()
               and row["type"].lower() == "microsoft.app/containerapps/revisions")
          and type(row.get("properties")) is dict)
    return name


def _candidate(model, row):
    # A malformed sibling or envelope cannot erase an independently scoped
    # canonical row. Do not infer any row from ambiguous raw JSON, or pass
    # a row with case-shadowed interpreted fields to the positive observer.
    try:
        _identity(model, row)
        wire._clean_tree(row)
        return True
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def _revision_pages(scope, bearer, observe_incomplete, phase):
    partial = []
    try:
        scope_sha = wire._scope_digest(scope)
        model = scope.expected
        deadline = time.monotonic() + wire._DEADLINE
        rows, names, cursors, routes, ids = [], set(), set(), set(), set()
        page_size, full_prefix = None, True
        ordinal, link, predecessor = 1, None, None
        total_bytes = total_nodes = total_rows = 0
        while True:
            request = wire._request(scope, "revision-page", ordinal, link=link,
                                    predecessor=predecessor)
            _need(request.route_sha256 not in routes and total_nodes < wire._MAX_NODES)
            maximum = min(wire._MAX_BODY_BYTES, wire._MAX_TOTAL_BYTES - total_bytes)
            _need(maximum > 0)
            client = str(uuid.uuid4())
            _need(client.casefold() not in ids)
            raw, native = wire._https_read(scope, request, bearer, client, deadline, maximum)
            wire._remaining(deadline)
            _need(type(raw) is bytes and 0 < len(raw) <= maximum
                  and type(native) is str and wire._PROVIDER_ID.fullmatch(native)
                  and native.casefold() != client.casefold() and native.casefold() not in ids)
            nodes = wire._preflight(raw)
            total_bytes += len(raw)
            total_nodes += nodes
            _need(total_bytes <= wire._MAX_TOTAL_BYTES and total_nodes <= wire._MAX_NODES)
            page = wire._parse_raw(raw)
            # First preserve independently qualified siblings of a complete
            # original response. If the decoded envelope has an ambiguous
            # value alias, it cannot even supply a positive row collection.
            if (type(page) is dict and type(page.get("value")) is list
                    and [k for k in page if k.casefold() == "value"] == ["value"]):
                items = page["value"]
                _need(total_rows + len(items) <= wire._MAX_REVISIONS)
                total_rows += len(items)
                partial.extend(row for row in items if _candidate(model, row))
            wire._clean_tree(page)
            _need(type(page) is dict and set(page) in ({"value"}, {"value", "nextLink"})
                  and type(page["value"]) is list)
            items = page["value"]
            ids.update((client.casefold(), native.casefold()))
            routes.add(request.route_sha256)
            body = wire._sha(raw)
            reference = wire._digest("response", [scope_sha, request.role, request.ordinal,
                request.parent_sha256, request.predecessor_sha256, request.route_sha256,
                wire._digest("client-id", client), wire._digest("native-id", native.casefold()),
                200, len(raw), body])
            if not items:
                _need(ordinal > 1 and page_size is not None and full_prefix and bool(rows)
                      and set(page) == {"value"} and predecessor is not None)
                wire._remaining(deadline)
                phase("terminal-empty-after-full")
                return rows
            _need(len(rows) + len(items) <= wire._MAX_REVISIONS
                  and (page_size is None or len(items) <= page_size))
            for row in items:
                name = _identity(model, row)
                props = row["properties"]
                _need(name not in names and "error" not in row and type(props.get("active")) is bool
                      and type(props.get("replicas")) is int and props["replicas"] >= 0)
                names.add(name)
                rows.append(row)
            link = page.get("nextLink")
            if link is None:
                # The exact existing nonempty-final shape permits an absent
                # or explicit null continuation, never a blank/foreign URL.
                wire._remaining(deadline)
                phase("nonempty-final")
                return rows
            size, _, cursor = wire._continuation(model.app_id, link)
            _need(ordinal < wire._MAX_PAGES and page_size in (None, size)
                  and len(items) <= size and cursor not in cursors)
            page_size = size
            full_prefix = full_prefix and len(items) == size
            cursors.add(cursor)
            predecessor = reference
            ordinal += 1
    except (Exception, KeyboardInterrupt, SystemExit) as error:
        if observe_incomplete is not None:
            observe_incomplete(partial)
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
    raise ValueError(_BAD) from None


def ordinary_reader(model, operation, catalog_raw):
    """Return only a scoped reader for the existing ordinary TEST/common lane.

    The private hashes are request bindings, not new authority or proof of
    installation. The existing protected installer owns all action decisions.
    """
    if model.stage != "TEST" or model.schema != COMMON or operation not in ("preview", "install"):
        return None
    expected = {
        "GITHUB_REPOSITORY": _REPO, "GITHUB_REF": "refs/heads/main",
        "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_JOB": "install",
        "GITHUB_WORKFLOW_REF": _REPO + "/" + _WORKFLOW + "@refs/heads/main",
        "STAGE": "TEST", "SELECTED_ENVIRONMENT": "test", "OPERATION": operation,
        "RECONCILE_FAILED_INSTALL_RUN": "",
    }
    source = os.environ.get("GITHUB_SHA")
    run = os.environ.get("GITHUB_RUN_ID")
    _need(type(source) is str and re.fullmatch(r"[a-f0-9]{40}", source)
          and type(run) is str and re.fullmatch(r"[1-9][0-9]{0,17}", run)
          and type(catalog_raw) is bytes and 0 < len(catalog_raw) <= 65536)
    expected.update({"GITHUB_SHA": source, "GITHUB_WORKFLOW_SHA": source, "GITHUB_RUN_ID": run})
    caller = wire._digest("ordinary-install-caller", expected)
    release = wire._digest("ordinary-install-catalog", wire._sha(catalog_raw))
    account_values = tuple(os.environ.get(k) for k in ("EXPECTED_TENANT","EXPECTED_SUBSCRIPTION","EXPECTED_CLIENT"))
    _need(all(type(v) is str and v for v in account_values))
    account = wire._digest("ordinary-install-account", [model.scope, *account_values])

    def read(observe_incomplete, phase):
        _need("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ
              and all(os.environ.get(k) == v for k,v in expected.items())
              and tuple(os.environ.get(k) for k in ("EXPECTED_TENANT","EXPECTED_SUBSCRIPTION","EXPECTED_CLIENT")) == account_values
              and require_scope("TEST") == model.scope)
        s = wire._ReadScope(model, wire._digest("ordinary-install-observation", uuid.uuid4().hex),
                            caller, account, release)
        # Scope and exact native context must refuse before acquiring bearer.
        wire._scope_digest(s)
        bearer = azure.az("account", "get-access-token", "--resource", wire._ORIGIN + "/",
                          "--subscription", account_values[1], "--query", "accessToken")
        return _revision_pages(s, bearer, observe_incomplete, phase)
    return read
