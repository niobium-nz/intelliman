"""Check the #178 cases in this build's Server TRX, without exporting test output."""

import argparse
import hashlib
import re
from pathlib import Path
from xml.etree import ElementTree


NS = {"": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}
PERIODIC = "PeriodicSweepRecoversCommittedObservationWithoutRestartOrDuplicate"
SCAN = "DueScanIsReadOnlyAndRejectsOutOfScopeOrOversizedPages"
REPAIR = "CancelledOpaqueRepairPreservesUncertainResultAfterLostCommit"
OVERLAP = "QueueAndDueSweepShareClaimsWhileTheFirstReceiptIsInFlight"
OUTBOX = "DispatcherSweepsPersistedWorkWithoutEdgeAndRefusesChangedRevision"
RETRY = "ActualDaprHandlerDefersProvenPreSubmitMediaFailureWithoutProviderCallUntilPersistedDue"
DASHBOARD = "RealPrivateHttpSurfaceAuthenticatesBeforeScopedSdkReadsAndRendersReadOnlyShell"
REPLAY = "ActualPrivateHttpAndNiobiumSdkReplayCustodyAndConditionalClaim"
ADMIN = "RealMappedRoleAndSdkPersistPartialOutcomeAcrossFreshHosts"
PREPROCESS = "DispatchCustodyIsFrozenBeforeBrokerHandoffAndRecoveryNeverRewrites"
COLD_RELAY = "ColdSenderRoutesMixedNeutralBacklogWithoutEitherMonitor"
LEGACY_RELAY = "IndependentReceiverUsesExistingQueueAndPinnedLegacyGrammarWithoutMonitor"
EXPECTED = {
    **{f"{OVERLAP} ({stage},{queue_first})": "DurableDispatchRuntimeTests"
       for stage in ("Test", "Prod") for queue_first in ("True", "False")},
    PERIODIC: "SessionNoticeHostedTests",
    SCAN + ' ("TEST","PROD")': "SessionNoticeStorageTests",
    SCAN + ' ("PROD","TEST")': "SessionNoticeStorageTests",
    REPAIR + ' (Test,"fixture-qa")': "BasicRepairFixtureTests",
    REPAIR + ' (Prod,"fixture-live")': "BasicRepairFixtureTests",
    **{f"{OUTBOX} ({stage})": "PublicationRecoveryCompositionTests" for stage in ("Test", "Prod")},
    **{f"{RETRY} ({stage})": "DurableDispatchRuntimeTests" for stage in ("Test", "Prod")},
    DASHBOARD + ' ("TEST","PROD",Test)': "DashboardEndpointTests",
    DASHBOARD + ' ("PROD","TEST",Prod)': "DashboardEndpointTests",
    REPLAY + ' (Test,"TEST")': "ReplayOperatorEndpointTests",
    REPLAY + ' (Prod,"PROD")': "ReplayOperatorEndpointTests",
    **{f'{ADMIN} ("{stage}")': "GroupAdminDurableCompositionTests" for stage in ("TEST", "PROD")},
    **{f"{PREPROCESS} ({cancel})": "PreprocessorRuntimeTests" for cancel in (False, True)},
    **{f"{COLD_RELAY} ({include_page_route})": "DirectDispatchTests"
       for include_page_route in (True, False)},
    LEGACY_RELAY: "DirectDispatchTests",
}
READER = {name: "ReaderReadbackChecks" for name in (
    "PublicPagePreflightUsesThePinnedReaderAndOnlyTheExactOriginalPhoto",
    "PublicPagePreflightRefusesWrongIdentityOrTimeBeforeFetchingMedia",
    "CheckUsesTwoPointKeysAndTheExpectedContentReference",
    "ReadbackAllowsTheFullPostingWindowAndAnInFlightObservation",
    "CheckRejectsBadCriteriaBeforeAnyRead",
    "CheckRejectsMissingSkippedStaleAndMismatchedObservations",
    "CheckRejectsDifferentImageBytes",
    "TransportWillNotForwardAnyDataWrite",
    "CheckReadsTheRealSdkPointKeysAndPinnedBlobWithoutNetwork",
    "PageUsesOnePageObservationAndVersionPinnedBlobReadsInTheRealSdk",
    "PageRejectsInvalidScopeAndExtraOrDuplicateFields",
    "PageWillNotReadPhotosWithoutTheExactFreshPageObservation",
    "PageRejectsMismatchedBytesOnTheSecondImage",
)}


