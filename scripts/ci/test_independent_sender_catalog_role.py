"""Invented supplied GitHub/ARM metadata; no native credential or request."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import unittest

import independent_sender_catalog_role as role
from independent_sender_catalog_binding import ExpectedHistoricalSelection

_SUB = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
_PATH = ("/subscriptions/" + _SUB + "/resourceGroups/rg-intelliman-test"
         "/providers/Microsoft.Storage/storageAccounts/intellimanstdtest"
         "/tableServices/default/tables/WhatsAppSenderOnboarding"
         "/providers/Microsoft.Authorization/permissions?api-version=2022-04-01")
_READ = "Microsoft.Storage/storageAccounts/tableServices/tables/entities/read"
_MANAGEMENT = {"actions": ["*"], "notActions": ["Microsoft.Authorization/*/Write"]}
_DATA = {"actions": ["Microsoft.Storage/storageAccounts/tableServices/tables/read"],
         "notActions": [], "dataActions": [_READ], "notDataActions": []}
_COMMENT = "/repos/niobium-nz/intelliman/issues/comments/8011832161"
_SOURCE = "https://github.com/niobium-nz/intelliman/commit/348a10228871a563d9ddfe653047de48eb5af2c0"
_ACCOUNT = "invented-account"
_ALIAS = "invented-destination"
_BODY = ("### Invented acceptance\n\nOn exact source [`348a102`](" + _SOURCE
         + "), the owner-linked account `" + _ACCOUNT + "` reached provider Working.\n"
         "The invented description saved the inert logical alias `" + _ALIAS
         + "` under that account, and the composite reference resolved `"
         + _ACCOUNT + " / " + _ALIAS + "`.\nNever treat this invented body as actual authority.\n")


def _bytes(value):
    return json.dumps(value, ensure_ascii=True).encode("utf-8")


def _arm(value=None):
    if value is None:
        value = {"value": [_MANAGEMENT, _DATA]}
    return role.SuppliedMetadata("management.azure.com", "GET", _PATH, 200, _bytes(value))


def _comment(body=_BODY, **changes):
    value = {"id": 8011832161, "node_id": "IC_kwDOWSpR4c8AAAAB3YrbYQ",
             "url": "https://api.github.com" + _COMMENT,
             "issue_url": "https://api.github.com/repos/niobium-nz/intelliman/issues/171",
             "author_association": "OWNER", "created_at": "2026-12-23T22:47:34Z",
             "updated_at": "2026-12-23T22:47:34Z",
             "user": {"id": 202386497, "login": "niobium-nz", "type": "User"},
             "body": body, **changes}
    return role.SuppliedMetadata("api.github.com", "GET", _COMMENT, 200, _bytes(value))


def _invented_pin(body):
    raw = body.encode("utf-8")
    return len(raw), hashlib.sha256(raw).hexdigest()


class RoleMetadataTests(unittest.TestCase):
    def refusal(self, call):
        with self.assertRaisesRegex(ValueError, "^Independent TEST sender catalog role metadata is unconfirmed\\.$") as error:
            call()
        self.assertIsNone(error.exception.__cause__)

    def test_exact_resource_data_read_projection_and_actuality_false(self):
        self.assertEqual(role.permission_path(_SUB), _PATH)
        result = role.derive_supplied_permission(_SUB, _arm())
        self.assertIs(result.explicit_table_read_reported, True)
        for name in ("actual_permission_verified", "actual_currentness_verified",
                     "actual_provenance_verified", "actual_data_access_verified", "authority_verified"):
            self.assertIs(getattr(result, name), False)
        self.assertNotIn(_SUB, repr(result))
        self.assertNotIn(_READ, repr(result))
        with self.assertRaises(FrozenInstanceError):
            result._subscription = "forbidden"
        self.assertEqual(result, role.derive_supplied_permission(_SUB, _arm({"value": [_DATA, _MANAGEMENT]})))
        self.assertNotEqual(result, role.derive_supplied_permission(_SUB, _arm({"value": [_DATA]})))
        explicit_empty = {**_MANAGEMENT, "dataActions": [], "notDataActions": []}
        self.assertNotEqual(result, role.derive_supplied_permission(_SUB, _arm({"value": [_DATA, explicit_empty]})))

    def test_management_is_not_data_read_and_broad_or_excluded_rows_refuse(self):
        for rows in ([_MANAGEMENT], [], [{**_MANAGEMENT, "dataActions": [_READ]}],
                     [{**_MANAGEMENT, "notDataActions": []}], [{**_DATA, "dataActions": []}],
                     [{**_DATA, "dataActions": ["*"]}], [{**_DATA, "dataActions": [_READ, "*"]}],
                     [{**_DATA, "dataActions": [_READ.lower()]}],
                     [_DATA, {**_DATA, "dataActions": [_READ.replace("/read", "/write")]}],
                     [_DATA, {**_DATA, "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read"]}],
                     [{**_DATA, "notDataActions": [_READ]}], [_DATA, _DATA],
                     [{**_DATA, "actions": ["*", "*"]}], [{**_DATA, "actions": ["A/read", "a/read"]}],
                     [{**_DATA, "actions": ["\ninvalid"]}], [{**_DATA, "notActions": None}],
                     [{**_DATA, "unrecognized": "supplied"}], [{"DataActions": [_READ]}]):
            self.refusal(lambda: role.derive_supplied_permission(_SUB, _arm({"value": rows})))

    def test_exact_permission_native_coordinates_and_pagination(self):
        for changes in ({"host": "other.invalid"}, {"method": "POST"}, {"status": 401},
                        {"status": 403}, {"status": 206}, {"status": True},
                        {"path": _PATH.replace("Sender", "Reader")},
                        {"path": _PATH.replace("intellimanstdtest", "intellimanstdprod")},
                        {"path": _PATH + "&$skipToken=unrelated"}):
            self.refusal(lambda: role.derive_supplied_permission(_SUB, replace(_arm(), **changes)))
        for next_link in ("https://wrong.invalid/", {"url":"other"}, False, 0):
            self.refusal(lambda: role.derive_supplied_permission(_SUB, _arm({"value": [_DATA], "nextLink": next_link})))
        for next_link in (None, ""):
            self.assertEqual(role.derive_supplied_permission(_SUB, _arm({"value": [_DATA], "nextLink": next_link})),
                             role.derive_supplied_permission(_SUB, _arm({"value": [_DATA]})))
        self.refusal(lambda: role.derive_supplied_permission("11111111-bbbb-cccc-dddd-eeeeeeeeeeee", _arm()))
        self.refusal(lambda: role.permission_path("00000000-0000-0000-0000-000000000000"))
        self.refusal(lambda: role.permission_path(_SUB.upper()))
        self.refusal(lambda: role.derive_supplied_permission(_SUB, _arm({"value": [_DATA], "nextlink": None})))

    def test_original_json_duplicate_shadow_bounded_and_invalid_utf8(self):
        for raw in (b'{"value":[],"value":[]}', b'{"value":[],"Value":[]}',
                    b'{"value":[{"actions":[],"Actions":[],"notActions":[]}]}',
                    b'{"value":NaN}', b'{"value":[{"actions":["\\ud800"]}]}',
                    b'{"value":["\xff"]}', b'{' + b' '*(96*1024)):
            self.refusal(lambda: role.derive_supplied_permission(_SUB, replace(_arm(), body=raw)))
        rows = [{"actions": ["test/" + str(i)], "notActions": []} for i in range(129)] + [_DATA]
        self.refusal(lambda: role.derive_supplied_permission(_SUB, _arm({"value": rows})))
        self.refusal(lambda: role.derive_supplied_permission(_SUB, _arm({"value": [
            {**_DATA, "actions": ["test/" + str(i) for i in range(257)]}]})))

    def test_invented_historical_parser_exact_expected_pair_only(self):
        result = role._historical(_comment(), *_invented_pin(_BODY))
        self.assertEqual(result.private_expected_selection(), ExpectedHistoricalSelection(_ACCOUNT, _ALIAS))
        for name in ("actual_provenance_verified", "actual_approval_verified", "actual_currentness_verified",
                     "actual_provider_membership_verified", "authority_verified"):
            self.assertIs(getattr(result, name), False)
        self.assertNotIn(_ACCOUNT, repr(result))
        self.assertNotIn(_ALIAS, repr(result))
        self.assertNotIn(_ACCOUNT, repr(_comment()))
        # The public actual path has no caller-selected pin and never accepts
        # these invented bytes as the actual fixed historical approval record.
        self.refusal(lambda: role.derive_supplied_historical_selection(_comment()))
        with self.assertRaises(TypeError):
            role.derive_supplied_historical_selection(_comment(), *_invented_pin(_BODY))

    def test_historical_actor_native_metadata_and_original_body_fail_closed(self):
        for changes in ({"id": True}, {"id": 8011832162}, {"node_id": "other"},
                        {"url": "https://api.github.com/other"},
                        {"issue_url": "https://api.github.com/repos/niobium-nz/intelliman/issues/172"},
                        {"author_association": "MEMBER"}, {"updated_at": "2026-12-24T00:00:00Z"},
                        {"created_at": "2026-12-24T00:00:00Z"},
                        {"user": {"login": "niobium-nz", "id": 100, "type": "User"}},
                        {"user": {"login": "other", "id": 202386497, "type": "User"}},
                        {"user": {"login": "niobium-nz", "id": 202386497, "type": "Bot"}}):
            self.refusal(lambda: role._historical(_comment(**changes), *_invented_pin(_BODY)))
        for changes in ({"host": "other.invalid"}, {"method": "POST"}, {"status": 403},
                        {"path": _COMMENT + "?alternate=true"}):
            self.refusal(lambda: role._historical(replace(_comment(), **changes), *_invented_pin(_BODY)))
        self.refusal(lambda: role._historical(_comment(_BODY + "\n"), *_invented_pin(_BODY)))
        self.refusal(lambda: role._historical(_comment(), len(_BODY.encode()), "0"*64))

    def test_independently_repinned_malformed_logical_pair_refuses(self):
        for body in (_BODY.replace(_SOURCE, "https://wrong.invalid/commit/other"),
                     _BODY.replace("/ " + _ALIAS + "`", "/ other`"),
                     _BODY.replace("under that account", "under another account"),
                     _BODY.replace(_ACCOUNT, _ACCOUNT.upper()),
                     _BODY + "the owner-linked account `invented-extra` reached provider Working\n",
                     _BODY + "saved the inert logical alias `invented-extra` under that account\n",
                     _BODY + "the composite reference resolved `other / other`\n"):
            self.refusal(lambda: role._historical(_comment(body), *_invented_pin(body)))


if __name__ == "__main__":
    unittest.main()