def _verified_digest(directory, expected, *, exact=False):
    reports = list(directory.glob("Intelliman.Server.Tests_*.trx"))
    if len(reports) != 1:
        raise ValueError("Expected one current Server test report")
    data = reports[0].read_bytes()
    root = ElementTree.fromstring(data)
    summaries = root.findall("ResultSummary", NS)
    if len(summaries) != 1 or summaries[0].get("outcome") != "Completed":
        raise ValueError("Incomplete Server run")
    definitions = root.findall("TestDefinitions/UnitTest", NS)
    results = root.findall("Results/UnitTestResult", NS)
    if exact:
        # The standalone reader invocation selects just this one class.
        counters = summaries[0].findall("Counters", NS)
        if (len(definitions) != len(expected) or len(results) != len(expected) or len(counters) != 1
                or any(counters[0].get(key) != str(len(expected)) for key in ("total", "executed", "passed"))
                or any(value != "0" for key, value in counters[0].items()
                       if key not in ("total", "executed", "passed"))):
            raise ValueError("Unexpected standalone reader test counts")
    for name, suite in expected.items():
        cases = [item for item in definitions if item.get("name") == name]
        runs = [item for item in results if item.get("testName") == name]
        if len(cases) != 1 or len(runs) != 1:
            raise ValueError("Missing or duplicate fictional runtime case")
        case, run = cases[0], runs[0]
        methods = case.findall("TestMethod", NS)
        executions = case.findall("Execution", NS)
        if (len(methods) != 1 or methods[0].get("className") != "Intelliman.Server.Tests." + suite
                or methods[0].get("name") != name.split(" ")[0]
                or Path(methods[0].get("codeBase", "")).name != "Intelliman.Server.Tests.dll"
                or len(executions) != 1 or not executions[0].get("id") or not case.get("id")
                or executions[0].get("id") != run.get("executionId") or case.get("id") != run.get("testId")
                or sum(d.get("id") == case.get("id") for d in definitions) != 1
                or sum(e.get("id") == run.get("executionId") for d in definitions
                       for e in d.findall("Execution", NS)) != 1
                or sum(r.get("testId") == run.get("testId") for r in results) != 1
                or sum(r.get("executionId") == run.get("executionId") for r in results) != 1
                or run.get("outcome") != "Passed"):
            raise ValueError("Unverified fictional runtime case")
        if name == PERIODIC:
            lines = run.findtext("Output/StdOut", "", NS).splitlines()
            if (lines.count("PASS notice-periodic real-clock TEST PROD") != 1
                    or not re.fullmatch(r"00:(?:00:59|01:[0-5][0-9])(?:\.[0-9]{1,7})?", run.get("duration", ""))):
                raise ValueError("Missing real-clock notice sweep proof")
    return hashlib.sha256(data).hexdigest()


def check(directory):
    digest = _verified_digest(directory, EXPECTED)
    return (f"{len(EXPECTED)} fictional runtime cases passed for #178, including a real one-minute timer, "
            "scoped notice queries, interrupted repair, overlapping queue and recovery claims, "
            "outbox recovery, delayed retry, dashboard access, replay, group administration and "
            "scripted preprocessing, independently queued original-content relay, and retained legacy "
            "queue compatibility. No native or provider evidence.\n\n"
            f"Server TRX SHA-256 `{digest}`")


def check_reader(directory):
    digest = _verified_digest(directory, READER, exact=True)
    return (f"{len(READER)} standalone reader checks passed for #178 with fictional Page, Table and Blob "
            "responses. No native or provider evidence.\n\n"
            f"Reader TRX SHA-256 `{digest}`")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", action="store_true", help="Verify only the isolated reader report")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(check_reader(args.directory) if args.reader else check(args.directory))
